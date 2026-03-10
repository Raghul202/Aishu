# 🌸 Aishu Bot v3

## Step 1 — Edit config.py (the ONLY file you need to touch)

```python
DISCORD_TOKEN      = "your_token_here"
OPENROUTER_API_KEY = "your_openrouter_key_here"
BOT_OWNER_ID       = 123456789   # your Discord user ID
```

## Step 2 — bot-hosting.net

1. Upload all files keeping folder structure
2. Startup Variables:
   - `Bot py file` → `main.py`
   - `Additional Python packages` → `discord.py requests`
   - `User Uploaded Files` → `1`
3. Start!

## Discord Developer Portal

Enable these (Bot → Privileged Gateway Intents):
- ✅ Server Members Intent
- ✅ Message Content Intent

---

## All Commands

### Chat
| | |
|---|---|
| `!aishu <msg>` | Chat with Aishu |
| `!ai` `!ask` `!a` | Same thing |
| @mention | Works anywhere in the set channel |
| DM Aishu | Chat privately anytime |

### Memory
| | |
|---|---|
| `!memories` | See what Aishu remembers about you |
| `!forget <topic>` | Remove a topic from memory |
| `!reset` | Wipe all your memory |

### Social
| | |
|---|---|
| `!leaderboard` | Aishu's top 10 favorite people + scores |
| `!fav` `!lb` `!top` | Same thing |
| `!profile [@user]` | View someone's profile & rank |
| `!mood` | See Aishu's current mood |

### Utility
| | |
|---|---|
| `!purge <n>` | Delete n messages (needs Manage Messages) |
| `!ping` | Latency |
| `!help` | Full help |

---

## Slash Commands

| | |
|---|---|
| `/aishu_panel` | 🌸 Settings panel — interactive UI (owner only) |
| `/chat` | Chat with Aishu |
| `/memories` | Your stored memories (private) |
| `/forget <kw>` | Forget a topic |
| `/reset` | Wipe memory |
| `/leaderboard` | Favorite people |
| `/profile [@user]` | View profile |
| `/ping` | Latency |
| `/setchannel` | Set auto-reply channel (admin) |
| `/removechannel` | Remove auto-reply channel (admin) |
| `/setlover @user` | Manually set Aishu's special person (owner) |
| `/setmood` | Set Aishu's mood right now (owner) |
| `/setstatus <text>` | Change bot status text (owner) |

---

## Settings Panel (`/aishu_panel`)

Opens a live Discord UI with buttons to edit:
- **Name** — Aishu's name
- **Age** — her age
- **Personality** — trait list
- **Likes / Dislikes**
- **Lover** — who she has feelings for (auto-sets at 200 score, or set manually)
- **Custom Note** — extra personality rule
- **Status Text** — bot's Discord status
- **Mood Dropdown** — change mood instantly

---

## How Mood Works

Aishu's mood shifts based on what users say:
- Kind messages → happy/excited
- Rude messages → annoyed/angry
- Missing her → sad
- Saying "love" or "cute" → soft/shy

Mood affects her reply tone automatically.

---

## How Leaderboard / Lover Works

Every message earns points:
- Regular message: +1
- Long message (>80 chars): +2.5
- Question: +2
- Sharing personal facts: +3

Aishu automatically sets her "lover" when someone reaches **200 points**.
You can also set/change it manually with `/setlover` or in the settings panel.

---

## File Structure

```
aishu-bot/
├── main.py              ← entry point
├── config.py            ← EDIT THIS
├── requirements.txt
├── core/
│   ├── ai.py            ← AI engine (20-model fallback)
│   ├── aishu_state.py   ← Aishu's mood, personality, lover
│   ├── memory.py        ← per-user memory files
│   ├── ratelimit.py
│   └── logger.py
├── commands/
│   └── chat.py          ← all commands + settings panel
└── data/
    ├── aishu.json        ← Aishu's state (auto-created)
    ├── users/
    │   └── <user_id>.json  ← one file per user
```
