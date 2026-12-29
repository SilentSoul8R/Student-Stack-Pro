import re

import streamlit as st

from core import llm, textcheck, ui, utils

TEMPLATES = {
    "Blank": "",
    "Essay": "# Title\n\n## Introduction\nHook, context and thesis statement.\n\n## Body\n### Point 1\nEvidence and explanation.\n\n### Point 2\nEvidence and explanation.\n\n## Conclusion\nRestate the thesis and close strongly.\n",
    "Report": "# Report Title\n\n**Author:** \n**Date:** \n\n## Executive Summary\n\n## Background\n\n## Findings\n- \n\n## Recommendations\n1. \n",
    "Formal letter": "Dear Sir/Madam,\n\nI am writing to …\n\nThank you for your time and consideration.\n\nSincerely,\n[Your name]\n",
    "Meeting notes": "# Meeting Notes\n\n**Date:** \n**Attendees:** \n\n## Agenda\n- \n\n## Decisions\n- \n\n## Action items\n- [ ] \n",
}
SNIPPETS = {
    "H1": "# Heading", "H2": "## Subheading", "• List": "- Item one\n- Item two", "1. List": "1. First\n2. Second",
    "☑ Tasks": "- [ ] Task", "❝ Quote": "> Quote", "▦ Table": "| Column A | Column B |\n|---|---|\n| Value | Value |",
    "― Line": "---",
}
ACTIONS = {
    "Fix grammar & spelling": "Correct all grammar, spelling and punctuation. Do not change wording or style beyond fixes.",
    "Improve clarity & flow": "Improve clarity, flow and word choice while keeping the meaning and the author's voice.",
    "Make concise": "Rewrite to be about 30% shorter without losing key information.",
    "Expand with detail": "Expand with more detail, examples and explanation, roughly 50% longer.",
    "Change tone": "Rewrite in a {tone} tone, keeping the meaning.",
    "Paraphrase": "Paraphrase completely in fresh wording, keeping the meaning.",
    "Summarize": "Summarize into a short paragraph followed by 3-5 bullet points.",
    "Continue writing": "Continue the text naturally with 1-2 more paragraphs in the same voice. Return only the new paragraphs.",
}
ADDITIONS = ("Summarize", "Continue writing")  # these add to the document and must never replace it
PART_TOKENS = 1500


# ------------------------------------------------------------------ document changes (all undoable)
def _set_doc(new):
    old = st.session_state.get("doc_text", "")
    if new != old:
        undo = st.session_state.setdefault("_doc_undo", [])
        undo.append(old)
        del undo[:-20]
        st.session_state["doc_text"] = new


def _undo():
    if st.session_state.get("_doc_undo"):
        st.session_state["doc_text"] = st.session_state["_doc_undo"].pop()


def _insert(snippet):
    cur = st.session_state.get("doc_text", "").rstrip("\n")
    _set_doc((cur + "\n\n" if cur else "") + snippet + "\n")


def _load_tpl():
    _set_doc(TEMPLATES[st.session_state["tpl_choice"]])
    st.session_state.pop("ai_out", None)


def _use_result(how):
    out = st.session_state.pop("ai_out")["text"]
    cur = st.session_state.get("doc_text", "")
    _set_doc({"replace": out, "append": cur.rstrip() + "\n\n" + out, "top": out + "\n\n" + cur.lstrip()}[how])


def _discard():
    st.session_state.pop("ai_out", None)


def _fix_all():
    text, n = textcheck.apply_fixes(st.session_state.get("doc_text", ""))
    _set_doc(text)
    st.toast(f"{n} correction{'s' if n != 1 else ''} applied. Use Undo to go back.", icon="✅")


