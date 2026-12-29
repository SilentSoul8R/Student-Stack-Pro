"""Shared look and helpers for every tool."""
from __future__ import annotations

import hashlib
import html
import re
from contextlib import contextmanager

import streamlit as st

CSS = """
<style>
.block-container{padding-top:3.2rem;max-width:1250px}
.hero{background:linear-gradient(120deg,#4f46e5 0%,#7c3aed 55%,#db2777 100%);padding:2rem 2.2rem;border-radius:20px;
 margin-bottom:1.2rem;box-shadow:0 10px 30px rgba(79,70,229,.25)}
.hero h1{margin:0;font-size:2.1rem;color:#fff !important;padding:0}
.hero p{margin:.45rem 0 0;color:#eef;font-size:1.05rem}
.phead{display:flex;gap:.9rem;align-items:center;padding:.9rem 1.1rem;border-radius:16px;
 background:rgba(99,102,241,.09);border:1px solid rgba(99,102,241,.25);margin-bottom:1rem}
.phead h2{margin:0;padding:0;font-size:1.35rem}
.phead p{margin:.1rem 0 0;opacity:.75;font-size:.92rem}
.pico{font-size:2rem}
div.stButton>button,div.stDownloadButton>button,a[data-testid="stBaseLinkButton-secondary"]{border-radius:12px;font-weight:600}
div.stButton>button[kind="primary"]{background:linear-gradient(120deg,#4f46e5,#7c3aed);border:0;color:#fff}
.stTabs [data-baseweb="tab"]{border-radius:10px 10px 0 0;padding:.5rem 1rem}
.paper{background:#fff;color:#1f2937;border-radius:12px;padding:1.4rem 1.6rem;border:1px solid #e5e7eb;
 box-shadow:0 2px 10px rgba(0,0,0,.06);line-height:1.6;white-space:pre-wrap}
.lcard{background:#fff;color:#1f2937;border:1px solid #e5e7eb;border-radius:12px;padding:1rem 1.2rem;
 box-shadow:0 2px 8px rgba(0,0,0,.06);white-space:pre-wrap;line-height:1.5;font-size:.95rem}
.lcard .who{font-weight:700}.lcard .sub{color:#6b7280;font-size:.8rem;margin-bottom:.6rem}
.flash{word-break:break-word;border-radius:18px;padding:2.2rem 1.6rem;text-align:center;font-size:1.25rem;min-height:170px;
 display:flex;align-items:center;justify-content:center;color:#fff;
 background:linear-gradient(135deg,#4f46e5,#7c3aed);box-shadow:0 8px 24px rgba(79,70,229,.3)}
.flash.back{background:linear-gradient(135deg,#059669,#0d9488)}
mark{color:#1f2937;border-radius:3px;padding:0 1px}
mark.i-grammar{background:#fca5a5}mark.i-repeat{background:#fecaca}mark.i-passive{background:#fde68a}
mark.i-weak{background:#e9d5ff}mark.i-cliche{background:#fbcfe8}mark.i-case{background:#fed7aa}
span.i-long{border-bottom:2px dotted #60a5fa}
ins{background:#bbf7d0;color:#14532d;text-decoration:none}del{background:#fecaca;color:#7f1d1d}
/* Urdu/Arabic: every paragraph and text box picks its own direction */
.paper,.lcard,.flash,.stMarkdown p,.stMarkdown li,.stMarkdown h1,.stMarkdown h2,.stMarkdown h3,textarea{unicode-bidi:plaintext;text-align:start}
.flash{text-align:center}
/* sidebar navigation as a menu instead of radio dots */
section[data-testid="stSidebar"] .st-key-nav [role="radiogroup"]{gap:2px;width:100%}
section[data-testid="stSidebar"] .st-key-nav [role="radiogroup"] label{width:100%;margin:0;padding:.42rem .7rem;border-radius:10px;
 transition:background .15s ease}
section[data-testid="stSidebar"] .st-key-nav [role="radiogroup"] label:hover{background:rgba(99,102,241,.10)}
section[data-testid="stSidebar"] .st-key-nav [role="radiogroup"] label:has(input:checked){background:rgba(99,102,241,.18);font-weight:600}
section[data-testid="stSidebar"] .st-key-nav [role="radiogroup"] label:has(input:focus-visible){outline:2px solid #6366f1}
section[data-testid="stSidebar"] .st-key-nav [role="radiogroup"]>div{width:100%}
section[data-testid="stSidebar"] .st-key-nav [role="radiogroup"] label>div:not(:has([data-testid="stMarkdownContainer"])),
section[data-testid="stSidebar"] .st-key-nav [role="radiogroup"] label>div>div:not([data-testid="stMarkdownContainer"]):not(:has([data-testid="stMarkdownContainer"])){display:none}
/* the API key can never be revealed on screen: no "show password" eye */
.st-key-user_key [data-testid="stTextInputRootElement"] button{display:none !important}
.st-key-user_key input::-ms-reveal{display:none}
[class*="st-key-card_"] h3{font-size:1.12rem;padding:0}
div.stButton>button,div.stDownloadButton>button{transition:transform .12s ease,box-shadow .12s ease}
div.stButton>button:hover:enabled{transform:translateY(-1px);box-shadow:0 4px 12px rgba(79,70,229,.18)}
@media (prefers-reduced-motion:reduce){*{transition:none !important}}
</style>
"""


