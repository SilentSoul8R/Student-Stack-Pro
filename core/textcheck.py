"""Local, offline grammar and style checks (no AI needed). Rules are deliberately cautious: few false alarms."""
from __future__ import annotations

import difflib
import html
import re

WEAK = r"\b(very|really|just|quite|actually|basically|literally|totally|simply|extremely|somewhat)\b"
CLICHES = ["at the end of the day", "think outside the box", "low-hanging fruit", "game changer",
           "paradigm shift", "synergy", "circle back", "touch base", "in today's fast-paced world",
           "it goes without saying", "needless to say", "last but not least"]
_PARTICIPLES = ("written|given|taken|made|done|seen|known|shown|held|built|sent|found|told|kept|left|lost|paid|put|read|said|"
                "sold|taught|thought|brought|bought|caught|chosen|driven|eaten|forgotten|hidden|spoken|stolen|thrown|worn|"
                "broken|drawn|grown|led|won|cut|set|begun|beaten|frozen|proven|run")
_NOT_PASSIVE = "tired|interested|excited|bored|worried|scared|pleased|married|supposed|used|need|indeed|hundred|red|bed|speed"
PASSIVE = (r"\b(?:is|are|was|were|be|been|being)\s+(?:not\s+)?(?:\w+ly\s+)?"
           rf"(?!(?:{_NOT_PASSIVE})\b)(?:\w{{2,}}ed|{_PARTICIPLES})\b")
REPEAT = r"\b(?!(?:that|had|bye|ha|no)\b)([^\W\d]+)\s+\1\b"

_CONTRACTIONS = {"dont": "don't", "doesnt": "doesn't", "didnt": "didn't", "cant": "can't", "couldnt": "couldn't",
                 "wouldnt": "wouldn't", "shouldnt": "shouldn't", "isnt": "isn't", "arent": "aren't", "wasnt": "wasn't",
                 "werent": "weren't", "hasnt": "hasn't", "havent": "haven't", "hadnt": "hadn't", "wont": "won't",
                 "im": "I'm", "ive": "I've", "youre": "you're", "theyre": "they're", "thats": "that's",
                 "alot": "a lot", "recieve": "receive", "definately": "definitely", "seperate": "separate",
                 "occured": "occurred", "untill": "until", "wich": "which", "becuase": "because", "beleive": "believe",
                 "goverment": "government", "enviroment": "environment", "tommorow": "tomorrow", "begining": "beginning"}
_PAST = {"went": "gone", "came": "come", "saw": "seen", "did": "done", "ate": "eaten", "wrote": "written", "took": "taken",
         "gave": "given", "began": "begun", "spoke": "spoken", "broke": "broken", "drove": "driven", "knew": "known"}
_BASE = {"went": "go", "came": "come", "saw": "see", "ate": "eat", "wrote": "write", "took": "take", "gave": "give",
         "began": "begin", "spoke": "speak", "broke": "break", "drove": "drive", "knew": "know", "bought": "buy",
         "made": "make", "got": "get", "said": "say", "told": "tell", "found": "find", "thought": "think", "had": "have",
         "was": "be", "sent": "send", "left": "leave", "wanted": "want", "liked": "like", "worked": "work",
         "played": "play", "studied": "study"}
_NEG3 = {"don't": "doesn't", "dont": "doesn't", "haven't": "hasn't", "havent": "hasn't"}


def _case(src: str, new: str) -> str:
    return new[0].upper() + new[1:] if src[:1].isupper() else new


