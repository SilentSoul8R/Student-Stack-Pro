import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import llm  # noqa: E402
from core import resume_render as rr  # noqa: E402
from core import scheduler as sc  # noqa: E402
from core import textcheck as tc  # noqa: E402
from core import utils  # noqa: E402

SAMPLE = dict(name="Ada Lovelace", title="Engineer", email="a@b.com", phone="123", location="Lahore",
              links="github.com/ada\nlinkedin.com/in/ada", summary="Builder of things.",
              skills="Languages: Python, C++\nTools: Git", certifications="AWS CCP",
              experience=[dict(role="Dev", company="X", location="Y", start="2023", end="Present",
                               bullets="- Built A\n- Shipped B")],
              education=[dict(degree="BSc CE", school="Example Univ", location="City", year="2026", details="")],
              projects=[dict(name="Proj", link="gh/p", bullets="Did it")])


def test_to_min():
    assert sc.to_min("9:30") == 570 and sc.to_min("09:00 PM") == 1260 and sc.to_min("12am") == 0
    assert sc.to_min("25:00") is None and sc.to_min("abc") is None and sc.to_min(None) is None


def test_greedy_no_overlap():
    fixed = [dict(day="Mon", start=540, end=630, title="Class", cat="class")]
    tasks = [dict(title="A", minutes=240, priority="High", session=60),
             dict(title="B", minutes=120, priority="Low", session=60)]
    days = sc.DAYS[:5]
    new, unplaced = sc.greedy_schedule(fixed, tasks, days, 480, 1320, buffer=10)
    assert not unplaced and sum(b["end"] - b["start"] for b in new) == 360
    assert not sc.find_conflicts(fixed + new)
    assert "<table" in sc.grid_html(fixed + new, days, 480, 1320)
    assert sc.ics_text(fixed + new).count("BEGIN:VEVENT") == len(fixed + new)


def test_unplaced_when_full():
    tasks = [dict(title="Huge", minutes=6000, priority="High", session=60)]
    _, unplaced = sc.greedy_schedule([], tasks, ["Mon"], 480, 600, buffer=0)
    assert unplaced["Huge"] > 0


def test_validate_ai():
    tasks = [dict(title="Study", minutes=120, priority="High", session=60)]
    raw = [dict(day="Monday", start="10:00", end="11:00", title="study"),
           dict(day="Mon", start="10:30", end="11:30", title="Study"),   # overlap
           dict(day="Sun", start="10:00", end="11:00", title="Study"),   # day not allowed
           dict(day="Tue", start="23:00", end="23:50", title="Study")]   # outside window
    ok = sc.validate_ai_blocks(raw, [], tasks, ["Mon", "Tue"], 480, 1320)
    assert len(ok) == 1 and ok[0]["day"] == "Mon"


def test_textcheck():
    t = "this is is a very long text. It was written by me."
    kinds = {i["kind"] for i in tc.find_issues(t)}
    assert {"repeat", "weak", "case", "passive"} <= kinds
    assert tc.analyze(t)["words"] > 5
    assert "<ins>" in tc.diff_html("a b c", "a x c")
    assert "<mark" in tc.highlight_html(t, tc.find_issues(t))


def test_retriever_and_docx():
    chunks = utils.chunk_pages([(1, "Photosynthesis converts light into chemical energy in plants. " * 5),
                                (2, "The French Revolution began in 1789 with the storming of the Bastille. " * 5)])
    hit = utils.Retriever(chunks).search("when did the French Revolution begin", 1)
    assert hit and hit[0]["page"] == 2
    assert utils.md_to_docx("# T\n- **a** b\n1. x\nplain", "Doc")[:2] == b"PK"
    assert utils.pack(["aa", "bb", "cc"], 6, len) == ["aa\n\nbb", "cc"]


def test_resume_outputs():
    for tpl in ("modern", "classic"):
        assert rr.to_pdf(SAMPLE, tpl, "#0ea5e9")[:4] == b"%PDF"
        assert "Ada Lovelace" in rr.to_html(SAMPLE, tpl)
    assert rr.to_docx(SAMPLE)[:2] == b"PK"
    assert rr.to_pdf(dict(name="X <&> Y"), "modern")[:4] == b"%PDF"   # escaping + sparse data


def test_pdf_exports():
    md = ("# Title\n\nSome **bold** and *italic* and `code` text — with “quotes” and emoji 😀 and Urdu اردو.\n\n"
          "- bullet one\n  - nested\n1. first\n> quote\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\n```\nprint(1)\n```\n---\n- [ ] task\n"
          "Broken **markup *here\n")
    assert utils.md_to_pdf(md, "My <Doc> & more")[:4] == b"%PDF"
    assert utils.md_to_pdf("")[:4] == b"%PDF"
    cards = [dict(q=f"Question {i}?", a="Answer " * (60 if i == 3 else 3)) for i in range(11)]
    assert utils.flashcards_pdf(cards)[:4] == b"%PDF"
    assert utils.flashcards_pdf([])[:4] == b"%PDF"
    assert utils.flashcards_csv(cards).count("\n") == 11


