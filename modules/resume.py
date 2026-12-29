import json
import uuid

import streamlit as st
import streamlit.components.v1 as components

from core import llm, ui, utils
from core import resume_render as rr

PERSONAL = [("name", "Full name"), ("title", "Professional title"), ("email", "Email"), ("phone", "Phone"),
            ("location", "Location")]
SECTIONS = {
    "experience": [("role", "Role / position", "text"), ("company", "Company", "text"), ("location", "Location", "text"),
                   ("start", "Start (e.g. Jun 2024)", "text"), ("end", "End (or Present)", "text"),
                   ("bullets", "Achievements — one per line", "area")],
    "education": [("degree", "Degree", "text"), ("school", "University / school", "text"), ("location", "Location", "text"),
                  ("year", "Years (e.g. 2022 – 2026)", "text"), ("details", "Highlights — one per line", "area")],
    "projects": [("name", "Project name", "text"), ("link", "Link", "text"), ("bullets", "What you built — one per line", "area")],
}
TITLE_KEY = {"experience": "role", "education": "degree", "projects": "name"}
LABEL = {"experience": "experience", "education": "education", "projects": "project"}

SAMPLE = dict(
    name="Alex Morgan", title="Software Engineer · AI Developer", email="you@example.com",
    phone="+00 000 0000000", location="City, Country", links="github.com/yourname\nlinkedin.com/in/yourname",
    summary="Engineer with hands-on experience building AI applications using Python, "
            "Streamlit and LLM agents. Passionate about turning ideas into reliable, user-friendly software.",
    skills="Languages: Python, C++, SQL\nAI/ML: CrewAI, Groq, RAG, scikit-learn\nTools: Git, Streamlit, Linux",
    certifications="", experience=[dict(role="AI Developer Intern", company="Example Labs", location="Remote",
                                        start="Jun 2026", end="Aug 2026",
                                        bullets="Built a multi-agent research assistant that cut report drafting time by 60%\n"
                                                "Designed a PDF question-answering pipeline with page-level citations")],
    education=[dict(degree="BSc Computer Engineering", school="Example University", location="City", year="2022 – 2026",
                    details="")],
    projects=[dict(name="Student Stack Pro", link="github.com/yourname/student-stack-pro",
                   bullets="Streamlit app with 8 AI tools powered by CrewAI and Groq")])


def _w(fn, label, key, default="", **kw):
    """Create a widget without clashing default-value vs session-state (avoids Streamlit warnings)."""
    if key in st.session_state:
        return fn(label, key=key, **kw)
    return fn(label, value=default, key=key, **kw)


def _new_id():
    return uuid.uuid4().hex[:8]


def _blank():
    return dict(name="", title="", email="", phone="", location="", links="", summary="", skills="", certifications="",
                experience=[], education=[], projects=[])


def _with_ids(r):
    r = dict(r)
    for sec in SECTIONS:
        r[sec] = [dict(e, id=e.get("id") or _new_id()) for e in r.get(sec, [])]
    return r


def _txt(v):
    return "\n".join(str(x) for x in v) if isinstance(v, list) else str(v or "")


def _coerce(data, old=None):
    """Turn AI/JSON output into the form model (strings everywhere, ids kept where possible)."""
    r = _blank()
    for k in ("name", "title", "email", "phone", "location", "links", "summary", "skills", "certifications"):
        r[k] = _txt(data.get(k, (old or {}).get(k, "")))
    for sec, fields in SECTIONS.items():
        items = data.get(sec, []) or []
        prev = (old or {}).get(sec, [])
        for i, it in enumerate(items):
            if not isinstance(it, dict):
                continue
            ent = {k: _txt(it.get(k, "")) for k, _, _ in fields}
            ent["id"] = prev[i]["id"] if len(prev) == len(items) and prev[i].get("id") else _new_id()
            r[sec].append(ent)
    return r


def _push_to_widgets(r):
    for k, _ in PERSONAL:
        st.session_state[f"r_{k}"] = r[k]
    for k in ("links", "summary", "skills", "certifications"):
        st.session_state[f"r_{k}"] = r[k]
    for sec, fields in SECTIONS.items():
        for e in r[sec]:
            for k, _, _ in fields:
                st.session_state[f"{sec}_{e['id']}_{k}"] = e.get(k, "")


def _add(sec):
    st.session_state["resume"][sec].append(dict(id=_new_id(), **{k: "" for k, _, _ in SECTIONS[sec]}))


def _remove(sec, eid):
    st.session_state["resume"][sec] = [e for e in st.session_state["resume"][sec] if e["id"] != eid]


