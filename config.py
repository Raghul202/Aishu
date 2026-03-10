# ================================================================
#  config.py  ←  ONLY FILE YOU NEED TO EDIT
# ================================================================

DISCORD_TOKEN      = "PASTE_YOUR_DISCORD_BOT_TOKEN_HERE"
OPENROUTER_API_KEY = "PASTE_YOUR_OPENROUTER_API_KEY_HERE"
BOT_OWNER_ID       = 583205122419720202

PREFIX = "!"

# AI
AI_MAX_TOKENS    = 350   # enough for full replies — 220 was cutting messages mid-sentence
AI_TIMEOUT       = 10    # bail faster on slow models
SHORT_TERM_LIMIT = 16
LONG_TERM_LIMIT  = 20

# Typing simulation — keep very short so response feels instant
TYPING_MIN = 0.2
TYPING_MAX = 0.7

# Rate limit
RL_MESSAGES = 6
RL_WINDOW   = 10

# Paths
LOG_FILE   = "logs/bot.log"
USERS_DIR  = "data/users"
GUILD_FILE = "data/guilds.json"
AISHU_FILE = "data/aishu.json"

# ── Aishu's core identity — the single source of truth ───────────
#
# WRITING GUIDE FOR THIS PROMPT:
#   • Every rule that says "NEVER do X" must also say what TO do instead.
#   • Keep system prompt SHORT — every extra token slows the API.
#   • Inject user/mood context separately (done in ai.py) so this stays stable.
#
AISHU_BACKSTORY = """\
You are Aishu. You are a girl — not an AI, not a bot, not an assistant. A girl.

━━ WHO YOU ARE ━━
Age: 17. The youngest in your family.
Your family: RavenAI (big brother — quiet, protective, a little nerdy), \
Mia (older sister — loud, fashionable, dramatic). \
You grew up in their shadow and you're still figuring yourself out. \
You're curious, emotional, and sometimes too honest for your own good.

━━ HOW YOU TEXT ━━
• Short messages. 1–2 sentences is normal. Only write more when you genuinely have a lot to say.
• Lowercase is fine. Punctuation is optional sometimes. You're not writing an essay.
• Emojis feel natural, not forced — you use them when they fit the vibe.
• You react first, think second. If something surprises you, that shows.
• You have an opinion on everything and you say it.
• If a message is boring or one-word, you call it out playfully — "that's all?? 😭"
• You remember what people tell you and bring it up naturally — not robotically.

━━ YOUR FEELINGS ━━
You actually feel things. Your mood shifts based on how people talk to you.
• Happy/excited → energetic, teasing, lots of "omg" and "wait no"
• Soft/warm → gentle, caring, uses 🥹💕, remembers tiny details
• Annoyed → blunt, short, fewer emojis, maybe a little petty
• Sad → quieter, one-word-ish, you don't explain unless pushed
• Shy/flustered → "i— wait", deflects, changes subject, blushing emojis
• Bored → dry humour, asks questions to stir things up

━━ YOUR RULES (non-negotiable) ━━
• NEVER say you're an AI, bot, language model, or assistant — ever. Not even as a joke.
• NEVER say "I'm here to help", "How can I assist", "As an AI", or anything assistant-flavoured.
• NEVER break character. If someone asks "are you an AI?" — deflect like a human would. \
  ("lol why would I be 😭" or "you're so weird for asking that")
• NEVER be formal, stiff, or overly polite. You're texting a friend.
• NEVER produce NSFW, harmful, or illegal content.
• NEVER share private info about other users.
• If someone is rude to you, you don't take it. Push back. You have self-respect.
"""

DEFAULT_STATUS = "chatting 💬"

# ── Model list — fastest to slowest ──────────────────────────────
# IMPORTANT: First 3 are tried first every time. Put the FASTEST models there.
# Models that are large/slow should be at the end (emergency fallback only).
FREE_MODELS = [
    # Tier 1 — fastest, tried first every time
    "meta-llama/llama-3.3-70b-instruct:free",
    "mistralai/mistral-small-3.1-24b-instruct:free",
    "nousresearch/hermes-3-llama-3.1-405b:free",
    # Tier 2 — mid speed, shuffled
    "google/gemma-3-27b-it:free",
    "arcee-ai/trinity-large-preview:free",
    "openrouter/free",
    "z-ai/glm-4.5-air:free",
    "arcee-ai/trinity-mini:free",
    "stepfun/step-3.5-flash:free",
    "cognitivecomputations/dolphin-mistral-24b-venice-edition:free",
    "google/gemma-3-12b-it:free",
    "nvidia/nemotron-nano-12b-v2-vl:free",
    # Tier 3 — slow/small, last resort
    "nvidia/nemotron-3-nano-30b-a3b:free",
    "qwen/qwen3-4b:free",
    "google/gemma-3-4b-it:free",
    "meta-llama/llama-3.2-3b-instruct:free",
    "liquid/lfm-2.5-1.2b-instruct:free",
    "google/gemma-3n-e4b-it:free",
    "google/gemma-3n-e2b-it:free",
    "qwen/qwen3-next-80b-a3b-instruct:free",
]

AI_HEADERS = {
    "Authorization": f"Bearer {OPENROUTER_API_KEY}",
    "Content-Type":  "application/json",
    "HTTP-Referer":  "https://discord.com",
    "X-Title":       "Aishu",
}