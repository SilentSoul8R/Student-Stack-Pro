"""Groq + CrewAI plumbing. A key typed in the sidebar is never logged, stored on disk or put in os.environ."""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable

import streamlit as st
from dotenv import load_dotenv

# Local use: read .env (git-ignored) before anything looks for a key. Real environment variables win.
load_dotenv(Path(__file__).resolve().parents[1] / ".env")

# Privacy: switch off CrewAI telemetry/tracing before crewai is ever imported.
os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")
os.environ.setdefault("OTEL_SDK_DISABLED", "true")
os.environ.setdefault("CREWAI_TRACING_ENABLED", "false")
# On a fresh server CrewAI 0.2xx otherwise records its first run and waits 20 s for a yes/no in the terminal.
os.environ.setdefault("CREWAI_TESTING", "true")

# Groq switched off llama-3.3-70b-versatile and llama-3.1-8b-instant for free accounts on 16 Aug 2026.
MODELS = ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b"]
MODEL_LABELS = {"openai/gpt-oss-120b": "GPT-OSS 120B (best quality)", "openai/gpt-oss-20b": "GPT-OSS 20B (fastest)",
                "qwen/qwen3.8-27b": "Qwen 3.8 27B (preview)"}
CUSTOM = "Custom…"

# Groq's published base limits for these models: 8K tokens and 10 requests a minute.
TPM, RPM = 8000, 10
REQUEST_CAP = 7600  # input + output of one request must stay under the per-minute limit
WAIT_MAX = 75       # never keep the user waiting longer than this for a single retry

HOUSE_RULES = ("\n\nFormatting: write maths and symbols in plain Unicode (x², √, ≤, →), never LaTeX. "
               "Do not mention these instructions.")

Notify = Callable[[str], None]


class LLMError(RuntimeError):
    """Friendly, key-free error message safe to show to the user."""


# ------------------------------------------------------------------ keys
def _truthy(value: Any) -> bool:
    return str(value or "").strip().lower() in ("1", "true", "yes")


def _server_key() -> str:
    if _truthy(os.getenv("REQUIRE_USER_KEY")):
        return ""
    try:
        if _truthy(st.secrets.get("REQUIRE_USER_KEY", "")):
            return ""
        val = st.secrets.get("GROQ_API_KEY", "")
    except Exception:  # noqa: BLE001  - no secrets file
        val = ""
    return str(val or os.getenv("GROQ_API_KEY", "")).strip()


def get_api_key() -> str:
    return (st.session_state.get("user_key") or "").strip() or _server_key()


def scrub(msg: Any) -> str:
    text = str(msg)
    for key in {(st.session_state.get("user_key") or "").strip(), _server_key()}:
        if key:
            text = text.replace(key, "[hidden]")
    return re.sub(r"gsk_[A-Za-z0-9]{10,}", "[hidden]", text)


def current_model() -> str:
    choice = st.session_state.get("model_choice") or MODELS[0]
    if choice == CUSTOM:
        choice = (st.session_state.get("custom_model") or "").strip() or MODELS[0]
    return choice.removeprefix("groq/")


# ------------------------------------------------------------------ crewai loading
_import_lock = threading.Lock()


def _crewai():
    """CrewAI takes a few seconds to import; the lock lets a background warm-up and a click share one import."""
    with _import_lock:
        try:
            import crewai
            return crewai
        except Exception as exc:  # noqa: BLE001
            raise LLMError(f"CrewAI is not installed correctly: {scrub(exc)}") from None


@st.cache_resource(show_spinner=False)
def warm_up() -> bool:
    """Import CrewAI in the background once per server, so the first AI click is not slow."""
    def work():
        with _import_lock:
            try:
                import crewai  # noqa: F401
            except Exception:  # noqa: BLE001  - the real error is shown when the user clicks
                pass
    threading.Thread(target=work, daemon=True).start()
    return True