# ------------------------------------------------------------------ AI
def _edit(instruction, text, say, label, max_tokens=3500):
    out = llm.single("Expert Editor", "Improve writing exactly as instructed",
                     "A veteran editor: precise, respectful of the author's intent, never adds commentary.",
                     f"{instruction}\nKeep the text's language and Markdown formatting. Return ONLY the resulting text: "
                     f"no preface, no quotes, no explanation.\n\nTEXT:\n{text}",
                     "Only the resulting text.", temperature=0.3, max_tokens=max_tokens, say=say, label=label)
    return llm.strip_fences(out)


def _ai(action, tone, text, say):
    instr = ACTIONS[action].format(tone=tone)
    if action == "Continue writing":
        return _edit(instr, utils.split_text(text, PART_TOKENS, llm.est_tokens)[-1].strip(), say, "Writing…", 1200)
    if action == "Summarize":
        parts = utils.split_text(text, 4500, llm.est_tokens)
        if len(parts) > 1:
            text = "\n\n".join(_edit("Summarize the key points of this part of a longer document in up to 150 words.", p, say,
                                     f"Reading part {i} of {len(parts)}…", 600) for i, p in enumerate(parts, 1))
        return _edit(instr, text, say, "Summarizing…", 1500)
    # Rewrites cover the whole document, part by part, so nothing at the end is ever dropped.
    parts = utils.split_text(text, PART_TOKENS, llm.est_tokens)
    if len(parts) > 1:
        instr += " This is one part of a longer document: do not add an introduction, ending or headings of your own."
    out = []
    for i, part in enumerate(parts, 1):
        body = part.strip()
        if not body:
            out.append(part)
            continue
        lead, tail = re.match(r"\s*", part).group(0), re.search(r"\s*\Z", part).group(0)
        label = f"Editing part {i} of {len(parts)}…" if len(parts) > 1 else "Editing…"
        out.append(lead + _edit(instr, body, say, label) + tail)
    return "".join(out)


# ------------------------------------------------------------------ page
def _proofread(text):
    if not text.strip():
        st.caption("Write something to see suggestions.")
        return
    issues = textcheck.find_issues(text)
    fixable = sum("fix" in i for i in issues)
    if fixable:
        st.button(f"✅ Fix {fixable} clear mistake{'s' if fixable != 1 else ''}", on_click=_fix_all, type="primary",
                  help="Applies only corrections with one clear answer. No AI needed.")
    elif not issues:
        st.success("No problems found by the offline checks.")
    st.markdown(f'<div class="paper">{textcheck.highlight_html(text, issues)}</div>', unsafe_allow_html=True)
    st.caption("Hover over a highlight for the suggestion.  🟥 grammar / repeated · 🟧 capital letter · 🟨 passive · 🟪 filler · "
               "🩷 cliché · dotted blue line: long sentence")
    for it in issues[:40]:
        st.write(f"• {it['msg']}")
    if len(issues) > 40:
        st.caption(f"…and {len(issues) - 40} more")
    st.caption("These checks cover common English mistakes. For a full check use **Fix grammar & spelling** in the AI assistant.")


def _assistant(text):
    stats = textcheck.analyze(text)
    c1, c2 = st.columns(2)
    c1.metric("Words", f"{stats['words']:,}")
    c2.metric("Read time", f"{stats['minutes']} min")
    c3, c4 = st.columns(2)
    c3.metric("Sentences", stats["sentences"])
    c4.metric("Readability", "—" if stats["flesch"] is None else f"{stats['flesch']}/100")
    st.caption(f"Reading level: {stats['label']} · {stats['chars']:,} characters")
    st.divider()
    st.markdown("**✨ AI assistant**")
    action = ui.sticky(st.selectbox, "Action", "ed_action", list(ACTIONS)[0], options=list(ACTIONS), label_visibility="collapsed")
    tone = "professional"
    if action == "Change tone":
        tone = ui.sticky(st.selectbox, "Tone", "ed_tone", "professional",
                         options=["professional", "friendly", "formal", "persuasive", "academic", "casual", "confident"])
    parts = len(utils.split_text(text, PART_TOKENS, llm.est_tokens))
    if parts > 2 and action not in ADDITIONS:
        st.caption(f"Long document: it will be edited in {parts} parts, which can take a few minutes on Groq's free plan.")
    if st.button("Run on document", type="primary", width="stretch", disabled=not text.strip()) and ui.need_key():
        with ui.working("Editing…") as say:
            out = llm.safe_run(_ai, action, tone, text, say)
        if out:
            st.session_state["ai_out"] = dict(text=out, base=text, action=action)