def inject_css() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def hero(title: str, sub: str) -> None:
    st.markdown(f'<div class="hero"><h1>{html.escape(title)}</h1><p>{html.escape(sub)}</p></div>',
                unsafe_allow_html=True)


def page_header(icon: str, title: str, desc: str) -> None:
    st.markdown(f'<div class="phead"><span class="pico">{icon}</span><div><h2>{html.escape(title)}</h2>'
                f'<p>{html.escape(desc)}</p></div></div>', unsafe_allow_html=True)


def need_key() -> bool:
    from core import llm
    if llm.get_api_key():
        return True
    st.info("🔑 Add your free Groq API key in **AI settings** (left sidebar) to use the AI features.")
    return False


def keep(*keys: str) -> None:
    """Streamlit drops widget state when you leave a page. Re-assigning the value keeps it."""
    for k in keys:
        if k in st.session_state:
            st.session_state[k] = st.session_state[k]


def sticky(fn, label: str, key: str, default=None, **kw):
    """Create a widget whose value survives switching between tools."""
    if key in st.session_state:
        st.session_state[key] = st.session_state[key]
    else:
        st.session_state[key] = default
    return fn(label, key=key, **kw)


def field(fn, label: str, key: str, default="", **kw):
    """Widget with a starting value taken once from `default` (no default-vs-state warnings)."""
    if key not in st.session_state:
        st.session_state[key] = default
    return fn(label, key=key, **kw)


@contextmanager
def working(label: str):
    """Progress line for long AI jobs. Yields say(message) and disappears when the job ends."""
    slot = st.empty()
    box = slot.status(label, expanded=False)
    try:
        yield lambda msg: box.update(label=msg)
    finally:
        slot.empty()


def show_md(text: str) -> None:
    """Show AI Markdown. Dollar signs are escaped so prices are not turned into maths."""
    parts = re.split(r"(```.*?```|`[^`\n]+`)", text, flags=re.S)
    st.markdown("".join(p if i % 2 else re.sub(r"(?<!\\)\$", r"\\$", p) for i, p in enumerate(parts)))


def cached(name: str, build, *args):
    """Build an export once and reuse it until its input changes. Kept per session, never shared between users."""
    digest = hashlib.sha256(repr(args).encode()).hexdigest()
    store = st.session_state.setdefault("_exports", {})
    if store.get(name, ("",))[0] != digest:
        store[name] = (digest, build(*args))
    return store[name][1]


DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def exports(text: str, title: str, filename: str, plain: bool = False) -> None:
    """PDF / Word / Markdown download row used by every writing tool."""
    from core import utils
    on = bool(text.strip())
    pdf = cached(f"pdf_{filename}", utils.safe_pdf, text, title) if on else b""
    docx = cached(f"docx_{filename}", utils.md_to_docx, text, title) if on else b""
    cols = st.columns([1, 1, 1, 1, 1] if plain else [1, 1, 1, 2])
    cols[0].download_button("⬇️ PDF", pdf, f"{filename}.pdf", "application/pdf", disabled=not pdf, type="primary",
                            key=f"x_pdf_{filename}", on_click="ignore", width="stretch")
    cols[1].download_button("⬇️ Word", docx, f"{filename}.docx", DOCX, disabled=not docx, key=f"x_docx_{filename}",
                            on_click="ignore", width="stretch")
    cols[2].download_button("⬇️ Markdown", text, f"{filename}.md", "text/markdown", disabled=not on,
                            key=f"x_md_{filename}", on_click="ignore", width="stretch")
    if plain:
        cols[3].download_button("⬇️ Plain text", text, f"{filename}.txt", disabled=not on, key=f"x_txt_{filename}",
                                on_click="ignore", width="stretch")
    if on and not pdf:
        st.caption("The PDF couldn't be built for this text. Word and Markdown still work.")


def safe_name(text: str, fallback: str = "document") -> str:
    """File name that is valid on Windows, macOS and Linux (keeps Urdu and other letters)."""
    return re.sub(r"[^\w-]+", "_", text.strip())[:40].strip("_") or fallback
