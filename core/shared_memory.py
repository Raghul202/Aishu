"""
core/shared_memory.py — Server-wide shared conversation memory.

What this does:
  When person A says something to Aishu in a server, that exchange is stored
  as a "shared event" tagged with A's user_id, username, display_name, and
  the channel it happened in.

  When person C later asks Aishu something like:
    "what did Alex say earlier?" or "did anyone talk about gaming today?"
  — Aishu can recall those events naturally, just like a person who was
  present in the conversation would.

  Crucially:
  • Events are tagged by USER ID (not name) — username changes don't cause confusion.
  • Aishu decides herself whether to share based on context — she won't dump
    everything, she acts like a real person who remembers and chooses what to say.
  • Privacy: Aishu never reveals private DM content as shared events.
    Only server (guild) messages are stored in shared memory.
  • Per-guild: server A's shared memory is completely separate from server B's.

Stored in: data/shared/<guild_id>.json
Format per event:
  {
    "ts":           1710000000.0,       # unix timestamp
    "uid":          123456789,          # speaker's Discord user ID
    "username":     "alex#1234",        # at time of speaking
    "display_name": "Alex",
    "content":      "i really hate mondays",   # what they said (user message only)
    "topic":        "school"            # optional topic label or None
  }

Max events kept per guild: SHARED_MEM_LIMIT (default 60)
Events older than SHARED_MEM_TTL seconds are pruned on load.
"""

import json
import os
import re
import time
from typing import Optional

from core.logger import get_logger

log = get_logger("shared_mem")

SHARED_DIR      = "data/shared"
SHARED_MEM_LIMIT = 60          # max events stored per guild
SHARED_MEM_TTL   = 60 * 60 * 6  # 6 hours — older events pruned on load

# Regex that signals someone is asking about what others said
_ASKING_ABOUT_OTHERS = re.compile(
    r"\b(what did|what did .{1,30} say|did .{1,30} say|what was .{1,30} talking about|"
    r"tell me what .{1,30} said|what happened|what.{0,10} said earlier|"
    r"who said|anyone say|did someone say|what.{0,10} talking about)\b",
    re.IGNORECASE,
)

# Regex to extract a name from a query like "what did Alex say"
_NAME_FROM_QUERY = re.compile(
    r"\b(?:what did|did|what was|tell me what)\s+([A-Za-z0-9_]{2,32})\s+(?:say|said|talking)",
    re.IGNORECASE,
)


class SharedEvent:
    __slots__ = ("ts", "uid", "username", "display_name", "content", "topic")

    def __init__(self, ts: float, uid: int, username: str,
                 display_name: str, content: str, topic: Optional[str]):
        self.ts           = ts
        self.uid          = uid
        self.username     = username
        self.display_name = display_name
        self.content      = content
        self.topic        = topic

    def to_dict(self) -> dict:
        return {
            "ts":           self.ts,
            "uid":          self.uid,
            "username":     self.username,
            "display_name": self.display_name,
            "content":      self.content,
            "topic":        self.topic,
        }

    @staticmethod
    def from_dict(d: dict) -> "SharedEvent":
        return SharedEvent(
            ts=d.get("ts", 0.0),
            uid=int(d.get("uid", 0)),
            username=d.get("username", "unknown"),
            display_name=d.get("display_name", "unknown"),
            content=d.get("content", ""),
            topic=d.get("topic"),
        )

    def age_str(self) -> str:
        """Human-readable age: '2 min ago', '1 hr ago', etc."""
        secs = time.time() - self.ts
        if secs < 90:
            return "just now"
        if secs < 3600:
            m = int(secs / 60)
            return f"{m} min ago"
        if secs < 86400:
            h = int(secs / 3600)
            return f"{h} hr ago"
        d = int(secs / 86400)
        return f"{d} day{'s' if d>1 else ''} ago"


# ── Topic detection (reuse labels from ai.py style) ───────────────
_TOPIC_PATTERNS = [
    (re.compile(r"\b(game|gaming|minecraft|roblox|valorant|fortnite)\b", re.I), "gaming"),
    (re.compile(r"\b(food|eat|hungry|pizza|burger|snack|cookie)\b",      re.I), "food"),
    (re.compile(r"\b(school|homework|study|exam|class)\b",               re.I), "school"),
    (re.compile(r"\b(anime|manga|episode|series)\b",                     re.I), "anime"),
    (re.compile(r"\b(music|song|spotify|playlist)\b",                    re.I), "music"),
    (re.compile(r"\b(love|crush|relationship|boyfriend|girlfriend)\b",   re.I), "romance"),
    (re.compile(r"\b(sleep|tired|nap|bed)\b",                            re.I), "sleep"),
    (re.compile(r"\b(work|job|money|salary)\b",                          re.I), "work"),
    (re.compile(r"\b(movie|film|cinema|netflix)\b",                      re.I), "movies"),
]

def _detect_topic(text: str) -> Optional[str]:
    for pat, label in _TOPIC_PATTERNS:
        if pat.search(text):
            return label
    return None


