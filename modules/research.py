import re

import streamlit as st

from core import llm, ui, utils

OUTPUTS = {
    "Detailed report": "a structured research report: title, executive summary, background, key findings in sections, analysis, challenges/limitations, conclusion, and further reading topics",
    "Executive summary": "a crisp executive summary with the main takeaways, implications and recommended next steps",
    "Briefing / key points": "a briefing: a one-paragraph overview followed by tight bullet points grouped by theme",
    "Literature-style overview": "a literature-style overview: major themes, schools of thought, key debates, open problems",
    "Pros & cons analysis": "a balanced pros and cons analysis with a final verdict and conditions where each side wins",
    "Study guide": "a study guide: key concepts, definitions, examples, common misconceptions and 8 self-test questions with answers",
    "Custom request": "exactly what the user's custom instructions ask for",
}
LENGTHS = {"Short (~400 words)": 400, "Medium (~900 words)": 900, "Long (~1800 words)": 1800}


def _run(topic, kind, custom, audience, words, snips, say):
    web = "\n".join(f"[{i}] {t}: {b}" for i, (t, _, b) in enumerate(snips, 1))
    evidence = f"\n\nLIVE WEB SNIPPETS (use as evidence, cite them as [1], [2]…):\n{web}" if web else ""
    cite = ("Keep the [n] markers next to the facts they support. Do not write a sources list; it is added automatically."
            if web else "Never invent citations or URLs.")
    steps = [
        dict(role="Senior Research Analyst", goal="Collect accurate, well-organised facts about the topic",
             backstory="A meticulous analyst who separates solid facts from speculation and labels uncertainty.",
             task=f"Research the topic: {topic}.{evidence}\nProduce compact research notes: definitions, key facts, "
                  "timeline, stakeholders, data points you are confident about, competing viewpoints and open "
                  "questions. Mark anything uncertain as (unverified). Never fabricate statistics or sources.",
             expected="Organised research notes in Markdown.", max_tokens=1900, label="1/3 · Researcher is collecting facts…"),
        dict(role="Critical Reviewer", goal="Strengthen the research by removing errors and filling gaps",
             backstory="An editor with a fact-checking mindset who hates unsupported claims.",
             task="Review the research notes. Remove or flag weak claims, resolve contradictions, note gaps, and return the "
                  f"corrected notes plus a logical outline for this deliverable: {OUTPUTS[kind]}. {cite}",
             expected="Verified notes plus a clear outline.", max_tokens=1900, label="2/3 · Reviewer is checking the notes…"),
        dict(role="Professional Writer", goal="Deliver a polished final document",
             backstory="A writer who turns complex research into clear, engaging prose for the right audience.",
             task=f"Write {OUTPUTS[kind]}. Topic: {topic}. Audience: {audience}. Target length: about {words} words. "
                  f"Extra instructions: {custom or 'none'}. Use Markdown headings and bullets where useful. {cite}",
             expected="The final Markdown document.", max_tokens=4000, label="3/3 · Writer is writing the final version…"),
    ]
    return add_sources(llm.run_crew(steps, say=say), snips)


def add_sources(text, snips):
    """List the real links behind the [n] markers. Built from the search results, so links are never made up."""
    if not snips:
        return text
    used = {int(n) for n in re.findall(r"\[(\d{1,2})\]", text)}
    rows = [(i, t, u) for i, (t, u, _) in enumerate(snips, 1) if i in used] or \
        [(i, t, u) for i, (t, u, _) in enumerate(snips, 1)]
    return text + "\n\n## Sources\n\n" + "\n".join(f"- ({i}) {t}: {u}" for i, t, u in rows)


def render():
    ui.page_header("🔎", "Research Agents", "Three agents — Researcher → Reviewer → Writer — turn any topic into a report, summary or study guide.")
    c1, c2 = st.columns([2, 1])
    topic = ui.sticky(c1.text_input, "Topic or question", "rs_topic", "",
                      placeholder="e.g. Impact of solar energy on Pakistan's power grid")
    kind = ui.sticky(c2.selectbox, "What do you need?", "rs_kind", list(OUTPUTS)[0], options=list(OUTPUTS))
    c3, c4, c5 = st.columns(3)
    audience = ui.sticky(c3.text_input, "Audience", "rs_aud", "university students")
    length = ui.sticky(c4.selectbox, "Length", "rs_len", list(LENGTHS)[1], options=list(LENGTHS))
    use_web = ui.sticky(c5.toggle, "Use live web search", "rs_web", False, disabled=not utils.web_available(),
                        help="Install optional package: pip install -r requirements-optional.txt")
    custom = ui.sticky(st.text_area, "Custom instructions (optional)", "rs_custom", "", height=80,
                       placeholder="e.g. Focus on economic impact, include a comparison table, formal tone")
    if st.button("🚀 Run research crew", type="primary", disabled=not topic.strip()):
        if ui.need_key():
            snips = []
            with ui.working("Starting the research crew…") as say:
                if use_web:
                    say("Searching the web…")
                    snips = utils.web_snippets(topic)
                out = llm.safe_run(_run, topic.strip(), kind, custom.strip(), audience.strip() or "general readers",
                                   LENGTHS[length], snips, say)
            if use_web and not snips:
                st.warning("Web search returned nothing, so this uses the model's own knowledge.")
            if out:
                st.session_state["research_out"] = dict(topic=topic.strip(), text=out)
    res = st.session_state.get("research_out")
    if res:
        st.divider()
        ui.exports(res["text"], res["topic"], "research")
        ui.show_md(res["text"])
        st.caption("AI can make mistakes. Verify important facts, especially without web search.")
