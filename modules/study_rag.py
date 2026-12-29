import csv
import html
import io

import streamlit as st

from core import llm, ui, utils

NOTE_STYLES = {
    "Detailed study notes": "detailed, well-structured study notes with headings, sub-bullets, definitions in bold, formulas and examples",
    "Cornell-style": "Cornell-style notes: a 'Cues/Questions' list, main 'Notes', and a 2-sentence 'Summary' per section",
    "Exam cheat-sheet": "an ultra-compact exam cheat-sheet: key formulas, definitions, rules, and memory hooks",
    "Outline": "a hierarchical outline with short phrases",
}
MAX_MB = 30
PART_TOKENS = 1900
WEAK_MATCH = 0.10  # below this, the question is rewritten before searching again


def _load(files):
    all_pages, chunks, names = [], [], []
    for f in files:
        data = f.getvalue()
        if len(data) > MAX_MB * 1024 * 1024:
            st.error(f"{f.name}: larger than {MAX_MB} MB.")
            continue
        try:
            pages = utils.read_pdf(data)
        except Exception as exc:  # noqa: BLE001
            st.error(f"{f.name}: could not read ({exc}).")
            continue
        tagged = [(p, t) for p, t in pages if t]
        if not tagged:
            st.warning(f"{f.name}: no selectable text found (scanned PDF?). OCR is not supported.")
            continue
        names.append(f.name)
        all_pages += [(f.name, p, t) for p, t in tagged]
        chunks += utils.chunk_pages(tagged, source=f.name)
    if not chunks:
        return None
    return dict(names=names, pages=all_pages, chunks=chunks, retriever=utils.Retriever(chunks))


# ------------------------------------------------------------------ notes
def _make_notes(rag, style, max_chars, say):
    many = len(rag["names"]) > 1
    texts = [f"[{src + ' ' if many else ''}p.{p}]\n{t}" for src, p, t in rag["pages"]]
    total, kept = 0, []
    for t in texts:
        if kept and total + len(t) > max_chars:
            break
        kept.append(t[:max_chars])
        total += len(t)
    parts = utils.pack(kept, PART_TOKENS, llm.est_tokens)

    def one(body, n):
        return llm.single(
            "Expert Note-Taker", "Turn source material into excellent notes",
            "A top student who writes notes that are accurate, complete and easy to revise from.",
            f"Create {NOTE_STYLES[style]} from the source text below. Use Markdown, in the language of the source. Be faithful "
            f"to the text; do not add outside facts. Keep page references like (p.4) where helpful.\n\nSOURCE:\n{body}",
            "Markdown notes.", max_tokens=2500, say=say, label=f"Writing notes: part {n} of {len(parts)}…")

    note = llm.run_parts(parts, one, "\n\n---\n\n")
    if len(kept) < len(texts):
        note += f"\n\n> ⚠️ Only the first {len(kept)} of {len(texts)} pages were used (limit: {max_chars:,} characters)."
    return note


# ------------------------------------------------------------------ flashcards
def _make_cards(rag, n, topic, say):
    hits = rag["retriever"].search(topic, 10) if topic else []
    ctx = "\n\n".join(c["text"] for c in (hits or utils.spread(rag["chunks"], 12)))
    ctx = utils.split_text(ctx, 3200, llm.est_tokens)[0]
    raw = llm.single(
        "Flashcard Designer", "Create effective active-recall flashcards",
        "A learning scientist who writes one atomic idea per card, with unambiguous questions.",
        f"From the material below create exactly {n} flashcards{' about: ' + topic if topic else ''}, in the language of the "
        'material. Return ONLY a JSON array like [{"question":"...","answer":"..."}] with no fences and no commentary.'
        "\n\nMATERIAL:\n" + ctx, "A JSON array.", temperature=0.3, max_tokens=3500, say=say, label="Designing flashcards…")
    cards, seen = [], set()
    for c in llm.json_items(raw, "flashcards", "cards"):
        q, a = str(c.get("question") or c.get("q") or "").strip(), str(c.get("answer") or c.get("a") or "").strip()
        if q and a and q.lower() not in seen:
            seen.add(q.lower())
            cards.append(dict(q=q, a=a))
    if not cards:
        raise llm.LLMError("No flashcards were produced. Try again or choose a topic.")
    return cards[:n]


def _move(step):
    st.session_state.update(card_i=st.session_state.get("card_i", 0) + step, card_show=False)


def _flip():
    st.session_state["card_show"] = not st.session_state.get("card_show", False)


