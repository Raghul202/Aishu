"""
core/ai.py — AI engine with shared memory support.

What's new vs previous version:
- Imports shared_mem and injects its context block into the prompt
  ONLY when the current message seems to be asking about other people.
  Zero prompt overhead for normal messages.
- Everything else unchanged: parallel race, family IDs, topic hint,
  character-break rejection, persistent session.
"""

import concurrent.futures
import random
import re
import requests
import config
from core.memory import mem
from core.aishu_state import aishu
from core.shared_memory import shared_mem
from core.logger import get_logger

log = get_logger("ai")

_session = requests.Session()
_session.headers.update(config.AI_HEADERS)
_pool    = concurrent.futures.ThreadPoolExecutor(max_workers=4, thread_name_prefix="ai")

# ── Family IDs ────────────────────────────────────────────────────
FAMILY = {
    1280182802599383092: {
        "name":        "RavenAI",
        "role":        "big brother",
        "description": "quiet, smart, protective, a little nerdy. you look up to him.",
    },
    1156069336184787045: {
        "name":        "Mia",
        "role":        "older sister",
        "description": "loud, fashionable, obsessed with drama and music. you two bicker but love each other.",
    },
}

# ── Topic repetition detection ────────────────────────────────────
_TOPICS = [
    (re.compile(r"\b(cookie|biscuit)\b",                               re.I), "cookies"),
    (re.compile(r"\b(game|gaming|minecraft|roblox|valorant|fortnite)\b",re.I), "gaming"),
    (re.compile(r"\b(food|eat|hungry|pizza|burger|snack)\b",           re.I), "food"),
    (re.compile(r"\b(school|homework|study|exam|class)\b",             re.I), "school"),
    (re.compile(r"\b(anime|manga|episode|series)\b",                   re.I), "anime"),
    (re.compile(r"\b(music|song|spotify|playlist)\b",                  re.I), "music"),
    (re.compile(r"\b(sleep|tired|nap|bed)\b",                          re.I), "sleep"),
    (re.compile(r"\b(love|crush|relationship|boyfriend|girlfriend)\b", re.I), "romance"),
]

def _topic_hint(history: list, text: str) -> str:
    counts: dict[str, int] = {}
    for msg in list(history)[-10:]:
        if msg.get("role") == "user":
            for pat, label in _TOPICS:
                if pat.search(msg.get("content", "")):
                    counts[label] = counts.get(label, 0) + 1
    for pat, label in _TOPICS:
        if pat.search(text):
            counts[label] = counts.get(label, 0) + 1
    repeated = [t for t, c in counts.items() if c >= 3]
    if not repeated:
        return ""
    return (
        f"\n[you've been talking about {', '.join(repeated)} a lot — "
        f"naturally steer somewhere else if it fits]"
    )


# ── Prompt builder ────────────────────────────────────────────────
def _build_prompt(uid: int, guild_id: int, is_lover: bool,
                  history: list, text: str) -> str:
    parts = [config.AISHU_BACKSTORY, aishu.build_personality_block()]

    # Siblings block — always present, short
    parts.append(
        "\n━━ YOUR SIBLINGS (silent bot accounts, they don't chat) ━━"
        "\nRavenAI — <@1280182802599383092> — big brother"
        "\nMia — <@1156069336184787045> — older sister"
        "\nEveryone ELSE who messages you = a real person. Never call them Mia or Raven."
    )

    # Who is talking to Aishu right now
    um = mem.get(uid)
    if um:
        name = um.display_name or um.username
        identity = (
            f"\n━━ TALKING TO: {name} (ID {uid}, @{um.username}) ━━"
            f"\nThis is a real server member — not your family."
        )
        if is_lover:
            identity += (
                f"\nThis is your special person. You have real feelings for {name}. "
                "Be warm, a little nervous, caring — but still yourself."
            )
        elif aishu.is_top_fav(guild_id, uid):
            identity += f"\n{name} chats with you more than anyone here. you like them a lot."
        if um.has_longterm():
            identity += f"\nWhat you remember about them: {um.build_context()}"
        parts.append(identity)

    # Family mention — only when text references them
    for fid, info in FAMILY.items():
        if str(fid) in text or info["name"].lower() in text.lower():
            parts.append(
                f"\n[{info['name']} mentioned — that's your {info['role']}: "
                f"{info['description']} React like they're your actual sibling.]"
            )

    # ── Shared memory block — ONLY injected when relevant ─────────
    # shared_mem.context_for() returns "" for normal messages (zero overhead)
    shared_ctx = shared_mem.context_for(guild_id, uid, text)
    if shared_ctx:
        parts.append(shared_ctx)

    # Topic loop breaker — only when triggered
    hint = _topic_hint(history, text)
    if hint:
        parts.append(hint)

    return "".join(parts)