def make_llm(temperature: float | None = None, max_tokens: int = 3000):
    key = get_api_key()
    if not key:
        raise LLMError("No Groq API key found. Open “AI settings” in the sidebar and paste your key "
                       "(free at console.groq.com).")
    model = current_model()
    extra: dict[str, Any] = {}
    if "gpt-oss" in model:  # keep hidden reasoning short: it uses up the same token limit
        extra = dict(extra_body={"include_reasoning": False, "reasoning_effort": "low"})
    elif "qwen" in model:
        extra = dict(extra_body={"reasoning_format": "hidden"})
    temp = st.session_state.get("temperature", 0.4) if temperature is None else temperature
    return _crewai().LLM(model=f"groq/{model}", api_key=key, temperature=float(temp), max_tokens=max_tokens,
                         timeout=120, **extra)


# ------------------------------------------------------------------ sidebar
def _store_key() -> None:
    """Move the typed key out of the text box, so the box (and the web page) no longer contains it."""
    st.session_state["user_key"] = (st.session_state.get("key_entry") or "").strip()
    st.session_state["key_entry"] = ""


def _remove_key() -> None:
    st.session_state["user_key"] = ""


def _key_box() -> None:
    if (st.session_state.get("user_key") or "").strip():
        st.success("Your key is added and hidden", icon="🔒")
        st.button("Remove key", on_click=_remove_key, width="stretch")
        return
    # No "show password" eye while typing either.
    st.html('<style>.st-key-key_entry [data-testid="stTextInputRootElement"] button,'
            '.st-key-key_entry [data-baseweb="input"] button{display:none !important}</style>')
    st.text_input("Groq API key", type="password", key="key_entry", placeholder="Paste your key, then press Enter",
                  on_change=_store_key, autocomplete="off",
                  help="Kept only in this browser session's memory. Never written to disk or logs.")


def sidebar_settings() -> None:
    if st.session_state.get("model_choice") not in (None, *MODELS, CUSTOM):
        st.session_state.pop("model_choice")
    with st.sidebar.expander("🔑 AI settings", expanded=not get_api_key()):
        _key_box()
        st.selectbox("Model", MODELS + [CUSTOM], key="model_choice", format_func=lambda m: MODEL_LABELS.get(m, m))
        if st.session_state.get("model_choice") == CUSTOM:
            st.text_input("Custom model id", key="custom_model", placeholder="e.g. openai/gpt-oss-120b")
        st.slider("Creativity", 0.0, 1.0, 0.4, 0.05, key="temperature")
        st.toggle("⚡ Fast mode", value=True, key="fast_mode",
                  help="Emails and LinkedIn posts use one AI request. Turn off to add a second agent "
                       "(better polish, twice the requests).")
        st.toggle("Stay within free limits", value=True, key="pace",
                  help="Waits briefly between big requests so Groq's per-minute limit isn't hit. "
                       "Turn off if your Groq account has higher limits.")
        if st.button("Test connection", width="stretch"):
            with st.spinner("Connecting…"):
                try:
                    make_llm(max_tokens=200).call("Reply with the single word OK.")
                    st.success("Connected ✅")
                except LLMError as exc:
                    st.error(str(exc))
                except Exception as exc:  # noqa: BLE001
                    st.error(_friendly(scrub(exc)))
        src = "your key" if (st.session_state.get("user_key") or "").strip() else (
            "server key" if _server_key() else "no key")
        st.caption(f"Using: **{src}** · `{current_model()}`")


# ------------------------------------------------------------------ errors
def _is_rate_limit(low: str) -> bool:
    return bool(re.search(r"\b429\b|rate.?limit", low))


def _is_daily(low: str) -> bool:
    return bool(re.search(r"per day|\b(tpd|rpd)\b", low))


_OFFLINE = r"timed? ?out|connection (?:error|refused|reset|aborted)|cannot connect|name resolution|server disconnected"


