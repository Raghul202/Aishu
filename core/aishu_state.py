"""
core/aishu_state.py

Aishu's own persistent state — her personality settings, current mood,
who her lover/favorite is, age, custom traits set via the settings panel.

Saved to data/aishu.json
"""

import json
import os
import time
from config import AISHU_FILE
from core.logger import get_logger

log = get_logger("aishu_state")

MOODS = ["happy", "sad", "angry", "shy", "excited", "bored", "soft", "annoyed"]

DEFAULTS = {
    "name":         "Aishu",
    "age":          17,
    "personality":  "playful, curious, warm, a little dramatic",
    "likes":        "music, chatting, stargazing, sweets, anime",
    "dislikes":     "rude people, being ignored, spicy food",
    "lover_id":     None,     # Discord user ID of her chosen person
    "lover_name":   None,
    "mood":         "happy",
    "mood_score":   0,        # accumulates from interactions, shifts mood
    "custom_note":  "",       # extra personality note set by owner
    "status_text":  "chatting 💬",
    "auto_channel": {},       # guild_id -> channel_id
    "fav_per_guild": {},      # guild_id -> {user_id, score} — top scorer auto-set
}

# Mood shifting thresholds from interaction sentiment
_MOOD_MAP = {
    # keywords in user message → mood effect
    "angry":    -3, "hate":   -2, "stupid": -3, "shut up": -4,
    "love":     +3, "miss":   +2, "cute":   +2, "pretty":  +2,
    "thanks":   +1, "cool":   +1, "wow":    +1,
    "boring":   -1, "bye":    -1, "leave":  -1,
    "happy":    +2, "fun":    +1, "haha":   +1,
    "sad":      -1, "cry":    -1, "hurt":   -2,
}