# (pattern, message, replacement function) - each has one clearly correct fix
_GRAMMAR = [
    # "has went" -> "has gone"
    (rf"\b(has|have|had|having)\s+({'|'.join(_PAST)})\b", "Wrong verb form",
     lambda m: f"{m[1]} {_PAST[m[2].lower()]}"),
    # "didn't went" -> "didn't go"
    (rf"\b(did\s+not|didn't|didn’t|didnt)\s+({'|'.join(_BASE)})\b", "After “did not”, use the base verb",
     lambda m: f"{'didn' + chr(39) + 't' if m[1].lower() == 'didnt' else m[1]} {_BASE[m[2].lower()]}"),
    # "he don't" -> "he doesn't" (but "you and he don't" is right)
    (r"(?<!you and )(?<!she and )(?<!\bhe and )(?<!\bI and )(?<!does )(?<!did )\b(he|she|it)\s+(don't|don’t|dont|haven't|haven’t|havent)\b", "Verb doesn't match the subject",
     lambda m: f"{m[1]} {_NEG3[m[2].lower().replace('’', chr(39))]}"),
    (r"\b(could|should|would|must|might)\s+of\b(?!\s+course)", "“of” should be “have”", lambda m: f"{m[1]} have"),
    (r"\bmore\s+(better|worse|easier|faster|bigger|smaller|cheaper|stronger)\b", "Double comparative", lambda m: m[1]),
    (r"\b(discuss|discussed|discussing)\s+about\b", "“discuss” doesn't take “about”", lambda m: m[1]),
    (r"\b(informations|advices|equipments|furnitures|homeworks)\b", "This noun has no plural", lambda m: m[1][:-1]),
    (r"\b(a)\s+(?=(?:apple|error|example|idea|important|interesting|easy|early|old|open|orange|issue|animal|"
     r"answer|article|assignment|email|engineer|essay|exam|excellent|event|hour|honest)\b)",
     "Use “an” before a vowel sound", lambda m: _case(m[1], "an") + " "),
    (r"\b(an)\s+(?=(?:university|unique|user|useful|european|one|uniform|unit|book|student|teacher|good|new)\b)",
     "Use “a” before a consonant sound", lambda m: _case(m[1], "a") + " "),
    (r"\b(your)\s+(?=welcome\b(?!\s+(?:message|email|page|letter|note|gift|pack|back|party|speech)))",
     "Did you mean “you're”?", lambda m: _case(m[1], "you're") + " "),
    (r"\b(their)\s+(?=(?:is|are|was|were)\b)", "Did you mean “there”?", lambda m: _case(m[1], "there") + " "),
    (rf"\b({'|'.join(_CONTRACTIONS)})\b", "Spelling", lambda m: _case(m[1], _CONTRACTIONS[m[1].lower()])),
]


def sentences(text: str) -> list[str]:
    return [text[a:b] for a, b in _spans(text)]


def _spans(text: str) -> list[tuple[int, int]]:
    """(start, end) of every sentence. Handles Urdu/Arabic full stops and question marks too."""
    out, pos = [], 0
    for m in re.finditer(r"(?<=[.!?])\s+|(?<=[۔؟])\s*|\n{2,}|\Z", text):
        a, b = pos, m.start()
        while a < b and text[a].isspace():
            a += 1
        while b > a and text[b - 1].isspace():
            b -= 1
        if b > a:
            out.append((a, b))
        pos = m.end()
    return out


def count_syllables(word: str) -> int:
    w = re.sub(r"[^a-z]", "", word.lower())
    if not w:
        return 0
    n = len(re.findall(r"[aeiouy]+", w))
    if w.endswith("e") and not w.endswith("le") and n > 1:
        n -= 1
    return max(n, 1)


def analyze(text: str) -> dict:
    """Counts for any language; the readability score is English-only, so it is None for other scripts."""
    words = re.findall(r"[^\W_]+(?:[’'-][^\W_]+)*", re.sub(r"[\u064b-\u065f\u0670]", "", text))
    latin = [w for w in words if re.search(r"[A-Za-z]", w)]
    nw, ns = len(words), max(len(_spans(text)), 1)
    flesch, label = None, "—"
    if nw and len(latin) >= nw / 2:
        syl = sum(count_syllables(w) for w in latin)
        flesch = round(max(0.0, min(100.0, 206.835 - 1.015 * (nw / ns) - 84.6 * (syl / len(latin)))))
        label = ("Very easy" if flesch >= 80 else "Easy" if flesch >= 65 else "Standard" if flesch >= 50
                 else "Fairly hard" if flesch >= 30 else "Hard")
    elif nw:
        label = "score is for English only"
    return dict(words=nw, chars=len(text), sentences=ns if nw else 0,
                minutes=max(1, round(nw / 200)) if nw else 0, flesch=flesch, label=label)