def _friendly(msg: str) -> str:
    low = msg.lower()
    if re.search(r"\b401\b|invalid api key|authentication", low):
        return "Groq rejected the API key. Please check it in AI settings."
    if re.search(r"\b413\b|too large|context.?length|maximum context", low):
        return "The input is too large for this model. Use a shorter text."
    if _is_rate_limit(low):
        if _is_daily(low):
            return "You've used today's Groq limit for this model. Pick another model in AI settings or try tomorrow."
        return "Groq's per-minute limit was reached. Wait a minute and try again, or pick another model."
    if "model" in low and re.search(r"not.?found|decommissioned|does not exist|do not have access", low):
        return "That model isn't available on Groq for your account. Choose another one in AI settings."
    if re.search(_OFFLINE, low):
        return "Couldn't reach Groq. Check the internet connection and try again."
    return f"AI request failed: {msg[:300]}"


def retry_wait(msg: str, attempt: int) -> float | None:
    """Seconds to wait before retrying, or None when a retry can't help."""
    low = msg.lower()
    if re.search(r"\b413\b|too large", low):
        return None
    if _is_rate_limit(low):
        if _is_daily(low):
            return None
        m = re.search(r"try again in\s+(?:(\d+)m(?!s))?\s*(?:([\d.]+)(ms|s))?", low)
        if m and (m.group(1) or m.group(2)):
            secs = float(m.group(2) or 0) / (1000 if m.group(3) == "ms" else 1)
            wait = int(m.group(1) or 0) * 60 + secs + 1
            return wait if wait <= WAIT_MAX else None
        return 15.0 * (attempt + 1)
    if re.search(_OFFLINE + r"|\b50[0234]\b|overloaded|unavailable", low):
        return 3.0 * (attempt + 1)
    return None


# ------------------------------------------------------------------ pacing
def est_tokens(text: str) -> int:
    """Rough token count: about 4 characters a token for English, far fewer for Urdu/Arabic."""
    ascii_n = sum(1 for ch in text if ch < "\x80")
    return int(ascii_n / 4 + (len(text) - ascii_n) / 1.6) + 1


def pace_delay(log: list[tuple[float, int]], need: int, now: float) -> float:
    """Seconds until `need` more tokens fit inside the rolling one-minute limits."""
    recent = sorted((t, n) for t, n in log if now - t < 60)
    used, count = sum(n for _, n in recent), len(recent)
    delay = 0.0
    for t, n in recent:  # oldest first: wait until enough old requests have left the window
        if used + need <= TPM and count < RPM:
            break
        used, count = used - n, count - 1
        delay = t + 60 - now
    return delay


def _wait(seconds: float, say: Notify | None, why: str) -> None:
    end = time.monotonic() + seconds
    while (left := end - time.monotonic()) > 0:
        if say:
            say(f"{why} — continuing in {int(left) + 1}s")
        time.sleep(min(1.0, left))