# ── Single model attempt ──────────────────────────────────────────
def _try(model: str, messages: list) -> str | None:
    try:
        r = _session.post(
            "https://openrouter.ai/api/v1/chat/completions",
            json={
                "model":       model,
                "messages":    messages,
                "max_tokens":  config.AI_MAX_TOKENS,
                "temperature": 0.85,
            },
            timeout=config.AI_TIMEOUT,
        )
        data = r.json()
        if "error" in data:
            log.warning(f"{model}: {data['error'].get('code','?')}")
            return None
        choices = data.get("choices")
        if not choices:
            return None

        choice  = choices[0]
        content = choice["message"].get("content")
        if not content or not isinstance(content, str):
            return None
        s = content.strip()
        if not s:
            return None

        # ── Detect truncation (finish_reason == "length") ─────────
        # If the model ran out of tokens mid-reply, the text will be
        # cut off. We fix it by appending a natural trailing "..."
        # so the message is never just silently chopped.
        finish_reason = choice.get("finish_reason", "stop")
        if finish_reason == "length":
            log.warning(f"{model} hit token limit — reply truncated, patching")
            # Trim to last complete sentence if possible
            for end_char in (".", "!", "?", "~", "♡", "💕"):
                idx = s.rfind(end_char)
                if idx > len(s) // 2:   # only trim if we keep >50% of text
                    s = s[:idx + 1]
                    break
            else:
                # No sentence end found — just mark as trailing off
                s = s.rstrip(",;: ") + "..."

        # ── Character-break rejection ──────────────────────────────
        lowered = s.lower()
        if any(phrase in lowered for phrase in (
            "as an ai", "i'm an ai", "i am an ai", "i'm a language model",
            "as a language model", "i'm just a bot", "i cannot",
            "how can i assist", "i'm here to help",
        )):
            log.warning(f"{model} broke character")
            return None

        return s
    except requests.exceptions.Timeout:
        log.warning(f"{model} timeout")
        return None
    except Exception as e:
        log.error(f"{model}: {e}")
        return None


# ── Parallel race for Tier-1 ──────────────────────────────────────
def _race(models: list[str], messages: list) -> str | None:
    futures = {_pool.submit(_try, m, messages): m for m in models}
    result  = None
    try:
        for fut in concurrent.futures.as_completed(futures, timeout=config.AI_TIMEOUT + 1):
            reply = fut.result()
            if reply:
                result = reply
                log.info(f"race won by {futures[fut]}")
                break
    except concurrent.futures.TimeoutError:
        log.warning("race timed out")
    finally:
        for fut in futures:
            fut.cancel()
    return result


# ── Main entry ────────────────────────────────────────────────────
def get_reply(uid: int, text: str, guild_id: int,
              username: str, display_name: str) -> str:
    """Blocking — always call via run_in_executor."""
    um       = mem.load(uid, username, display_name)
    is_lover = aishu.is_lover(uid)
    history  = list(um.short_term)

    messages = (
        [{"role": "system",
          "content": _build_prompt(uid, guild_id, is_lover, history, text)}]
        + history
        + [{"role": "user", "content": text}]
    )

    tier1 = config.FREE_MODELS[:3]
    tier2 = list(config.FREE_MODELS[3:12])
    tier3 = config.FREE_MODELS[12:]

    reply = _race(tier1, messages)
    if reply:
        return reply

    random.shuffle(tier2)
    for model in tier2:
        reply = _try(model, messages)
        if reply:
            log.info(f"tier2 via {model}")
            return reply

    for model in tier3:
        reply = _try(model, messages)
        if reply:
            log.info(f"tier3 via {model}")
            return reply

    return "ugh something's wrong on my end.. try again? 😭"