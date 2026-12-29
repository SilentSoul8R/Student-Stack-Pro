"""Workspace backup: export/restore your work as one JSON file.
Privacy: the API key, uploaded files and indexed documents are NEVER included."""
from __future__ import annotations

import json
from datetime import datetime, timezone

APP = "student-stack-pro"
VERSION = 1
MAX_BYTES = 8 * 1024 * 1024
LABELS = {"resume": "Resume", "_saved_doc_text": "Writer's Desk document", "research_out": "Research report",
          "rag_notes": "PDF notes", "rag_cards": "Flashcards", "rag_chat": "PDF chat", "slide_out": "Slide notes",
          "tt": "Timetable", "emails": "Emails", "li_posts": "LinkedIn posts"}


# ------------------------------------------------------------------ validation: one checker per key, returns None if unusable
def _text(v):
    return v if isinstance(v, str) and v else None


def _rows(*fields):
    """A list of dicts that all have the given text fields."""
    def check(v):
        rows = [r for r in v if isinstance(r, dict) and all(isinstance(r.get(f), str) for f in fields)] \
            if isinstance(v, list) else []
        return rows or None
    return check


def _table(v):
    return [r for r in v if isinstance(r, dict)] or None if isinstance(v, list) else None


def _research(v):
    ok = isinstance(v, dict) and isinstance(v.get("text"), str) and isinstance(v.get("topic"), str)
    return dict(topic=v["topic"], text=v["text"]) if ok else None


def _texts(v):
    return {k: t for k, t in v.items() if isinstance(t, str)} or None if isinstance(v, dict) else None


def _posts(v):
    rows = _rows("post")(v)
    return [dict(post=r["post"], hashtags=[str(h) for h in r.get("hashtags") or []]) for r in rows] if rows else None


def _meta(v):
    return [str(v[0]), str(v[1])] if isinstance(v, (list, tuple)) and len(v) == 2 else None


def _resume(v):
    return v if isinstance(v, dict) and any(v.values()) else None


def _timetable(v):
    from core.scheduler import DAYS
    if not isinstance(v, dict):
        return None
    try:
        blocks = [dict(day=b["day"], start=int(b["start"]), end=int(b["end"]), title=str(b["title"]), cat=str(b["cat"]))
                  for b in v["blocks"] if b["day"] in DAYS and 0 <= int(b["start"]) < int(b["end"]) <= 1440]
        days = [d for d in v["days"] if d in DAYS]
        out = dict(blocks=blocks, days=days, ws=int(v["ws"]), we=int(v["we"]),
                   unplaced={str(k): int(n) for k, n in (v.get("unplaced") or {}).items()})
    except (KeyError, TypeError, ValueError, AttributeError):
        return None
    for k in ("errors", "clash", "notes"):
        out[k] = [str(x) for x in v.get(k) or []]
    return out if days else None


CHECK = {"research_out": _research, "rag_notes": _text, "rag_cards": _rows("q", "a"), "rag_chat": _rows("role", "content"),
         "slide_out": _texts, "tt": _timetable, "emails": _rows("subject", "body"), "li_posts": _posts, "li_meta": _meta,
         "resume": _resume, "_saved_doc_text": _text, "_saved_doc_title": _text, "_tt_fixed_saved": _table,
         "_tt_tasks_saved": _table}


# ------------------------------------------------------------------ export / import

def collect(state) -> dict:
    data = {}
    for key, check in CHECK.items():
        val = check(state.get(key))
        if val is not None:
            data[key] = val
    return data


def to_json(state) -> str:
    payload = dict(app=APP, version=VERSION, created=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   data=collect(state))
    return json.dumps(payload, ensure_ascii=False, indent=1, default=str)


def parse(raw: bytes) -> dict:
    """Validate an uploaded backup; returns only known keys with usable content. Raises ValueError."""
    if len(raw) > MAX_BYTES:
        raise ValueError("Backup file is too large.")
    try:
        obj = json.loads(raw.decode("utf-8-sig"))
    except Exception:  # noqa: BLE001
        raise ValueError("This isn't a valid backup file.") from None
    if not isinstance(obj, dict) or obj.get("app") != APP or not isinstance(obj.get("data"), dict):
        raise ValueError("This file wasn't created by Student Stack Pro.")
    version = obj.get("version")
    if not isinstance(version, int):
        raise ValueError("This backup file is damaged (no version number).")
    if version > VERSION:
        raise ValueError("Backup was made by a newer version of the app.")
    out = collect(obj["data"])
    if not out:
        raise ValueError("The backup contains no data.")
    return out


def apply(state, data: dict) -> list[str]:
    """Write validated data into session state. Call BEFORE widgets are created in the current run."""
    restored = []
    for key, val in data.items():
        if key == "resume":
            from modules import resume as rs
            state["resume_pending"] = rs._with_ids(rs._coerce(val))
        elif key in ("_saved_doc_text", "_saved_doc_title"):
            state[key] = val
            state[key.removeprefix("_saved_")] = val
        elif key in ("_tt_fixed_saved", "_tt_tasks_saved"):
            state[key] = val
            for k in ("tt_fixed", "tt_tasks", "_tt_fixed_init", "_tt_tasks_init"):
                state.pop(k, None)
        else:
            state[key] = val
            if key in ("emails", "li_posts"):  # new generation -> editors show the restored text
                state[f"_{key}_gen"] = state.get(f"_{key}_gen", 0) + 1
        if key in LABELS:
            restored.append(LABELS[key])
    state.pop("ai_out", None)
    return restored


# ------------------------------------------------------------------ sidebar
def finish_restore() -> None:
    """Run at the very top of the app, before any widget exists."""
    import streamlit as st
    data = st.session_state.pop("_restore_data", None)
    if data:
        restored = apply(st.session_state, data)
        st.toast("Restored: " + (", ".join(restored) or "workspace"), icon="✅")


def sidebar_backup(slot) -> None:
    """Draw into a sidebar slot. Called AFTER the page, so the file contains the very latest edits."""
    import streamlit as st
    with slot.expander("💾 Save / restore my work"):
        has = bool(collect(st.session_state))
        st.download_button("⬇️ Download backup", to_json(st.session_state) if has else "", "student_stack_pro_backup.json",
                           "application/json", disabled=not has, width="stretch", on_click="ignore")
        st.caption("Includes your documents, resume, notes, cards and timetable. Never your API key or uploaded files.")
        up = st.file_uploader("Restore from backup (.json)", type=["json"], key="backup_file")
        if up is not None and st.button("♻️ Restore", width="stretch"):
            try:
                st.session_state["_restore_data"] = parse(up.getvalue())
            except ValueError as exc:
                st.error(str(exc))
            else:
                st.rerun()