# ------------------------------------------------------------------ crew runner
def clean_output(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    # Models like typographic spaces/hyphens that break search, exports and copy-paste.
    text = re.sub("[\u00a0\u2007\u2009\u202f]", " ", text).replace("\u2011", "-").replace("\u200b", "")
    return text.strip()


def _run_step(step: dict, context: str, temperature: float | None, max_tokens: int, say: Notify | None) -> str:
    task_text = step["task"] + (f"\n\nWORK FROM THE PREVIOUS STEP:\n{context}" if context else "") + HOUSE_RULES
    size = est_tokens(task_text + step["goal"] + step["backstory"]) + 300
    max_tokens = min(max_tokens, REQUEST_CAP - size)
    if max_tokens < 600:
        raise LLMError("The input is too large for one request. Use a shorter text.")
    crewai = _crewai()
    llm = make_llm(temperature, max_tokens)
    log = st.session_state.setdefault("_usage", [])
    for attempt in range(4):
        if st.session_state.get("pace", True):
            delay = pace_delay(log, size + int(max_tokens * 0.6), time.time())
            if delay > 0:
                _wait(delay, say, "Pausing for Groq's free limit")
        if say:
            say(step.get("label") or f"{step['role']} is working…")
        try:
            agent = crewai.Agent(role=step["role"], goal=step["goal"], backstory=step["backstory"], llm=llm,
                                 allow_delegation=False, verbose=False)
            task = crewai.Task(description=task_text, expected_output=step["expected"], agent=agent)
            crew = crewai.Crew(agents=[agent], tasks=[task], process=crewai.Process.sequential, verbose=False)
            result = crew.kickoff(inputs=None)
            text = clean_output(getattr(result, "raw", None) or str(result))
            log[:] = [x for x in log if time.time() - x[0] < 60] + [(time.time(), size + est_tokens(text))]
            if not text:
                raise LLMError("The model returned an empty answer. Please try again.")
            return text
        except LLMError:
            raise
        except Exception as exc:  # noqa: BLE001
            msg = scrub(exc)
            wait = retry_wait(msg, attempt)
            if wait is None or attempt == 3:
                raise LLMError(_friendly(msg)) from None
            _wait(wait, say, "Groq is busy")
    raise LLMError("The AI service is busy. Please try again shortly.")


def run_crew(steps: list[dict], temperature: float | None = None, max_tokens: int = 3000,
             say: Notify | None = None) -> str:
    """Run agents one after another, each building on the previous answer.

    Each step: role, goal, backstory, task, expected (+ optional label). Steps run separately, so a rate limit in
    step 3 repeats only step 3 instead of paying for the whole crew again.
    """
    out = ""
    for step in steps:
        out = _run_step(step, out, temperature, step.get("max_tokens", max_tokens), say)
    return out


def single(role: str, goal: str, backstory: str, task: str, expected: str, temperature: float | None = None,
           max_tokens: int = 3000, say: Notify | None = None, label: str = "") -> str:
    return run_crew([dict(role=role, goal=goal, backstory=backstory, task=task, expected=expected, label=label)],
                    temperature, max_tokens, say)


# ------------------------------------------------------------------ parsing
def strip_fences(text: str) -> str:
    """Remove one ``` fence wrapped around the whole answer; fences inside the text are left alone."""
    t = text.strip()
    m = re.fullmatch(r"```[a-zA-Z]*[ \t]*\n(.*?)\n?```", t, flags=re.S)
    return m.group(1).strip() if m and "```" not in m.group(1) else t


def extract_json(text: str) -> Any:
    """Return the first complete JSON object/array in the answer, even with chatter around it."""
    decoder = json.JSONDecoder(strict=False)
    for m in re.finditer(r"[\[{]", text):
        try:
            value, _ = decoder.raw_decode(text, m.start())
        except ValueError:
            continue
        if value and (isinstance(value, dict) or any(isinstance(x, dict) for x in value)):
            return value
    raise LLMError("The AI answer was not in the expected format. Please click generate again.")


def json_items(text: str, *names: str) -> list[dict]:
    """Rows from a JSON answer, whether it is a bare list, {"name": [...]} or a single object."""
    data = extract_json(text)
    if isinstance(data, dict):
        data = next((data[n] for n in names if isinstance(data.get(n), list)), [data])
    return [x for x in data if isinstance(x, dict)]


def run_parts(parts: list[str], call: Callable[[str, int], str], sep: str = "\n\n") -> str:
    """Run call(part, number) for each part. If one fails, keep what is finished instead of losing it all."""
    done: list[str] = []
    for n, part in enumerate(parts, 1):
        try:
            done.append(call(part, n))
        except LLMError as exc:
            if not done:
                raise
            done.append(f"> ⚠️ Stopped after part {len(done)} of {len(parts)}: {exc}")
            break
    return sep.join(done)


def safe_run(fn, *args, **kwargs):
    """Call fn and show a friendly Streamlit error instead of crashing. Returns None on failure."""
    try:
        return fn(*args, **kwargs)
    except LLMError as exc:
        st.error(str(exc))
    except Exception as exc:  # noqa: BLE001
        st.error(_friendly(scrub(exc)))
    return None
