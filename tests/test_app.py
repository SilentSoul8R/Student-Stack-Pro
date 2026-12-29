"""Runs the real app screens without a browser or an API key."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from streamlit.testing.v1 import AppTest  # noqa: E402

from core import backup, llm  # noqa: E402

PAGES = ["🏠 Home", "🔎 Research Agents", "✉️ Email Writer", "💼 LinkedIn Posts", "📚 PDF Study Lab", "🖼️ Slide Reader",
         "🗓️ Timetable Maker", "📝 Writer's Desk", "📄 Resume Studio"]
STUDY, SLIDES, TIMETABLE, DESK = PAGES[4], PAGES[5], PAGES[6], PAGES[7]


def app(page, **state):
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
    at.session_state["nav"] = page
    for k, v in state.items():
        at.session_state[k] = v
    return at.run()


def click(at, label):
    next(b for b in at.button if label in b.label).click()
    return at.run()


@pytest.fixture(autouse=True)
def no_real_key(monkeypatch):
    for name in ("GROQ_API_KEY", "REQUIRE_USER_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(llm, "warm_up", lambda: True)


@pytest.mark.parametrize("page", PAGES)
def test_every_page_opens(page):
    at = app(page)
    assert not at.exception and not at.error


def test_timetable_builds():
    at = click(app(TIMETABLE), "Build my timetable")
    assert not at.exception and not at.error and at.session_state["tt"]["blocks"]


def test_long_document_is_edited_completely(monkeypatch):
    monkeypatch.setattr(llm, "single", lambda *a, **k: a[3].split("TEXT:\n")[1])
    doc = "word " * 4000 + "THE ENDING"
    at = click(app(DESK, doc_text=doc, user_key="test"), "Run on document")
    at = click(at, "Replace document")
    assert at.session_state["doc_text"] == doc


def test_continue_writing_never_replaces_and_undo_works(monkeypatch):
    monkeypatch.setattr(llm, "single", lambda *a, **k: "next paragraph")
    at = app(DESK, doc_text="ORIGINAL", user_key="test", ed_action="Continue writing")
    at = click(at, "Run on document")
    assert not [b for b in at.button if "Replace" in b.label]
    at = click(at, "Add to the end")
    assert at.session_state["doc_text"] == "ORIGINAL\n\nnext paragraph"
    at = click(at, "Undo")
    assert at.session_state["doc_text"] == "ORIGINAL"


def test_restored_study_work_is_visible():
    at = app(STUDY, _restore_data=dict(rag_notes="MY NOTES", rag_cards=[dict(q="Q1", a="A1")]))
    assert any("MY NOTES" in m.value for m in at.markdown) and any("Q1" in m.value for m in at.markdown)
    at = app(SLIDES, _restore_data=dict(slide_out={"Summary": "MY SUMMARY"}))
    assert any("MY SUMMARY" in m.value for m in at.markdown)


def test_backup_has_latest_edit(monkeypatch):
    seen, original = [], backup.to_json
    monkeypatch.setattr(backup, "to_json", lambda s: seen.append(original(s)) or seen[-1])
    at = app(DESK)
    at.text_area(key="doc_text").set_value("LATEST EDIT").run()
    assert "LATEST EDIT" in seen[-1]


def test_edits_survive_switching_tools():
    at = app(PAGES[2], emails=[dict(subject="s", body="b")])
    next(t for t in at.text_area if t.label == "Body").set_value("EDITED").run()
    at.session_state["nav"] = PAGES[0]
    at.run()
    at.session_state["nav"] = PAGES[2]
    at.run()
    assert next(t for t in at.text_area if t.label == "Body").value == "EDITED"


def test_env_file_is_loaded(tmp_path):
    import os
    import shutil
    import subprocess
    shutil.copytree(ROOT / "core", tmp_path / "core")
    (tmp_path / ".env").write_text("GROQ_API_KEY=from_env_file\n")
    env = {k: v for k, v in os.environ.items() if k not in ("GROQ_API_KEY", "REQUIRE_USER_KEY")}
    out = subprocess.run([sys.executable, "-c", "from core import llm; print(llm.get_api_key())"], cwd=tmp_path, env=env,
                         capture_output=True, text=True, check=True)
    assert out.stdout.strip().endswith("from_env_file")
