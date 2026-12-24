"""Pick the best moments of a transcript: Claude when an API key is set, a heuristic otherwise."""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Callable

import numpy as np

FILLER_START = {"so", "and", "but", "um", "uh", "like", "yeah", "okay", "ok", "right", "anyway",
                "well", "because", "or", "mm", "hmm"}
HOOK_START = ("you ", "why ", "how ", "what ", "the secret", "nobody", "stop ", "never ", "most people",
              "here's", "here is", "if you", "the biggest", "the best", "the worst", "i made", "i lost",
              "the truth", "this is", "don't", "do not", "everyone", "the reason", "imagine", "i quit",
              "the problem", "the one", "the first", "the only")
POWER = set("""money secret mistake mistakes never always best worst crazy insane actually truth
million billion fail failed failure love hate scared afraid dead died broke rich quit fired hack
simple easy hard impossible wrong right shocking honest honestly lie lied stupid genius ultimate
free mindset habit habits rule rules lesson lessons regret biggest nobody everyone dangerous""".split())
STOP = set("""the a an and or but if then so to of in on at for with from by is are was were be been
being it its this that these those i you he she we they me him her us them my your his our their
what which who whom whose when where why how all any both each few more most other some such no nor
not only own same than too very can will just don should now do does did have has had having about
into over after before again further once here there out up down off going gonna want know like
really yeah okay right think thing things get got make made say said one two people would could also
something because there's that's it's don't i'm you're they're we're""".split())


def _clean(t: str) -> str:
    return re.sub(r"[^\w'$%]+", "", t.lower())


def sentences(words: list[dict]) -> list[dict]:
    out, cur, i0 = [], [], 0
    for i, w in enumerate(words):
        if cur and w["s"] - cur[-1]["e"] > 1.0:
            out.append((i0, cur))
            cur = []
        if not cur:
            i0 = i
        cur.append(w)
        if w["w"].endswith((".", "?", "!", "…")) or len(cur) >= 45:
            out.append((i0, cur))
            cur = []
    if cur:
        out.append((i0, cur))
    return [{"s": c[0]["s"], "e": c[-1]["e"], "i0": i, "i1": i + len(c) - 1,
             "text": " ".join(x["w"] for x in c)} for i, c in out]


# ---------------------------------------------------------------- Claude

SYSTEM = ("You are a senior short-form video editor who has cut thousands of viral clips for TikTok, "
          "Instagram Reels and YouTube Shorts. You pick moments that stop the scroll and keep people "
          "watching to the end, and you never misrepresent what the speaker said.")

TOOL = {
    "name": "submit_clips",
    "description": "Submit the selected clips, best first.",
    "input_schema": {
        "type": "object",
        "properties": {
            "clips": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "start": {"type": "number", "description": "seconds, a sentence start"},
                        "end": {"type": "number", "description": "seconds, a sentence end"},
                        "title": {"type": "string"},
                        "hook": {"type": "string"},
                        "caption": {"type": "string"},
                        "hashtags": {"type": "array", "items": {"type": "string"}},
                        "score": {"type": "integer", "minimum": 0, "maximum": 100},
                        "reason": {"type": "string", "description": "one sentence: why it works"},
                        "emphasis": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["start", "end", "title", "hook", "caption", "hashtags", "score",
                                 "reason"],
                },
            }
        },
        "required": ["clips"],
    },
}