def find_issues(text: str) -> list[dict]:
    """All suggestions, in order. Issues with a 'fix' key have one clear correction (see apply_fixes)."""
    issues: list[dict] = []

    def add(start, end, kind, msg, fix=None):
        issues.append(dict(start=start, end=end, kind=kind, msg=msg, **({} if fix is None else dict(fix=fix))))

    for rx, msg, repl in _GRAMMAR:
        for m in re.finditer(rx, text, re.I):
            if len(m.group(0)) > 1 and m.group(0).isupper():  # acronyms such as "IM"
                continue
            fix = repl(m)
            add(m.start(), m.end(), "grammar", f"{msg}: “{m.group(0).strip()}” → “{fix.strip()}”", fix)
    # "he dont" is one mistake, not also a separate "dont"
    issues = [i for i in issues if not any(o is not i and o["start"] <= i["start"] and i["end"] <= o["end"] and
                                           (o["end"] - o["start"]) > (i["end"] - i["start"]) for o in issues)]
    for m in re.finditer(r"(?<![\w.'’-])i(?=\s+[a-z]|['’](?:m|ve|ll|d)\b)(?!\.)", text):
        add(m.start(), m.end(), "grammar", "“I” is always a capital letter", "I")
    for m in re.finditer(REPEAT, text, re.I):
        add(m.start(), m.end(), "repeat", f"Repeated word: “{m.group(0)}”", m.group(1))
    for m in re.finditer(PASSIVE, text, re.I):
        add(m.start(), m.end(), "passive", f"Possible passive voice: “{m.group(0)}”")
    for m in re.finditer(WEAK, text, re.I):
        add(m.start(), m.end(), "weak", f"Weak/filler word: “{m.group(0)}” — consider removing")
    for c in CLICHES:
        for m in re.finditer(re.escape(c), text, re.I):
            add(m.start(), m.end(), "cliche", f"Cliché: “{m.group(0)}”")
    for a, b in _spans(text):
        n = len(text[a:b].split())
        if n > 30:
            add(a, b, "long", f"Long sentence ({n} words) — consider splitting")
        if text[a].isalpha() and text[a].islower() and not re.search(r"\b(?:e\.g|i\.e|etc|vs|dr|mr|ms|mrs|no)\.\s*$",
                                                                     text[:a], re.I):
            if not any(i["start"] == a and "fix" in i for i in issues):
                add(a, a + 1, "case", "Sentence should start with a capital letter", text[a].upper())
    issues.sort(key=lambda d: (d["start"], d["end"]))
    return issues


def apply_fixes(text: str) -> tuple[str, int]:
    """Apply every issue that has one clear correction. Returns (new text, number of fixes)."""
    done = 0
    for _ in range(3):  # a fix can reveal another one, e.g. "dont" at the start of a sentence
        out, pos, n = [], 0, 0
        for it in find_issues(text):
            if "fix" not in it or it["start"] < pos:
                continue
            out += [text[pos:it["start"]], it["fix"]]
            pos, n = it["end"], n + 1
        text = "".join(out) + text[pos:]
        done += n
        if not n:
            break
    return text, done


def highlight_html(text: str, issues: list[dict]) -> str:
    """Mark each issue. Long sentences get an underline so the smaller issues inside them stay visible."""
    small, end = [], 0
    for it in (i for i in issues if i["kind"] != "long"):
        if it["start"] >= end:
            small.append(it)
            end = it["end"]
    longs = [i for i in issues if i["kind"] == "long"]
    events = {0, len(text)} | {p for i in small + longs for p in (i["start"], i["end"])}
    points = sorted(events)
    out = []
    for a, b in zip(points, points[1:]):
        piece = html.escape(text[a:b])
        hit = next((i for i in small if i["start"] <= a < i["end"]), None)
        long = next((i for i in longs if i["start"] <= a < i["end"]), None)
        if hit:
            piece = f'<mark class="i-{hit["kind"]}" title="{html.escape(hit["msg"])}">{piece}</mark>'
        if long:
            piece = f'<span class="i-long" title="{html.escape(long["msg"])}">{piece}</span>'
        out.append(piece)
    return "".join(out)


def diff_html(old: str, new: str) -> str:
    a, b = re.findall(r"\s+|\S+", old), re.findall(r"\s+|\S+", new)
    out = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=len(a) + len(b) > 8000).get_opcodes():
        if op == "equal":
            out.append(html.escape("".join(a[i1:i2])))
        else:
            if i2 > i1:
                out.append(f"<del>{html.escape(''.join(a[i1:i2]))}</del>")
            if j2 > j1:
                out.append(f"<ins>{html.escape(''.join(b[j1:j2]))}</ins>")
    return "".join(out)