def _entries(sec):
    for e in st.session_state["resume"][sec]:
        head = e.get(TITLE_KEY[sec]) or f"New {LABEL[sec]}"
        with st.expander(head, expanded=not e.get(TITLE_KEY[sec])):
            for k, lab, kind in SECTIONS[sec]:
                wk = f"{sec}_{e['id']}_{k}"
                if kind == "area":
                    e[k] = _w(st.text_area, lab, wk, e.get(k, ""), height=120)
                else:
                    e[k] = _w(st.text_input, lab, wk, e.get(k, ""))
            st.button("🗑 Remove", key=f"rm_{sec}_{e['id']}", on_click=_remove, args=(sec, e["id"]))
    st.button(f"➕ Add {LABEL[sec]}", key=f"add_{sec}", on_click=_add, args=(sec,))


def _clean_for_ai(r):
    return {k: v for k, v in r.items() if k not in SECTIONS} | {
        s: [{k: v for k, v in e.items() if k != "id"} for e in r[s]] for s in SECTIONS}


def _polish(r, job, say):
    raw = llm.single(
        "Executive Resume Writer", "Rewrite resumes so they win interviews",
        "A recruiter-turned-writer: strong verbs, quantified impact, ATS-friendly keywords, zero fluff, never invents facts.",
        "Improve this resume. Rewrite the summary (2-3 sentences) and every achievement bullet with strong action verbs "
        "and, only where the data already implies it, measurable impact. Keep ALL facts true — never invent employers, "
        "degrees, dates or numbers. Keep the same number of entries in the same order and the same keys. "
        f"Target job (optional): {job[:4000] or 'general'}.\nReturn ONLY the complete resume as JSON with the same structure "
        "(bullets as one string with newlines).\n\nRESUME JSON:\n" + json.dumps(_clean_for_ai(r), ensure_ascii=False),
        "JSON.", temperature=0.3, max_tokens=3500, say=say, label="Rewriting for impact…")
    return keep_facts(r, llm.extract_json(raw))


def keep_facts(old, new):
    """Take only better wording from the AI. Names, employers, dates, degrees and skills always stay yours."""
    out = _with_ids(old)
    if not isinstance(new, dict):
        raise llm.LLMError("The AI answer was not in the expected format. Please try again.")
    out["summary"] = _txt(new.get("summary")).strip() or old["summary"]
    for sec, field in (("experience", "bullets"), ("education", "details"), ("projects", "bullets")):
        items = new.get(sec)
        if not isinstance(items, list) or len(items) != len(out[sec]):
            continue  # an entry was added or dropped: keep the original section
        for ent, it in zip(out[sec], items):
            if isinstance(it, dict) and ent.get(field, "").strip() and _txt(it.get(field)).strip():
                ent[field] = _txt(it[field]).strip()
    return out


def _read_file(f):
    if f.name.lower().endswith(".pdf"):
        return "\n\n".join(t for _, t in utils.read_pdf(f.getvalue()))
    return utils.read_docx(f.getvalue())


def _import(text, say):
    raw = llm.single(
        "Resume Parser", "Convert plain-text resumes into structured data",
        "A precise parser that never invents information.",
        'Extract this resume into JSON with keys: name, title, email, phone, location, links (newline string), summary, '
        'skills (newline string, format "Category: a, b"), certifications (newline string), experience '
        '[{role,company,location,start,end,bullets}], education [{degree,school,location,year,details}], '
        'projects [{name,link,bullets}]. Use empty strings when unknown. Return ONLY JSON.\n\nRESUME TEXT:\n' + utils.split_text(text, 3000, llm.est_tokens)[0],
        "JSON.", temperature=0.1, max_tokens=3500, say=say, label="Reading your resume…")
    return _coerce(llm.extract_json(raw))


def _swap(new):
    """Replace the whole resume, keeping the current one for Undo."""
    st.session_state["_resume_undo"] = st.session_state["resume"]
    st.session_state["resume_pending"] = _with_ids(new)


def _undo():
    st.session_state["resume_pending"] = st.session_state.pop("_resume_undo")