def _prompt(sents: list[dict], n: int, min_len: int, max_len: int, language: str, closing: str) -> str:
    lines = "\n".join(f"[{s['s']:.1f}-{s['e']:.1f}] {s['text']}" for s in sents)
    lang_note = ""
    if language and language != "en":
        lang_note = (f"\n- The transcript language code is '{language}'. Write hook, title, caption "
                     f"and hashtags in that language.")
    return f"""Here is a video transcript. Each line is one sentence: [start-end] text, times in seconds.

<transcript>
{lines}
</transcript>

Find the {n} best moments to cut into standalone vertical clips for TikTok, Reels and Shorts.

Rules:
- Each clip is {min_len}-{max_len} seconds long. start must be a sentence start and end a sentence end from the transcript.
- The first 3 seconds must grab attention on their own: a bold claim, a question, a surprising fact, strong emotion or a story opening. Never start mid-thought or on filler ("so", "um", "and yeah").
- The clip must make sense without the rest of the video and end on a payoff (punchline, conclusion, reveal), not mid-thought.
- Prefer concrete advice, contrarian takes, numbers, stories with tension, funny or emotional moments and quotable lines.
- Clips must not overlap. score is 0-100 for how likely the clip is to perform; be honest and spread the scores.
- hook: on-screen text for the first seconds, at most 8 words, makes people keep watching, true to the clip, no emojis or hashtags.
- title: YouTube Shorts title, at most 70 characters.
- caption: a 1-2 sentence post caption for TikTok/Instagram, without hashtags.
- hashtags: 3-6 relevant hashtags without the # sign.
- emphasis: 2-8 single words spoken in the clip that carry its meaning (they get highlighted in captions).
- If there are fewer than {n} good moments, return fewer.{lang_note}

{closing}"""


def _windows(sents: list[dict]) -> list[list[dict]]:
    """~25k words per request keeps prompts well inside the context window."""
    windows, cur, count = [], [], 0
    for s in sents:
        cur.append(s)
        count += len(s["text"].split())
        if count > 25000:
            windows.append(cur)
            cur, count = cur[-20:], 0  # small overlap
    if cur:
        windows.append(cur)
    return windows


def _claude_window(client, model: str, sents: list[dict], n: int, min_len: int, max_len: int,
                   language: str) -> list[dict]:
    prompt = _prompt(sents, n, min_len, max_len, language, "Call submit_clips with your picks, best first.")
    resp = client.messages.create(
        model=model,
        max_tokens=16000,  # thinking counts toward this
        system=SYSTEM,
        tools=[TOOL],
        tool_choice={"type": "auto"},  # current Sonnet and Opus models reject a forced tool
        messages=[{"role": "user", "content": prompt}],
    )
    for block in resp.content:
        if getattr(block, "type", "") == "tool_use":
            clips = block.input.get("clips", [])
            return [c for c in clips if isinstance(c, dict) and "start" in c and "end" in c]
    raise RuntimeError(f"Claude returned no clips (stop reason: {resp.stop_reason})")


def claude_pick(sents: list[dict], n: int, min_len: int, max_len: int, api_key: str, model: str,
                language: str, progress: Callable | None = None) -> list[dict]:
    import anthropic

    client = anthropic.Anthropic(api_key=api_key, max_retries=3, timeout=300)
    windows = _windows(sents)
    per = n if len(windows) == 1 else math.ceil(n * 1.5 / len(windows)) + 1
    picks: list[dict] = []
    for i, win in enumerate(windows):
        if progress:
            progress(i / len(windows), f"Claude is reading the transcript ({i + 1}/{len(windows)})")
        picks.extend(_claude_window(client, model, win, per, min_len, max_len, language))
    return picks


# ---------------------------------------------------------------- modelmux gateway

