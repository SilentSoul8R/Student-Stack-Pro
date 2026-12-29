# 🎓 Student Stack Pro

An all-in-one AI workspace built with **Python · CrewAI · Groq · Streamlit**.

| Tool | What it does |
|---|---|
| 🔎 Research Agents | 3-agent crew (Researcher → Reviewer → Writer): reports, summaries, briefings, study guides. Optional live web search. |
| ✉️ Email Writer | Writer agent (plus a Proofreader with Fast mode off), multiple options, tone/language control, “open in mail app”. |
| 💼 LinkedIn Posts | Copywriter agent (plus a Strategist with Fast mode off), hooks, hashtags, live post preview. |
| 📚 PDF Study Lab | RAG over PDFs: notes, flashcards (Anki export), Q&A with page citations and follow-up questions. Hard questions are rewritten into textbook terms before searching. |
| 🖼️ Slide Reader | `.pptx`/PDF decks → slide-by-slide notes, summary, glossary, practice questions, cheat-sheet. |
| 🗓️ Timetable Maker | Deterministic clash-free scheduler + optional AI planner (AI output is validated), calendar (`.ics`) + CSV export. |
| 📝 Writer's Desk | Markdown editor, offline grammar checks with one-click fixes, readability score, AI rewrite of the whole document with diff and undo. |
| 📄 Resume Studio | Form → live preview → PDF / Word; AI polish that never changes your facts, tailor to a job ad, import from PDF, Word or pasted text. |

## 📥 Downloads
PDF, Word and Markdown for research, notes, slide notes and the editor · printable double-sided **flashcard PDF**, Quizlet CSV and Anki TSV · timetable CSV/.ics · resume PDF/Word. PDFs support **Urdu, Arabic and symbols** (fonts are bundled in `assets/fonts`).

**💾 Workspace backup (JSON)** in the sidebar saves and restores your documents, resume, notes, cards and timetable. It never contains your API key or uploaded files.

## Run locally
```bash
git clone https://github.com/<you>/student-stack-pro.git && cd student-stack-pro
python3.11 -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python scripts/check_env.py          # confirms every package imports
streamlit run app.py
```
Get a free key at <https://console.groq.com> and paste it in **AI settings** (sidebar), or copy `.env.example` to `.env` and put it there. Optional: `pip install -r requirements-optional.txt` for web search.

## 🔒 API-key privacy
* A key typed in the app is held **only in Streamlit session memory** — never written to disk, logs or `os.environ`.
* It's passed straight to CrewAI's `LLM` object; error messages are scrubbed so it can't leak.
* `.env` and `.streamlit/secrets.toml` are in `.gitignore`. **Never commit a real key.** If you ever do, revoke it in the Groq console.
* CrewAI telemetry/tracing is disabled in code.
* **Public deployments:** do *not* put your own key in secrets unless you accept strangers spending your quota. Either leave it unset (each visitor pastes their own key) or set `REQUIRE_USER_KEY = "true"`.

## 🚀 Deploy from GitHub (Streamlit Community Cloud)
1. Push this folder to a GitHub repo (`git init && git add . && git commit -m "init" && git push`). Check `git status` shows no `.env`/`secrets.toml`.
2. Go to <https://share.streamlit.io> → **New app** → pick the repo, branch `main`, file `app.py`.
3. **Advanced settings → Python version: 3.11.**
4. (Optional) **Secrets**: `GROQ_API_KEY = "gsk_..."` for a private/personal app, or `REQUIRE_USER_KEY = "true"` for a public one.
5. Deploy. First build takes a few minutes (CrewAI is large).

Docker: `docker build -t student-stack-pro . && docker run -p 8501:8501 student-stack-pro`

## Project layout
```
app.py                 navigation, home, error shield
core/llm.py            Groq+CrewAI runner, key handling, retries, JSON parsing
core/utils.py          PDF/PPTX/Word readers, chunking, retriever, md→PDF/Word
core/pdftext.py        Urdu/Arabic layout and symbol fonts for PDFs
core/backup.py         workspace backup: validate, save, restore
core/ui.py             shared look, progress line, download buttons
core/scheduler.py      timetable engine + AI-output validator + .ics
core/textcheck.py      offline grammar/style checks and fixes, diff
core/resume_render.py  resume HTML / PDF / DOCX
modules/*.py           one file per tool (UI + agents)
assets/fonts/          bundled PDF fonts and their licences
tests/                 offline tests of the logic and every screen (no API key needed)
```

## Notes & limits
* Groq limits accounts to roughly 8,000 tokens a minute per model. **Stay within free limits** (AI settings) spaces out large jobs and shows a countdown, so long PDFs can take a few minutes. Only the step that failed is retried.
* Default model: `openai/gpt-oss-120b`; use `openai/gpt-oss-20b` for speed. Groq removed `llama-3.3-70b-versatile` and `llama-3.1-8b-instant` from free accounts in August 2026. For newer models use **Custom…**; see the [Groq model list](https://console.groq.com/docs/models).
* Scanned PDFs/images need OCR, which isn't included.
* The app is pinned to CrewAI 0.x, which needs Python 3.10–3.13 (3.11 recommended).
* AI output can be wrong. Review it before sending or submitting.

## Tests
`pip install pytest && pytest -q` (offline; covers every screen, scheduler, retrieval, grammar, exports, backup and rate-limit handling).