def render():
    ui.page_header("📄", "Resume Studio", "Fill in the form, let AI sharpen it, preview live and export a beautiful PDF or Word file.")
    if "resume" not in st.session_state:
        st.session_state["resume"] = _with_ids(_blank())
    pending = st.session_state.pop("resume_pending", None)
    if pending is not None:
        st.session_state["resume"] = pending
        _push_to_widgets(pending)
    r = st.session_state["resume"]

    c1, c2, c4, c3 = st.columns([1, 0.8, 0.8, 2])
    c1.button("Load sample data", on_click=_swap, args=(SAMPLE,), width="stretch")
    c2.button("Clear all", on_click=_swap, args=(_blank(),), width="stretch")
    c4.button("↩️ Undo", on_click=_undo, width="stretch", disabled=not st.session_state.get("_resume_undo"),
              help="Go back to the version before the last sample, clear, import or AI polish")
    with c3.expander("📥 Import an old resume (AI)"):
        f = st.file_uploader("PDF or Word file", type=["pdf", "docx"], key="r_file")
        pasted = st.text_area("…or paste the text", height=120, key="r_paste")
        if st.button("Fill the form", disabled=not (f or pasted.strip())) and ui.need_key():
            try:
                source = _read_file(f) if f else pasted
            except Exception as exc:  # noqa: BLE001
                st.error(f"Couldn't read this file: {exc}")
                source = ""
            if f and not source.strip():
                st.warning("No text found in the file. Paste the text instead.")
            new = None
            if source.strip():
                with ui.working("Reading your resume…") as say:
                    new = llm.safe_run(_import, source, say)
            if new:
                st.session_state["_resume_undo"] = r
                st.session_state["resume_pending"] = _with_ids(new)
                st.rerun()

    form, preview = st.columns([1.05, 1])
    with form:
        tabs = st.tabs(["👤 You", "💼 Experience", "🎓 Education", "🛠 Skills & more", "🎨 Design & AI"])
        with tabs[0]:
            for k, lab in PERSONAL:
                r[k] = _w(st.text_input, lab, f"r_{k}", r[k])
            r["links"] = _w(st.text_area, "Links — one per line", "r_links", r["links"], height=80,
                                      placeholder="github.com/you\nlinkedin.com/in/you")
            r["summary"] = _w(st.text_area, "Professional summary", "r_summary", r["summary"], height=120)
        with tabs[1]:
            _entries("experience")
        with tabs[2]:
            _entries("education")
        with tabs[3]:
            r["skills"] = _w(st.text_area, "Skills — one group per line", "r_skills", r["skills"], height=120,
                                       placeholder="Languages: Python, C++\nTools: Git, Docker")
            st.markdown("**Projects**")
            _entries("projects")
            r["certifications"] = _w(st.text_area, "Certifications — one per line", "r_certifications",
                                     r["certifications"], height=80)
        with tabs[4]:
            template = ui.sticky(st.radio, "Template", "r_template", "modern", options=["modern", "classic"], horizontal=True,
                                format_func=lambda x: "Modern (colour header)" if x == "modern" else "Classic (serif)")
            accent = ui.sticky(st.color_picker, "Accent colour", "r_accent", "#4f46e5")
            compact = ui.sticky(st.toggle, "Compact spacing", "r_compact", False, help="Fits more on one page (preview and PDF)")
            st.divider()
            job = ui.sticky(st.text_area, "Target job description (optional)", "r_job", "", height=90,
                               placeholder="Paste a job ad to tailor keywords and emphasis")
            if st.button("✨ Polish with AI", type="primary") and ui.need_key():
                with ui.working("Rewriting for impact…") as say:
                    new = llm.safe_run(_polish, r, job.strip(), say)
                if new:
                    st.session_state["_resume_undo"] = _with_ids(r)
                    st.session_state["resume_pending"] = new
                    st.rerun()
            st.caption("AI only rewrites your summary and bullet points; names, dates and skills are never touched. Review before sending.")
    with preview:
        components.html(rr.to_html(r, template, accent, compact), height=900, scrolling=True)
    st.divider()
    if not r["name"].strip():
        st.info("Enter your name to enable the downloads.")
        return
    safe = ui.safe_name(r["name"], "My")
    data = _clean_for_ai(r)
    a, b, _ = st.columns([1, 1, 3])
    try:
        a.download_button("⬇️ Download PDF", ui.cached("resume_pdf", rr.to_pdf, data, template, accent, compact),
                          f"{safe}_Resume.pdf", "application/pdf", type="primary", on_click="ignore", width="stretch")
        b.download_button("⬇️ Download Word", ui.cached("resume_docx", rr.to_docx, data, accent), f"{safe}_Resume.docx",
                          ui.DOCX, on_click="ignore", width="stretch")
    except Exception as exc:  # noqa: BLE001
        st.error(f"Couldn't build the file: {exc}")
    st.caption("English, Urdu and Arabic text all work in the PDF. Your data never leaves this session except AI requests to Groq.")