@st.fragment
def _card_viewer(cards):
    """A fragment: flipping a card redraws only the card, so it feels instant."""
    i = max(0, min(st.session_state.get("card_i", 0), len(cards) - 1))
    show = st.session_state.get("card_show", False)
    card = cards[i]
    st.progress((i + 1) / len(cards), text=f"Card {i + 1} of {len(cards)}")
    st.markdown(f'<div class="flash {"back" if show else ""}">{html.escape(card["a"] if show else card["q"])}</div>',
                unsafe_allow_html=True)
    a, b, c, _ = st.columns([1, 1, 1, 2])
    a.button("⬅️ Prev", disabled=i == 0, on_click=_move, args=(-1,), width="stretch")
    b.button("🔄 Flip", on_click=_flip, width="stretch", type="primary")
    c.button("Next ➡️", disabled=i == len(cards) - 1, on_click=_move, args=(1,), width="stretch")


def _cards_tsv(cards):
    buf = io.StringIO()
    csv.writer(buf, delimiter="\t").writerows([c["q"], c["a"]] for c in cards)
    return buf.getvalue()


def _cards_pdf(cards):
    try:
        return utils.flashcards_pdf(cards, "Flashcards")
    except Exception:  # noqa: BLE001
        return b""


# ------------------------------------------------------------------ questions
def _rewrite(question, history, say):
    """Turn a follow-up or an everyday-words question into one that shares vocabulary with a textbook."""
    past = "\n".join(f"{m['role']}: {m['content'][:300]}" for m in history[-4:]) or "none"
    raw = llm.single(
        "Search Specialist", "Turn questions into precise search queries",
        "A librarian who knows the technical terms textbooks use for everyday ideas.",
        f"RECENT CHAT:\n{past}\n\nNEW QUESTION: {question}\n\nReturn ONLY JSON: "
        '{"question":"the question rewritten so it makes sense without the chat","keywords":"8-12 technical terms and synonyms '
        'a textbook would use, in the language of the question, separated by spaces"}',
        "JSON.", temperature=0.0, max_tokens=800, say=say, label="Understanding your question…")
    data = llm.json_items(raw)[0]
    return str(data.get("question") or question), str(data.get("keywords") or "")


def _answer(rag, question, history, say):
    asked = question
    hits = rag["retriever"].search(question, 5)
    if history or not hits or hits[0]["score"] < WEAK_MATCH:
        try:
            asked, words = _rewrite(question, history, say)
            hits = rag["retriever"].search(f"{asked} {words}", 6) or hits
        except llm.LLMError:
            pass  # searching with the original words is still useful
    if not hits:  # e.g. "what is this document about?"
        hits = utils.spread(rag["chunks"], 6)
    ctx = "\n\n".join(f"[{h['source']} p.{h['page']}]\n{h['text']}" for h in hits)
    ans = llm.single(
        "Document Q&A Assistant", "Answer only from the provided excerpts",
        "A careful tutor who cites page numbers and admits when the document doesn't say.",
        "Answer the question using ONLY these excerpts, in the language of the question. Cite pages like (p.3). "
        f"If the answer isn't there, say so.\n\nEXCERPTS:\n{ctx}\n\nQUESTION: {asked}",
        "A concise, cited answer.", temperature=0.2, max_tokens=1200, say=say, label="Answering from your PDFs…")
    return ans, list(dict.fromkeys(f"{h['source']} p.{h['page']}" for h in hits))


def _clear_chat():
    st.session_state["rag_chat"] = []


# ------------------------------------------------------------------ tabs
def _notes_tab(rag):
    if rag:
        c1, c2 = st.columns(2)
        style = ui.sticky(c1.selectbox, "Note style", "sr_style", list(NOTE_STYLES)[0], options=list(NOTE_STYLES))
        max_chars = ui.sticky(c2.select_slider, "Max characters to read", "sr_max", 40000,
                              options=[20000, 40000, 60000, 100000], format_func=lambda n: f"{n:,}",
                              help="Higher = more complete, but slower and uses more of your Groq quota.")
        if st.button("Generate notes", key="gen_notes", type="primary") and ui.need_key():
            with ui.working("Writing notes…") as say:
                notes = llm.safe_run(_make_notes, rag, style, max_chars, say)
            if notes:
                st.session_state["rag_notes"] = notes
    notes = st.session_state.get("rag_notes")
    if notes:
        ui.exports(notes, "Study Notes", "notes")
        ui.show_md(notes)
    elif not rag:
        st.caption("Your notes will appear here.")