class GuildSharedMemory:
    """Shared memory for one guild. Loaded lazily, saved lazily."""

    def __init__(self, guild_id: int):
        self.guild_id  = guild_id
        self._path     = os.path.join(SHARED_DIR, f"{guild_id}.json")
        self._events:  list[SharedEvent] = []
        self._dirty    = False
        self._last_save= 0.0
        self._load()

    def _load(self):
        if not os.path.exists(self._path):
            return
        try:
            with open(self._path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            now = time.time()
            self._events = [
                SharedEvent.from_dict(e)
                for e in raw
                if now - e.get("ts", 0) < SHARED_MEM_TTL
            ]
        except Exception as e:
            log.error(f"SharedMem load {self.guild_id}: {e}")
            self._events = []

    def _save(self, force=False):
        now = time.monotonic()
        if not force and (not self._dirty or now - self._last_save < 20):
            return
        try:
            os.makedirs(SHARED_DIR, exist_ok=True)
            with open(self._path, "w", encoding="utf-8") as f:
                json.dump([e.to_dict() for e in self._events], f,
                          separators=(",", ":"), ensure_ascii=False)
            self._dirty     = False
            self._last_save = now
        except Exception as e:
            log.error(f"SharedMem save {self.guild_id}: {e}")

    def flush(self):
        self._save(force=True)

    def record(self, uid: int, username: str, display_name: str, content: str):
        """
        Store one user message as a shared event.
        Skips very short messages (likely just reactions / greetings).
        """
        if len(content.strip()) < 8:
            return
        topic = _detect_topic(content)
        event = SharedEvent(
            ts=time.time(),
            uid=uid,
            username=username,
            display_name=display_name,
            content=content.strip()[:300],   # cap length
            topic=topic,
        )
        self._events.append(event)
        # Keep within limit — drop oldest first
        if len(self._events) > SHARED_MEM_LIMIT:
            self._events = self._events[-SHARED_MEM_LIMIT:]
        self._dirty = True
        self._save()

    def build_context_for(self, asking_uid: int, asking_text: str) -> str:
        """
        Called when building an AI prompt.
        Returns a natural-language block describing relevant recent events,
        ONLY if the current message seems to be asking about others.

        Rules:
        - If the message isn't asking about others → return "" (no noise)
        - Never include events from the person who is currently asking
          (they already know what they themselves said)
        - Events from other users are included with their display_name + uid
          so the AI can refer to them accurately
        - If a specific name is mentioned in the query, filter to that person
        - Max 8 events returned — don't flood the prompt
        """
        if not self._events:
            return ""

        text_lower = asking_text.lower()

        # Only inject if the question is about what others said/did
        is_asking = bool(_ASKING_ABOUT_OTHERS.search(asking_text))

        # Also inject if message contains "they" / "he" / "she" with a verb,
        # suggesting they're asking about someone else
        pronoun_ref = bool(re.search(
            r"\b(he|she|they|that person|that guy|that girl).{0,20}(said|told|talked|mentioned|asked)\b",
            asking_text, re.IGNORECASE
        ))

        if not is_asking and not pronoun_ref:
            return ""

        # Try to extract a specific name being asked about
        name_match = _NAME_FROM_QUERY.search(asking_text)
        filter_name = name_match.group(1).lower() if name_match else None

        # Collect relevant events (newest first, skip asker's own messages)
        now = time.time()
        relevant: list[SharedEvent] = []
        seen_uids: set[int] = set()

        for event in reversed(self._events):
            if event.uid == asking_uid:
                continue   # skip — they know what they said
            if now - event.ts > SHARED_MEM_TTL:
                continue

            # Name filter — if they asked about a specific person
            if filter_name:
                dn = event.display_name.lower()
                un = event.username.lower()
                if filter_name not in dn and filter_name not in un:
                    continue

            relevant.append(event)
            seen_uids.add(event.uid)
            if len(relevant) >= 8:
                break

        if not relevant:
            return ""

        # Build the block — clearly attributed by display_name AND uid
        lines = ["\n━━ WHAT OTHERS SAID RECENTLY (shared memory) ━━"]
        lines.append(
            "You were present for these conversations. You can reference them naturally "
            "if asked — but ONLY share what feels appropriate, like a real person would. "
            "Always attribute accurately: use their display name."
        )

        for ev in reversed(relevant):   # chronological order
            lines.append(
                f"• {ev.display_name} (ID {ev.uid}, @{ev.username}) "
                f"[{ev.age_str()}]: \"{ev.content}\""
            )

        lines.append(
            "If someone asks what a specific person said, you can tell them "
            "if it seems fine to share — but if it feels private or sensitive, "
            "just say you'd rather not spill other people's conversations."
        )

        return "\n".join(lines)

    def get_recent_for_display(self, n: int = 10) -> list[SharedEvent]:
        """Return n most recent events (for admin/debug use)."""
        return list(reversed(self._events[-n:]))


class SharedMemoryManager:
    """Singleton manager — one GuildSharedMemory per guild, loaded on demand."""

    def __init__(self):
        os.makedirs(SHARED_DIR, exist_ok=True)
        self._guilds: dict[int, GuildSharedMemory] = {}

    def _get(self, guild_id: int) -> GuildSharedMemory:
        if guild_id not in self._guilds:
            self._guilds[guild_id] = GuildSharedMemory(guild_id)
        return self._guilds[guild_id]

    def record(self, guild_id: int, uid: int, username: str,
               display_name: str, content: str):
        """Record a user message to this guild's shared memory."""
        if guild_id == 0:
            return   # DMs — never stored in shared memory
        self._get(guild_id).record(uid, username, display_name, content)

    def context_for(self, guild_id: int, asking_uid: int,
                    asking_text: str) -> str:
        """Return the shared memory block for the AI prompt, or ''."""
        if guild_id == 0:
            return ""   # DMs have no shared memory
        return self._get(guild_id).build_context_for(asking_uid, asking_text)

    def flush_all(self):
        for gsm in self._guilds.values():
            gsm.flush()


# Singleton
shared_mem = SharedMemoryManager()