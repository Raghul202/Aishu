"""
core/memory.py — Per-user memory keyed by Discord user ID.

Changes in this version:
- Memory is stored and retrieved by user_id (int) — changing username/nickname
  never creates a duplicate or loses old memory
- update_identity() keeps username/display_name fresh without touching facts
- No path changes — still data/users/<user_id>.json
"""

import json, os, re, time
from collections import deque
from datetime import datetime, timezone
from typing import Optional
import config
from core.logger import get_logger

log = get_logger("memory")

_FILLER = re.compile(
    r"^(hi|hey|hello|sup|yo|ok|okay|k|kk|sure|yep|yup|nah|nope|yes|no|"
    r"lol|lmao|haha|hehe|xd|thanks|thx|ty|thank you|bye|cya|gn|brb|afk|"
    r"👍|😂|💀|🔥|😭|💯)[!\s?.,]*$", re.IGNORECASE)

_PREF = re.compile(
    r"\b(i (love|like|enjoy|hate|dislike|prefer|adore|play|watch|read|"
    r"listen to|use|work (with|on)|study|main)|"
    r"my (favorite|favourite|fav) .{2,25} is\b)",
    re.IGNORECASE)

_FACT = re.compile(
    r"\b(my (name|age|job|hobby|pet|city|country|school|major|pronouns) is\b|"
    r"i'?m (\d{1,2}) years? old|i (have|own|got) (a |an )\w|"
    r"i (was born|grew up|live|moved) (in|at|to)\b)", re.IGNORECASE)

_Q_STARTS = ("what ","how ","why ","when ","where ","who ","can you ","do you ","explain ")

def _is_filler(t: str) -> bool:
    t = t.strip()
    return len(t) < 3 or bool(_FILLER.match(t))

def _is_q(t: str) -> bool:
    tl = t.strip().lower()
    return tl.endswith("?") or tl.startswith(_Q_STARTS)


class UserMemory:
    """
    All memory for one Discord user, keyed by their immutable user_id.
    Username and display_name are cosmetic — changing them does NOT create
    a new file or lose existing memories.
    """
    __slots__ = (
        "user_id", "username", "display_name", "first_seen",
        "message_count", "short_term", "facts", "preferences",
        "questions", "_dirty", "_last_save", "_path",
    )

    def __init__(self, user_id: int, data: dict, path: str):
        self._path        = path
        self._dirty       = False
        self._last_save   = 0.0
        now               = datetime.now(timezone.utc).isoformat()

        # Identity — always keyed by user_id, names are just display labels
        self.user_id      = user_id                               # immutable key
        self.username     = data.get("username",      str(user_id))
        self.display_name = data.get("display_name",  str(user_id))
        self.first_seen   = data.get("first_seen",    now)
        self.message_count= data.get("message_count", 0)

        self.short_term   = deque(data.get("short_term",   []), maxlen=config.SHORT_TERM_LIMIT)
        self.facts        = data.get("facts",        [])
        self.preferences  = data.get("preferences",  [])
        self.questions    = data.get("questions",    [])

    # ── Serialisation ─────────────────────────────────────────────
    def to_dict(self) -> dict:
        return {
            "user_id":      self.user_id,        # always saved — this is the key
            "username":     self.username,
            "display_name": self.display_name,
            "first_seen":   self.first_seen,
            "message_count":self.message_count,
            "short_term":   list(self.short_term),
            "facts":        self.facts,
            "preferences":  self.preferences,
            "questions":    self.questions,
        }

    def save(self, force=False):
        now = time.monotonic()
        if not force and (not self._dirty or now - self._last_save < 25):
            return
        try:
            with open(self._path, "w", encoding="utf-8") as f:
                json.dump(self.to_dict(), f, separators=(",", ":"), ensure_ascii=False)
            self._dirty     = False
            self._last_save = now
        except Exception as e:
            log.error(f"Save {self.user_id}: {e}")

    def flush(self):
        self.save(force=True)

    # ── Identity update — never loses memories ────────────────────
    def update_identity(self, username: str, display_name: str):
        """Refresh cosmetic labels. Memories are tied to user_id, not names."""
        changed = self.username != username or self.display_name != display_name
        if changed:
            self.username     = username
            self.display_name = display_name
            self._dirty       = True

    # ── Short-term conversation ───────────────────────────────────
    def push(self, role: str, content: str):
        self.short_term.append({"role": role, "content": content})
        self._dirty = True

    # ── Long-term extraction ──────────────────────────────────────
    def extract(self, text: str):
        if _is_filler(text):
            return
        t = text.strip()[:180]

        if _is_q(t) and len(t) > 20:
            if t not in self.questions:
                self.questions.append(t)
                if len(self.questions) > config.LONG_TERM_LIMIT:
                    self.questions.pop(0)
                self._dirty = True

        if _PREF.search(t):
            if t not in self.preferences:
                self.preferences.append(t)
                if len(self.preferences) > config.LONG_TERM_LIMIT:
                    self.preferences.pop(0)
                self._dirty = True
        elif _FACT.search(t):
            if t not in self.facts:
                self.facts.append(t)
                if len(self.facts) > config.LONG_TERM_LIMIT:
                    self.facts.pop(0)
                self._dirty = True

    def has_longterm(self) -> bool:
        return bool(self.facts or self.preferences or self.questions)

    def build_context(self) -> str:
        parts = []
        if self.facts:       parts.append("Facts: "         + "; ".join(self.facts[-6:]))
        if self.preferences: parts.append("Likes/dislikes: "+ "; ".join(self.preferences[-5:]))
        if self.questions:   parts.append("Cares about: "   + "; ".join(self.questions[-4:]))
        return "\n".join(parts)

    def forget(self, kw: str) -> bool:
        kw = kw.lower()
        removed = False
        for lst in (self.facts, self.preferences, self.questions):
            before = len(lst)
            lst[:] = [x for x in lst if kw not in x.lower()]
            if len(lst) < before:
                removed = True
        if removed:
            self._dirty = True
        return removed

    def clear_all(self):
        self.short_term.clear()
        self.facts.clear()
        self.preferences.clear()
        self.questions.clear()
        self._dirty = True