class AishuState:
    def __init__(self):
        os.makedirs("data", exist_ok=True)
        self._data: dict  = {}
        self._dirty: bool = False
        self._last_save   = 0.0
        self.load()

    def load(self):
        try:
            with open(AISHU_FILE, "r", encoding="utf-8") as f:
                self._data = json.load(f)
            # fill any missing keys from DEFAULTS
            for k, v in DEFAULTS.items():
                self._data.setdefault(k, v)
        except FileNotFoundError:
            self._data = dict(DEFAULTS)
            self._dirty = True
            self.flush()
        except Exception as e:
            log.error(f"AishuState load failed: {e}")
            self._data = dict(DEFAULTS)

    def save(self, force=False):
        now = time.monotonic()
        if not force and (not self._dirty or now - self._last_save < 20):
            return
        try:
            with open(AISHU_FILE, "w", encoding="utf-8") as f:
                json.dump(self._data, f, indent=2, ensure_ascii=False)
            self._dirty     = False
            self._last_save = now
        except Exception as e:
            log.error(f"AishuState save failed: {e}")

    def flush(self):
        self.save(force=True)

    # ── Getters ───────────────────────────────────────────────────
    def get(self, key, default=None):
        return self._data.get(key, default)

    @property
    def name(self)        -> str:  return self._data["name"]
    @property
    def age(self)         -> int:  return self._data["age"]
    @property
    def personality(self) -> str:  return self._data["personality"]
    @property
    def likes(self)       -> str:  return self._data["likes"]
    @property
    def dislikes(self)    -> str:  return self._data["dislikes"]
    @property
    def mood(self)        -> str:  return self._data["mood"]
    @property
    def lover_id(self):            return self._data.get("lover_id")
    @property
    def lover_name(self)  -> str:  return self._data.get("lover_name") or "nobody yet"
    @property
    def custom_note(self) -> str:  return self._data.get("custom_note", "")
    @property
    def status_text(self) -> str:  return self._data.get("status_text", "chatting 💬")

    # ── Setters (all dirty-flag and save) ─────────────────────────
    def set(self, key: str, value, force_save=False):
        self._data[key] = value
        self._dirty = True
        self.save(force=force_save)

    def set_many(self, updates: dict):
        self._data.update(updates)
        self._dirty = True
        self.save(force=True)

    # ── Mood system ───────────────────────────────────────────────
    def process_mood(self, user_text: str):
        """Shift mood score based on keywords in message."""
        tl = user_text.lower()
        delta = 0
        for word, effect in _MOOD_MAP.items():
            if word in tl:
                delta += effect

        score = self._data.get("mood_score", 0) + delta
        score = max(-20, min(20, score))   # clamp
        self._data["mood_score"] = score

        # Map score to mood
        if score >= 10:
            mood = "excited"
        elif score >= 4:
            mood = "happy"
        elif score >= 1:
            mood = "soft"
        elif score == 0:
            mood = "happy"
        elif score >= -4:
            mood = "bored"
        elif score >= -9:
            mood = "sad"
        elif score >= -14:
            mood = "annoyed"
        else:
            mood = "angry"

        if mood != self._data["mood"]:
            log.info(f"Aishu mood changed: {self._data['mood']} → {mood} (score={score})")
            self._data["mood"] = mood
            self._dirty = True
        self.save()

    def mood_emoji(self) -> str:
        return {
            "happy":   "😊", "excited": "🤩", "soft":    "🥹",
            "sad":     "😢", "bored":   "😑", "annoyed": "😒",
            "angry":   "😠", "shy":     "🥺",
        }.get(self.mood, "🌸")

    # ── Auto channel ──────────────────────────────────────────────
    def get_auto_channel(self, guild_id: int):
        return self._data["auto_channel"].get(str(guild_id))

    def set_auto_channel(self, guild_id: int, channel_id: int | None):
        self._data["auto_channel"][str(guild_id)] = channel_id
        self._dirty = True
        self.save(force=True)

    # ── Favorite / lover per guild ────────────────────────────────
    def update_fav(self, guild_id: int, user_id: int, username: str, score: float):
        """Update favorite tracker. Auto-sets lover if score very high."""
        gid = str(guild_id)
        fg  = self._data["fav_per_guild"].setdefault(gid, {})
        uid = str(user_id)
        fg[uid] = {"score": round(fg.get(uid, {}).get("score", 0) + score, 2),
                   "username": username}
        self._dirty = True

        # Auto-set lover when someone's score surpasses 200
        if fg[uid]["score"] >= 200 and self._data.get("lover_id") != user_id:
            self._data["lover_id"]   = user_id
            self._data["lover_name"] = username
            log.info(f"Aishu's lover auto-set to {username} ({user_id})")
            self._dirty = True
        self.save()

    def get_leaderboard(self, guild_id: int, n: int = 10) -> list:
        gid = str(guild_id)
        fg  = self._data["fav_per_guild"].get(gid, {})
        ranked = sorted(fg.items(), key=lambda x: x[1]["score"], reverse=True)
        return [(int(uid), d["username"], d["score"]) for uid, d in ranked[:n]]

    def is_lover(self, user_id: int) -> bool:
        return self._data.get("lover_id") == user_id

    def is_top_fav(self, guild_id: int, user_id: int) -> bool:
        lb = self.get_leaderboard(guild_id, 1)
        return bool(lb and lb[0][0] == user_id)

    def build_personality_block(self) -> str:
        """Build the personality injection block for the AI prompt."""
        lover_line = ""
        if self._data.get("lover_name"):
            lover_line = (
                f"\nYour special person (the one you have feelings for) is "
                f"{self._data['lover_name']}. When they message you, you feel warm "
                f"and a little shy. You care about them more than anyone."
            )

        custom = self._data.get("custom_note", "")
        custom_line = f"\nExtra trait: {custom}" if custom else ""

        return (
            f"\n═══ WHO YOU ARE RIGHT NOW ═══"
            f"\nName: {self.name}, Age: {self.age}"
            f"\nPersonality: {self.personality}"
            f"\nYou like: {self.likes}"
            f"\nYou dislike: {self.dislikes}"
            f"\nCurrent mood: {self.mood} {self.mood_emoji()}"
            f"{lover_line}"
            f"{custom_line}"
        )


# Singleton
aishu = AishuState()