def test_backup_roundtrip():
    from core import backup
    state = {"rag_notes": "notes", "emails": [dict(subject="s", body="b")], "user_key": "gsk_SECRET123456789",
             "_saved_doc_text": "hello", "junk": 1, "tt": {}}
    raw = backup.to_json(state)
    assert "gsk_" not in raw and "junk" not in raw
    data = backup.parse(raw.encode())
    assert data["rag_notes"] == "notes" and data["_saved_doc_text"] == "hello" and "tt" not in data
    for bad in (b"not json", b'{"app":"other","data":{}}', b'{"app":"student-stack-pro","version":1,"data":{"x":1}}',
                b'{"app":"student-stack-pro","version":[1],"data":{"rag_notes":"x"}}'):
        try:
            backup.parse(bad)
            raise AssertionError("should fail")
        except ValueError:
            pass
    st_new: dict = {}
    assert "Writer's Desk document" in backup.apply(st_new, data)
    assert st_new["doc_text"] == "hello"


def test_scrub_hides_keys():
    llm.st.session_state["user_key"] = "gsk_abcdefghij1234567890"
    out = llm.scrub("boom gsk_abcdefghij1234567890 and gsk_zzzzzzzzzzzzzzzz")
    assert "gsk_" not in out
    llm.st.session_state.pop("user_key", None)


# ------------------------------------------------------------------ regressions
def _pdf_text(data):
    import io

    from pypdf import PdfReader
    return "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(data)).pages)


def test_no_merge_markers():
    root = Path(__file__).resolve().parents[1]
    for path in [*root.rglob("*.py"), *root.rglob("*.yml"), root / "README.md"]:
        if not {".venv", "venv"} & set(path.parts):
            lines = path.read_text(encoding="utf-8").splitlines()
            assert not [x for x in lines if x.startswith(("<" * 7, ">" * 7))], path


def test_urdu_and_symbols_in_pdf():
    text = _pdf_text(utils.md_to_pdf("# اردو نوٹس\n\nیہ ایک جملہ ہے۔\n\n- پہلا نکتہ\n\nx² ≤ √y → ∑ 😀 with اردو inside", "نوٹس"))
    assert "?" not in text and "≤" in text and "→" in text
    assert "?" not in _pdf_text(rr.to_pdf(dict(SAMPLE, name="عبداللہ خان", summary="یہ خلاصہ ہے۔")))
    assert "?" not in _pdf_text(utils.flashcards_pdf([dict(q="یہ کیا ہے", a="ایک کتاب")]))
    long = "یہ ایک لمبا جملہ ہے جو کئی سطروں پر جائے گا۔ " * 200
    assert utils.md_to_pdf(long)[:4] == b"%PDF"


def test_docx_tables_and_numbers():
    import io

    from docx import Document
    doc = Document(io.BytesIO(utils.md_to_docx("1. a\n2. b\n\ntext\n\n1. c\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\nیہ اردو ہے")))
    assert [c.text for c in doc.tables[0].rows[1].cells] == ["1", "2"]
    assert [p.text for p in doc.paragraphs if p.text[:1].isdigit()] == ["1. a", "2. b", "1. c"]
    assert any("w:bidi" in p._p.xml for p in doc.paragraphs)


def test_split_text_loses_nothing():
    for text in ("word " * 3000 + "END", "a\n\nb\n\n" * 500, "x" * 5000, "یہ جملہ ہے۔ " * 900, ""):
        parts = utils.split_text(text, 400, llm.est_tokens)
        assert "".join(parts) == text and all(llm.est_tokens(p) <= 400 for p in parts)


def test_search_matches_word_forms():
    chunks = [dict(page=1, text="Photosynthesis converts light into chemical energy in plants.", source="a"),
              dict(page=2, text="The French Revolution began in 1789 in Paris.", source="a")]
    assert utils.Retriever(chunks).search("photosynthetic organisms")[0]["page"] == 1


def test_ai_blocks_are_limited():
    tasks = [dict(title="A", minutes=60, priority="Low", session=60)]
    ok = sc.validate_ai_blocks([dict(day="Mon", start="08:00", end="22:00", title="A")] * 2, [], tasks, ["Mon"], 480, 1320)
    assert sum(b["end"] - b["start"] for b in ok) == 60
    fixed = [dict(day="Mon", start=540, end=600, title="C", cat="class")]
    touching = [dict(day="Mon", start="10:00", end="11:00", title="A")]
    assert not sc.validate_ai_blocks(touching, fixed, tasks, ["Mon"], 480, 1320, buffer=10)