def _result(text):
    ai = st.session_state.get("ai_out")
    if not ai:
        return
    st.divider()
    st.markdown(f"**AI result: {ai['action']}**")
    a, b, c, _ = st.columns([1.3, 1.2, 1, 1.5])
    if ai["action"] in ADDITIONS:
        ui.show_md(ai["text"])
        a.button("➕ Add to the end", on_click=_use_result, args=("append",), type="primary", width="stretch")
        if ai["action"] == "Summarize":
            b.button("⬆️ Put at the top", on_click=_use_result, args=("top",), width="stretch")
    else:
        changed = ai["base"] != text
        st.markdown(f'<div class="paper">{textcheck.diff_html(ai["base"], ai["text"])}</div>', unsafe_allow_html=True)
        st.caption("🟩 added · 🟥 removed")
        a.button("✅ Replace document", on_click=_use_result, args=("replace",), type="primary", disabled=changed, width="stretch")
        b.button("➕ Append below", on_click=_use_result, args=("append",), width="stretch")
        if changed:
            st.warning("You've edited the document since this result was made. Run the action again to replace it safely.")
    c.button("✖ Discard", on_click=_discard, width="stretch")


def render():
    ui.page_header("📝", "Writer's Desk", "A distraction-free Markdown editor with offline grammar checks and AI rewriting.")
    st.session_state.setdefault("doc_text", st.session_state.get("_saved_doc_text", ""))
    st.session_state.setdefault("doc_title", st.session_state.get("_saved_doc_title", "Untitled document"))
    ui.keep("tpl_choice")

    top = st.columns([3, 1.7, 1.3, 0.9, 1.2], vertical_alignment="center")
    top[0].text_input("Title", key="doc_title", label_visibility="collapsed", placeholder="Document title")
    top[1].selectbox("Template", list(TEMPLATES), key="tpl_choice", label_visibility="collapsed")
    top[2].button("Load template", on_click=_load_tpl, width="stretch")
    top[3].button("↩️ Undo", on_click=_undo, width="stretch", disabled=not st.session_state.get("_doc_undo"),
                  help="Undo the last template, snippet, fix or AI change")
    focus = top[4].toggle("Focus mode")

    for col, (label, snip) in zip(st.columns(len(SNIPPETS)), SNIPPETS.items()):
        col.button(label, key=f"sn_{label}", on_click=_insert, args=(snip,), width="stretch")

    main, side = (st.container(), None) if focus else st.columns([2.6, 1.2])
    with main:
        t_write, t_prev, t_proof = st.tabs(["✍️ Write", "👁 Preview", "🔍 Proofread"])
        with t_write:
            text = st.text_area("Document", key="doc_text", height=520, label_visibility="collapsed",
                                placeholder="Start writing… Markdown is supported (# headings, **bold**, - lists).")
        with t_prev:
            if text.strip():
                if st.session_state["doc_title"].strip():
                    st.markdown(f"# {st.session_state['doc_title']}")
                ui.show_md(text)
            else:
                st.caption("Nothing to preview yet.")
        with t_proof:
            _proofread(text)

    st.session_state["_saved_doc_text"] = text
    st.session_state["_saved_doc_title"] = st.session_state["doc_title"]
    if side is not None:
        with side:
            _assistant(text)
    _result(text)

    st.divider()
    title = st.session_state["doc_title"].strip()
    ui.exports(text, title, ui.safe_name(title), plain=True)
    st.caption("Your text lives only in this session. Download it, or use the backup in the sidebar, to keep it.")