def modelmux_pick(sents: list[dict], n: int, min_len: int, max_len: int, url: str, route: str,
                  language: str, progress: Callable | None = None) -> tuple[list[dict], dict]:
    """Pick clips through a modelmux gateway (https://github.com/BytesofTay/modelmux).

    The gateway chooses the model for the route, retries and falls back when a provider fails, and
    checks the reply against the clip schema before it gets here. Returns (clips, info), where info
    says which model answered, what it cost and how many attempts failed on the way."""
    import json

    import requests

    base = url.strip().rstrip("/")
    windows = _windows(sents)
    per = n if len(windows) == 1 else math.ceil(n * 1.5 / len(windows)) + 1
    picks: list[dict] = []
    info: dict = {"provider": None, "model": None, "cost_usd": 0.0, "latency_ms": 0, "failed_attempts": 0}
    for i, win in enumerate(windows):
        if progress:
            progress(i / len(windows), f"modelmux is reading the transcript ({i + 1}/{len(windows)})")
        body: dict = {
            "messages": [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": _prompt(win, per, min_len, max_len, language,
                                                    'Reply with one JSON object {"clips": [...]}, best first.')},
            ],
            "max_tokens": 8000,
            "timeout_ms": 240_000,  # a whole transcript takes longer than the gateway's 30 s default
            "json_schema": TOOL["input_schema"],
        }
        if route.strip():
            body["model" if "/" in route else "route"] = route.strip()
        try:
            r = requests.post(f"{base}/v1/chat", json=body, timeout=(10, 900))
        except requests.RequestException as e:
            raise RuntimeError(f"couldn't reach modelmux at {base} ({type(e).__name__})") from None
        try:
            data = r.json()
        except ValueError:
            raise RuntimeError(f"modelmux at {base} answered HTTP {r.status_code} without JSON") from None
        attempts = data.get("attempts") or []
        if r.status_code != 200:
            why = "; ".join(f"{a.get('provider')}/{a.get('model')}: {a.get('error') or a.get('outcome')}"
                            for a in attempts[:4])
            raise RuntimeError(f"modelmux: {data.get('error', f'HTTP {r.status_code}')}" + (f" ({why})" if why else ""))
        parsed = data.get("parsed")
        if not isinstance(parsed, dict):
            parsed = json.loads(data.get("content") or "{}")
        clips = parsed.get("clips", []) if isinstance(parsed, dict) else []
        picks.extend(c for c in clips if isinstance(c, dict) and "start" in c and "end" in c)
        info["provider"], info["model"] = data.get("provider"), data.get("model")
        info["latency_ms"] += int(data.get("latencyMs") or 0)
        info["failed_attempts"] += sum(1 for a in attempts if a.get("outcome") not in ("ok", "skipped"))
        cost = data.get("costUsd")
        info["cost_usd"] = None if cost is None or info["cost_usd"] is None else round(info["cost_usd"] + cost, 6)
    if not picks:
        raise RuntimeError("modelmux returned no clips")
    return picks, info


# ---------------------------------------------------------------- heuristic

def _hook_score(text: str) -> float:
    t = text.lower().strip()
    first = _clean(t.split(" ", 1)[0]) if t else ""
    score = 0.0
    if first in FILLER_START:
        score -= 3
    if t.startswith(HOOK_START):
        score += 2.5
    if "?" in t:
        score += 2
    if re.search(r"\d", t):
        score += 1.5
    n = len(t.split())
    if 4 <= n <= 14:
        score += 1
    return score


LEAD_FILLER = ("you know", "i mean", "all right", "basically", "so", "and", "but", "well", "okay", "ok",
               "like", "yeah", "now", "alright", "um", "uh", "anyway", "right", "honestly", "look")
NUMBER_WORD = re.compile(r"\b(two|three|four|five|six|seven|eight|nine|ten|hundred|thousand|million|billion)\b")


def _tidy(text: str) -> str:
    """Drop throat-clearing from the front of a sentence: 'Basically, so the trick is' -> 'The trick is'."""
    t = text.strip()
    changed = True
    while changed:
        changed = False
        low = t.lower()
        for f in LEAD_FILLER:
            if low.startswith(f) and len(t) > len(f) and t[len(f)] in " ,":
                rest = t[len(f):].lstrip(" ,")
                if len(rest.split()) >= 3:
                    t, changed = rest, True
                    break
    return t[:1].upper() + t[1:]


def _shorten(text: str, max_words: int = 14) -> str:
    ws = text.split()
    if len(ws) <= max_words:
        return text.rstrip(".,;:")
    for k in range(max_words, 3, -1):  # prefer ending on a clause boundary
        if ws[k - 1].endswith((",", ";", ":")):
            return " ".join(ws[:k]).rstrip(",;:") + "…"
    return " ".join(ws[:10]).rstrip(",;:") + "…"