def test_lunch_moves_and_tasks_merge():
    fixed = [dict(day="Mon", start=780, end=840, title="Class", cat="class")]
    lunch = sc.place_break(fixed, "Mon", 780, 840)
    assert lunch and not sc.find_conflicts(fixed + [lunch])
    merged = sc.merge_tasks([dict(title="A", minutes=60, priority="Low"), dict(title="a ", minutes=30, priority="High")])
    assert len(merged) == 1 and merged[0]["minutes"] == 90 and merged[0]["priority"] == "High"


def test_long_session_is_split_to_fit():
    fixed = [dict(day="Mon", start=540, end=600, title="C", cat="class")]
    new, unplaced = sc.greedy_schedule(fixed, [dict(title="A", minutes=90, priority="High", session=90)], ["Mon"], 480, 660, 0)
    assert not unplaced and sum(b["end"] - b["start"] for b in new) == 90


def test_grammar():
    text, n = tc.apply_fixes("she has went home and he dont care. i could of told them. It didn't went well.")
    assert text == "She has gone home and he doesn't care. I could have told them. It didn't go well." and n >= 5
    for good in ("The shop is open.", "There were seven people.", "I know that that is true.", "He had had enough.",
                 "Your welcome email arrived.", "It is an hour long.", "Use IM to reach me."):
        assert not tc.find_issues(good), good
    assert tc.analyze("یہ اردو کا جملہ ہے۔")["words"] == 5
    assert tc.analyze("یہ اردو کا جملہ ہے۔")["flesch"] is None


def test_highlight_keeps_text():
    import html
    import re
    text = "this is is very long " * 15 + "and he dont stop."
    marked = tc.highlight_html(text, tc.find_issues(text))
    assert html.unescape(re.sub(r"<[^>]+>", "", marked)) == text and "i-long" in marked and "i-grammar" in marked


def test_json_parsing():
    assert llm.json_items('Sure: [{"question":"q","answer":"a"}] Enjoy {x}', "cards") == [dict(question="q", answer="a")]
    assert llm.json_items('```json\n{"emails":[{"body":"a\nb"}]}\n```', "emails") == [dict(body="a\nb")]


def test_pacing_and_retry():
    assert llm.pace_delay([], 5000, 100) == 0
    assert llm.pace_delay([(90, 6000)], 5000, 100) == 50
    assert llm.pace_delay([(t, 10) for t in range(50, 60)], 10, 100) == 10
    assert llm.retry_wait("429 rate limit: try again in 12.5s", 0) == 13.5
    assert llm.retry_wait("429 tokens per day (TPD) try again in 5s", 0) is None
    assert llm.retry_wait("401 invalid api key", 0) is None


def test_only_failed_step_is_retried(monkeypatch):
    calls = []

    class Crew:
        def __init__(self, tasks, **_):
            self.task = tasks[0]

        def kickoff(self, **_):
            calls.append(self.task.description.split()[0])
            if calls == ["one", "two"]:
                raise RuntimeError("429 rate limit, try again in 1s")
            return self.task.description.split()[0].upper()

    from types import SimpleNamespace as NS
    fake = NS(Agent=lambda **k: NS(**k), Task=lambda **k: NS(**k), Crew=Crew, Process=NS(sequential=1))
    monkeypatch.setattr(llm, "_crewai", lambda: fake)
    monkeypatch.setattr(llm, "make_llm", lambda *a: None)
    monkeypatch.setattr(llm, "_wait", lambda *a: None)
    base = dict(role="r", goal="g", backstory="b", expected="e")
    assert llm.run_crew([dict(base, task="one"), dict(base, task="two"), dict(base, task="three")]) == "THREE"
    assert calls == ["one", "two", "two", "three"]


def test_resume_polish_keeps_facts():
    from modules import resume
    old = resume._with_ids(resume._coerce(SAMPLE))
    new = dict(name="Someone Else", summary="Better.", skills="Invented",
               experience=[dict(role="CEO", company="Google", start="1999", bullets="Led A")], education=[], projects=[])
    out = resume.keep_facts(old, new)
    assert out["name"] == "Ada Lovelace" and "Python" in out["skills"] and out["summary"] == "Better."
    assert out["experience"][0]["company"] == "X" and out["experience"][0]["bullets"] == "Led A"
    assert len(out["education"]) == 1


def test_sources_are_real():
    from modules import research
    out = research.add_sources("Fact [2].", [("T1", "http://one", ""), ("T2", "http://two", "")])
    assert "http://two" in out and "http://one" not in out
