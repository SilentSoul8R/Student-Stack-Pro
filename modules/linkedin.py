import html

import streamlit as st

from core import llm, ui

STYLES = ["Personal story", "Lessons learned", "Listicle / tips", "Announcement", "Hot take / opinion",
          "Achievement / milestone", "Question to spark discussion"]


def _run(topic, goal, audience, style, tone, length, emojis, tags, cta, name, headline, n, say):
    brief = (f"Topic: {topic}\nAuthor: {name or 'the author'}, {headline or 'professional'}\nGoal: {goal}\nAudience: {audience}\n"
             f"Style: {style}")
    write = (f"Tone: {tone}. Length: {length}. Emoji use: {emojis}. Hashtags: {tags}. Call to action: {cta}. "
             "Keep each post under 2800 characters. Use only facts given above; never invent achievements or numbers. "
             'Return ONLY valid JSON, no fences: {"posts":[{"post":"full text with \\n line breaks","hashtags":["#tag"]}]}. '
             "Put hashtags only in the hashtags list.")
    copywriter = dict(role="LinkedIn Copywriter", goal="Write authentic, high-performing posts and return strict JSON",
                      backstory="A copywriter with a human voice: short lines, white space, zero buzzword soup.",
                      expected="Valid JSON.", label="Writing your posts…")
    if st.session_state.get("fast_mode", True):
        steps = [dict(copywriter, task=f"Write {n} complete LinkedIn post(s), each with a different angle and a scroll-stopping "
                                       f"first line.\n{brief}\n{write}")]
    else:
        steps = [dict(role="LinkedIn Content Strategist", goal="Pick hooks and angles that earn engagement",
                      backstory="A growth strategist who knows what stops the scroll on LinkedIn without sounding fake.",
                      task=f"Plan {n} different post angles.\n{brief}\nFor each angle give a scroll-stopping first line and a "
                           "short outline.", expected="Hooks and outlines.", max_tokens=1200, label="Planning angles…"),
                 dict(copywriter, task=f"Write {n} complete LinkedIn post(s) from the angles.\n{brief}\n{write}")]
    raw = llm.run_crew(steps, max_tokens=3000, say=say)
    try:
        posts = [dict(post=str(p.get("post") or ""), hashtags=_tags(p.get("hashtags"), tags)) for p in llm.json_items(raw, "posts")]
        posts = [p for p in posts if p["post"].strip()][:n]
    except llm.LLMError:
        posts = []
    return posts or [dict(post=llm.strip_fences(raw), hashtags=[])]


def _tags(value, limit):
    words = value if isinstance(value, list) else str(value or "").split()
    return ["#" + str(w).strip().lstrip("#").replace(" ", "") for w in words if str(w).strip("# ")][:limit]


def _full(p):
    return p["post"] + ("\n\n" + " ".join(p["hashtags"]) if p["hashtags"] else "")


def render():
    ui.page_header("💼", "LinkedIn Post Studio", "Tailor-made posts in your voice — hooks, structure, hashtags and a live preview.")
    c1, c2 = st.columns(2)
    with c1:
        topic = ui.sticky(st.text_area, "What's the post about?", "li_topic", "", height=110,
                          placeholder="e.g. I just finished my first internship project: a RAG chatbot for university notes")
        goal = ui.sticky(st.selectbox, "Goal", "li_goal", "Build personal brand",
                         options=["Build personal brand", "Get job opportunities", "Share knowledge",
                                  "Promote a project/product", "Celebrate a win", "Start a conversation"])
        audience = ui.sticky(st.text_input, "Audience", "li_aud", "recruiters and engineers")
        c3, c4 = st.columns(2)
        name = ui.sticky(c3.text_input, "Your name", "li_name", "")
        headline = ui.sticky(c4.text_input, "Your headline", "li_head", "", placeholder="CE student | AI enthusiast")
    with c2:
        style = ui.sticky(st.selectbox, "Post style", "li_style", STYLES[0], options=STYLES)
        tone = ui.sticky(st.selectbox, "Tone", "li_tone", "Authentic & conversational",
                         options=["Authentic & conversational", "Professional", "Inspirational", "Witty", "Analytical"])
        length = ui.sticky(st.select_slider, "Length", "li_len", "Medium", options=["Short", "Medium", "Long"])
        emojis = ui.sticky(st.select_slider, "Emojis", "li_emo", "Few", options=["None", "Few", "Moderate"])
        tags = ui.sticky(st.slider, "Hashtags", "li_tags", 4, min_value=0, max_value=8)
        cta = ui.sticky(st.text_input, "Call to action", "li_cta", "Ask a question to invite comments")
        n = ui.sticky(st.slider, "Variants", "li_n", 2, min_value=1, max_value=3)
    if st.button("✨ Create posts", type="primary", disabled=not topic.strip()):
        if ui.need_key():
            with ui.working("Writing your posts…") as say:
                posts = llm.safe_run(_run, topic.strip(), goal, audience, style, tone, length, emojis, tags, cta,
                                     name.strip(), headline.strip(), n, say)
            if posts:
                st.session_state.update(li_posts=posts, li_meta=[name.strip() or "Your Name", headline.strip()],
                                        _li_posts_gen=st.session_state.get("_li_posts_gen", 0) + 1)
    posts = st.session_state.get("li_posts")
    if not posts:
        return
    who, sub = st.session_state.get("li_meta") or ("Your Name", "")
    gen = st.session_state.get("_li_posts_gen", 0)
    for i, (tab, p) in enumerate(zip(st.tabs([f"Variant {i + 1}" for i in range(len(posts))]), posts)):
        with tab:
            text = ui.field(st.text_area, "Edit your post", f"li_t_{gen}_{i}", _full(p), height=280)
            if text != _full(p):  # keep edits when switching tools and in the backup
                p.update(post=text, hashtags=[])
            st.caption(f"{len(text):,} / 3,000 characters" + (" ⚠️ too long for LinkedIn" if len(text) > 3000 else ""))
            st.markdown(f'<div class="lcard"><div class="who">{html.escape(who)}</div><div class="sub">{html.escape(sub)} · now · 🌐</div>'
                        f'{html.escape(text)}</div>', unsafe_allow_html=True)
            st.download_button("⬇️ Save .txt", text, f"linkedin_post_{i + 1}.txt", key=f"li_d_{i}", on_click="ignore")
            with st.expander("📋 Copy the text"):
                st.code(text, language=None, wrap_lines=True)