def _hook_line(clip_sents: list[dict]) -> str:
    """The most hook-like sentence near the start of the clip (not just the first one)."""
    best, best_score = "", -1e9
    for k, sent in enumerate(clip_sents[:5]):
        text = _tidy(sent["text"])
        n = len(text.split())
        if n < 3:
            continue
        toks = [_clean(w) for w in text.split()]
        score = (_hook_score(text) + sum(t in POWER for t in toks) * 0.8
                 + (1.0 if NUMBER_WORD.search(text.lower()) else 0.0)
                 + (1.0 if n <= 10 else 0.0) - (1.5 if n > 18 else 0.0) - k * 0.4)
        if score > best_score:
            best, best_score = text, score
    return best or _tidy(clip_sents[0]["text"])


def heuristic_pick(words: list[dict], sents: list[dict], n: int, min_len: int, max_len: int,
                   energy: np.ndarray | None, hop: float = 0.5) -> list[dict]:
    cands = []
    for i in range(len(sents)):
        hook = _hook_score(sents[i]["text"])
        for j in range(i, len(sents)):
            dur = sents[j]["e"] - sents[i]["s"]
            if dur > max_len:
                break
            if dur < min_len:
                continue
            ws = words[sents[i]["i0"]: sents[j]["i1"] + 1]
            toks = [_clean(w["w"]) for w in ws]
            power = sum(t in POWER for t in toks) / max(len(toks), 1) * 100
            rate = len(ws) / max(dur, 1)
            e = 0.0
            if energy is not None and len(energy) > 1:
                a, b = int(sents[i]["s"] / hop), max(int(sents[i]["s"] / hop) + 1, int(sents[j]["e"] / hop))
                e = float(np.mean(energy[a:b])) if a < len(energy) else 0.0
            end_t = sents[j]["text"].rstrip()
            payoff = (1.0 if end_t.endswith(("!", ".")) else -1.0) + (0.5 if re.search(r"\d", end_t) else 0)
            mid = (min_len + max_len) / 2
            score = (hook * 1.6 + min(power, 4) * 0.6 + min(max(rate - 2.0, 0), 1.5) * 1.2
                     + e * 2.0 + payoff - abs(dur - mid) / max(mid, 1) * 1.0)
            cands.append((score, i, j))
    cands.sort(reverse=True)
    chosen: list[tuple] = []
    for score, i, j in cands:
        s, e = sents[i]["s"], sents[j]["e"]
        if any(not (e <= sents[ci]["s"] or s >= sents[cj]["e"]) for _, ci, cj in chosen):
            continue
        chosen.append((score, i, j))
        if len(chosen) >= n:
            break
    if not chosen:
        return []
    lo, hi = min(c[0] for c in chosen), max(c[0] for c in chosen)
    out = []
    for score, i, j in chosen:
        ws = words[sents[i]["i0"]: sents[j]["i1"] + 1]
        line = _hook_line(sents[i:j + 1])
        hook = _shorten(line)
        title = line.rstrip(".,;:")
        if len(title) > 70:
            title = title[:70].rsplit(" ", 1)[0].rstrip(",;:") + "…"
        content = [_clean(w["w"]) for w in ws]
        freq = Counter(t for t in content if len(t) > 4 and t not in STOP and t.isalpha())
        tags = [t for t, _ in freq.most_common(4)]
        emph = sorted({w["w"].strip(".,!?").lower() for w in ws
                       if _clean(w["w"]) in POWER or re.search(r"\d", w["w"])})[:8]
        norm = 55 + 35 * ((score - lo) / (hi - lo) if hi > lo else 1)
        out.append({
            "start": sents[i]["s"], "end": sents[j]["e"],
            "title": title, "hook": hook,
            "caption": " ".join(s["text"] for s in sents[i:i + 2])[:180],
            "hashtags": tags, "score": int(round(norm)),
            "reason": "Picked by the offline scorer (hook strength, energy, pace). Add a Claude API key for smarter picks.",
            "emphasis": emph,
        })
    return out


# ---------------------------------------------------------------- shared