class MemoryManager:
    """
    Loads and caches UserMemory objects keyed by Discord user_id (int).
    Files are at data/users/<user_id>.json — paths unchanged.
    """
    def __init__(self):
        os.makedirs(config.USERS_DIR, exist_ok=True)
        self._cache: dict[int, UserMemory] = {}

    def _path(self, uid: int) -> str:
        return os.path.join(config.USERS_DIR, f"{uid}.json")

    def load(self, uid: int, username: str = "", display_name: str = "") -> UserMemory:
        """
        Load by user_id. If already cached, just refresh the display labels.
        Username/display_name changes never create a new file.
        """
        if uid in self._cache:
            um = self._cache[uid]
            if username:
                um.update_identity(username, display_name)
            return um

        path = self._path(uid)
        data = {}
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                # Ensure user_id field matches filename (handles legacy files)
                data["user_id"] = uid
            except Exception as e:
                log.error(f"Load {uid}: {e}")

        if not data:
            data = {
                "user_id":      uid,
                "username":     username     or str(uid),
                "display_name": display_name or str(uid),
            }

        um = UserMemory(uid, data, path)
        if username:
            um.update_identity(username, display_name)
        self._cache[uid] = um
        return um

    def get(self, uid: int) -> Optional[UserMemory]:
        """Return cached UserMemory or None (no disk read)."""
        return self._cache.get(uid)

    def record(self, uid: int, username: str, display_name: str,
               user_text: str, ai_reply: str):
        """
        Called after every AI reply.
        Keyed by uid — name changes are cosmetic only.
        """
        um = self.load(uid, username, display_name)
        um.message_count += 1
        um.push("user",      user_text)
        um.push("assistant", ai_reply)
        um.extract(user_text)
        um.save()   # lazy — only writes if >=25s since last save

    def flush_all(self):
        for um in self._cache.values():
            um.flush()

    def user_count(self) -> int:
        try:
            return len([f for f in os.listdir(config.USERS_DIR) if f.endswith(".json")])
        except Exception:
            return len(self._cache)


mem = MemoryManager()