def _cards_tab(rag):
    if rag:
        c1, c2 = st.columns([1, 2])
        n = ui.sticky(c1.slider, "Cards", "sr_n", 15, min_value=5, max_value=40)
        topic = ui.sticky(c2.text_input, "Focus topic (optional)", "sr_topic", "",
                          placeholder="Leave empty to use the whole document")
        if st.button("Generate flashcards", key="gen_cards", type="primary") and ui.need_key():
            with ui.working("Designing flashcards…") as say:
                cards = llm.safe_run(_make_cards, rag, n, topic.strip(), say)
            if cards:
                st.session_state.update(rag_cards=cards, card_i=0, card_show=False)
    cards = st.session_state.get("rag_cards")
    if not cards:
        if not rag:
            st.caption("Your flashcards will appear here.")
        return
    _card_viewer(cards)
    pdf = ui.cached("cards_pdf", _cards_pdf, cards)
    e1, e2, e3, _ = st.columns([1.3, 1.2, 1.2, 1])
    e1.download_button("🖨️ Printable PDF", pdf, "flashcards_print.pdf", "application/pdf", disabled=not pdf, on_click="ignore",
                       width="stretch", help="8 cards per page. Print double-sided (flip on long edge) and cut along the dashed lines.")
    e2.download_button("⬇️ CSV (Quizlet)", utils.flashcards_csv(cards), "flashcards.csv", "text/csv", on_click="ignore", width="stretch")
    e3.download_button("⬇️ Anki (TSV)", _cards_tsv(cards), "flashcards.tsv", "text/tab-separated-values", on_click="ignore", width="stretch")
    with st.expander("See all cards"):
        for k, cd in enumerate(cards, 1):
            ui.show_md(f"**{k}. {cd['q']}**  \n{cd['a']}")


def _chat_tab(rag):
    chat = st.session_state.setdefault("rag_chat", [])
    box = st.container()
    with box:
        for m in chat:
            with st.chat_message(m["role"]):
                ui.show_md(m["content"])
                if m.get("src"):
                    st.caption("Pages searched: " + ", ".join(m["src"]))
        if not chat:
            st.caption("Ask anything about your PDFs. Follow-up questions work too." if rag else
                       "Process a PDF above to ask questions about it.")
    q = st.chat_input("Ask something about your PDFs…", disabled=not rag)
    if q:
        with box:
            with st.chat_message("user"):
                st.markdown(q)
            if ui.need_key():
                since = min(st.session_state.get("_chat_from", 0), len(chat))  # follow-ups refer to the current PDFs only
                with st.chat_message("assistant"):
                    with ui.working("Searching your PDFs…") as say:
                        res = llm.safe_run(_answer, rag, q, chat[since:], say)
                if res:
                    chat += [dict(role="user", content=q), dict(role="assistant", content=res[0], src=res[1])]
                    st.rerun()
    if chat:
        st.button("🧹 Clear chat", on_click=_clear_chat)


def render():
    ui.page_header("📚", "PDF Study Lab (RAG)", "Upload PDFs → notes, flashcards, and a chat that answers with page citations.")
    files = st.file_uploader("Upload one or more PDFs", type=["pdf"], accept_multiple_files=True)
    if st.button("📥 Process documents", type="primary", disabled=not files):
        with st.spinner("Reading and indexing…"):
            rag = _load(files)
        if rag:  # finished notes and cards stay until you generate new ones
            st.session_state.update(rag=rag, _chat_from=len(st.session_state.get("rag_chat", [])))
    rag = st.session_state.get("rag")
    saved = any(st.session_state.get(k) for k in ("rag_notes", "rag_cards", "rag_chat"))
    if rag:
        n_chars = sum(len(t) for _, _, t in rag["pages"])
        st.success(f"Ready: {', '.join(rag['names'])} · {len(rag['pages'])} page{'s' if len(rag['pages']) != 1 else ''} · {n_chars:,} characters")
    else:
        st.info("Your saved study material is below. Process a PDF to make more." if saved else
                "Upload a text-based PDF and click **Process documents**.")
        if not saved:
            return
    t1, t2, t3 = st.tabs(["📝 Notes", "🃏 Flashcards", "💬 Ask your PDF"])
    with t1:
        _notes_tab(rag)
    with t2:
        _cards_tab(rag)
    with t3:
        _chat_tab(rag)