def _snap(c: dict, sents: list[dict], min_len: int, max_len: int) -> tuple[int, int] | None:
    if not sents:
        return None
    s_idx = min(range(len(sents)), key=lambda k: abs(sents[k]["s"] - float(c["start"])))
    e_idx = min(range(len(sents)), key=lambda k: abs(sents[k]["e"] - float(c["end"])))
    e_idx = max(e_idx, s_idx)
    while sents[e_idx]["e"] - sents[s_idx]["s"] < min_len and e_idx + 1 < len(sents):
        e_idx += 1
    while sents[e_idx]["e"] - sents[s_idx]["s"] > max_len + 4 and e_idx > s_idx:
        e_idx -= 1
    if sents[e_idx]["e"] - sents[s_idx]["s"] < min(min_len, 8):
        return None
    return s_idx, e_idx


def pick_clips(transcript: dict, n: int, min_len: int, max_len: int, settings: dict,
               energy: np.ndarray | None = None, progress: Callable | None = None,
               details: dict | None = None) -> tuple[list[dict], str]:
    """Returns (clips, method). Each clip has start/end snapped to sentence boundaries.

    Order: a modelmux gateway if one is set, then Claude directly if there is a key, then the
    offline scorer. `details` (if given) is filled with which model answered and its cost."""
    words = [w for seg in transcript.get("segments", []) for w in seg["words"]]
    sents = sentences(words)
    if not sents:
        return [], "none"
    total = sents[-1]["e"] - sents[0]["s"]
    max_len = max(max_len, min_len + 5)
    if total < min_len:
        min_len = max(5, int(total * 0.6))
    method = "heuristic"
    raw: list[dict] = []
    key = settings.get("anthropic_api_key", "")
    mux = str(settings.get("modelmux_url") or "").strip()
    if mux:
        try:
            raw, info = modelmux_pick(sents, n, min_len, max_len, mux, str(settings.get("modelmux_route") or ""),
                                      transcript.get("language", ""), progress)
            method = "modelmux"
            if details is not None:
                details.update(info)
        except Exception as e:  # gateway down or every model failed: fall through to the next picker
            print(f"modelmux could not pick clips, trying the next picker: {type(e).__name__}: {e}")
            if progress:
                progress(0.5, "modelmux unavailable; trying the next picker")
            raw = []
    if not raw and key:
        try:
            raw = claude_pick(sents, n, min_len, max_len, key, settings.get("claude_model"),
                              transcript.get("language", ""), progress)
            method = "claude"
        except Exception as e:  # network/auth problems fall back to the offline scorer
            print(f"Claude could not pick clips, using the offline scorer: {type(e).__name__}: {e}")
            if progress:
                progress(0.5, f"Claude unavailable ({type(e).__name__}); using offline scorer")
            raw = []
    if not raw:
        raw = heuristic_pick(words, sents, n, min_len, max_len, energy)
        method = "heuristic"

    picked: list[dict] = []
    for c in sorted(raw, key=lambda x: -float(x.get("score", 0))):
        span = _snap(c, sents, min_len, max_len)
        if not span:
            continue
        a, b = sents[span[0]], sents[span[1]]
        if any(not (b["e"] <= p["start"] or a["s"] >= p["end"]) for p in picked):
            continue
        tags = [re.sub(r"[^\w]", "", t.lstrip("#")) for t in c.get("hashtags", [])]
        picked.append({
            "start": round(a["s"], 3), "end": round(b["e"], 3),
            "title": str(c.get("title", ""))[:100].strip(),
            "hook": str(c.get("hook", "")).strip(),
            "caption": str(c.get("caption", "")).strip(),
            "hashtags": [t for t in tags if t][:8],
            "score": int(c.get("score", 0)),
            "reason": str(c.get("reason", "")).strip(),
            "emphasis": [str(x).lower().strip(".,!?\"'") for x in c.get("emphasis", []) or []],
        })
        if len(picked) >= n:
            break
    return picked, method


def clip_words(words: list[dict], start: float, end: float, emphasis: list[str] | None = None) -> list[dict]:
    emph = {e.lower() for e in (emphasis or [])}
    out = []
    for w in words:
        if w["e"] <= start or w["s"] >= end:
            continue
        item = {"w": w["w"], "s": w["s"], "e": w["e"]}
        if emph and w["w"].lower().strip(".,!?\"'") in emph:
            item["emph"] = True
        out.append(item)
    return out
