"""Run: python scripts/check_env.py  -> verifies every dependency imports."""
import importlib
import os
import sys
from importlib import metadata

os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")
os.environ.setdefault("OTEL_SDK_DISABLED", "true")

PKGS = ["crewai", "streamlit", "pypdf", "python-pptx", "python-docx",
        "reportlab", "scikit-learn", "pandas", "python-dotenv", "arabic-reshaper", "python-bidi"]
MODS = ["crewai", "streamlit", "pypdf", "pptx", "docx", "reportlab", "sklearn", "pandas", "dotenv", "arabic_reshaper",
        "bidi"]

print(f"Python {sys.version.split()[0]}")
bad = 0
for pkg, mod in zip(PKGS, MODS):
    try:
        importlib.import_module(mod)
        print(f"  OK   {pkg:<14} {metadata.version(pkg)}")
    except Exception as exc:  # noqa: BLE001
        bad += 1
        print(f"  FAIL {pkg:<14} {exc}")
try:
    from crewai import LLM, Agent, Crew, Process, Task  # noqa: F401
    print("  OK   crewai API (Agent, Task, Crew, Process, LLM)")
except Exception as exc:  # noqa: BLE001
    bad += 1
    print(f"  FAIL crewai API: {exc}")
fonts = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "fonts")
for name in ("Vazirmatn-Regular.ttf", "Vazirmatn-Bold.ttf", "DejaVuSans.ttf"):
    if os.path.exists(os.path.join(fonts, name)):
        print(f"  OK   {name}")
    else:
        bad += 1
        print(f"  FAIL {name} is missing from assets/fonts (needed for Urdu and symbols in PDFs)")
sys.exit(1 if bad else 0)
