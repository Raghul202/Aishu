"""
commands/chat.py — All Aishu commands + interactive settings panel.
Full rewrite with:
  - Beautiful multi-page paginated help embed
  - Redesigned settings panel (all 5 rows fully used)
  - Richer embeds with banners, dividers, thumbnails, colours
                  /announce, /clearshared, /stats, /say
  - All existing commands kept and polished
"""

import asyncio, random, re, time
import discord
from discord import app_commands
from discord.ext import commands

import config
from core.ai import get_reply, FAMILY
from core.memory import mem
from core.aishu_state import aishu, MOODS
from core.ratelimit import limiter
from core.shared_memory import shared_mem
from core.logger import get_logger

log = get_logger("commands")

# ── Constants ─────────────────────────────────────────────────────
MEDALS      = ["🥇", "🥈", "🥉"]
FAMILY_IDS  = set(FAMILY.keys())
SW_MSG, SW_LONG, SW_Q = 1.0, 1.5, 1.0

# Colour palette
C_PINK   = 0xFF69B4
C_ROSE   = 0xE91E8C
C_PURPLE = 0x9B59B6
C_BLUE   = 0x5865F2
C_GREEN  = 0x57F287
C_YELLOW = 0xFEE75C
C_RED    = 0xED4245
C_DARK   = 0x2B2D31

MOOD_EMOJIS = {
    "happy":   "😊", "excited": "🤩", "soft":    "🥹",
    "sad":     "😢", "bored":   "😑", "annoyed": "😒",
    "angry":   "😠", "shy":     "🥺",
}



# ── Base embed builder ─────────────────────────────────────────────
def _e(title: str = "", desc: str = "", color: int = C_PINK,
       footer: str = "") -> discord.Embed:
    embed = discord.Embed(
        title=title or None,
        description=desc or None,
        color=color,
    )
    ft = footer or f"{aishu.name} {aishu.mood_emoji()} • {aishu.mood}"
    embed.set_footer(text=ft)
    return embed


def _ts(embed: discord.Embed) -> discord.Embed:
    embed.timestamp = discord.utils.utcnow()
    return embed


# ── Message split — guaranteed ≤ 1900 chars ───────────────────────
def _split_safely(text: str) -> list[str]:
    LIMIT = 1900
    if len(text) <= LIMIT:
        return [text]
    raw = re.split(r'(?<=[.!?…])\s+', text.strip())
    sentences: list[str] = []
    for s in raw:
        if len(s) <= LIMIT:
            sentences.append(s)
        else:
            words, cur = s.split(), ""
            for word in words:
                if len(word) > LIMIT:
                    if cur: sentences.append(cur.strip()); cur = ""
                    for i in range(0, len(word), LIMIT):
                        sentences.append(word[i:i+LIMIT])
                    continue
                if len(cur) + 1 + len(word) > LIMIT:
                    if cur: sentences.append(cur.strip())
                    cur = word
                else:
                    cur = (cur + " " + word).strip() if cur else word
            if cur: sentences.append(cur.strip())
    chunks, buf = [], ""
    for s in sentences:
        if len(buf) + 1 + len(s) > LIMIT:
            if buf: chunks.append(buf.strip())
            buf = s
        else:
            buf = (buf + " " + s).strip() if buf else s
    if buf: chunks.append(buf.strip())
    final = []
    for chunk in chunks:
        if len(chunk) <= LIMIT: final.append(chunk)
        else:
            for i in range(0, len(chunk), LIMIT):
                final.append(chunk[i:i+LIMIT])
    return final if final else [text[:LIMIT]]


# ── Core reply dispatcher ─────────────────────────────────────────
async def _do_reply(message: discord.Message, uid: int, guild_id: int,
                    username: str, display_name: str, text: str):
    if guild_id != 0 and uid not in FAMILY_IDS:
        shared_mem.record(guild_id, uid, username, display_name, text)

    loop  = asyncio.get_running_loop()
    reply = await loop.run_in_executor(
        None, get_reply, uid, text, guild_id, username, display_name)

    aishu.process_mood(text)

    if uid not in FAMILY_IDS:
        score = SW_MSG
        if len(text) > 80:   score += SW_LONG
        tl = text.strip().lower()
        if tl.endswith("?") or tl.startswith(
                ("what ","how ","why ","when ","where ","who ")):
            score += SW_Q
        aishu.update_fav(guild_id, uid, username, score)

    async with message.channel.typing():
        delay = random.uniform(config.TYPING_MIN, config.TYPING_MAX)
        delay += min(len(reply) / 700, 0.5)
        await asyncio.sleep(delay)

    chunks = _split_safely(reply)
    for i, chunk in enumerate(chunks):
        if i == 0: await message.reply(chunk, mention_author=False)
        else:
            await asyncio.sleep(random.uniform(0.4, 0.9))
            await message.channel.send(chunk)

    mem.record(uid, username, display_name, text, reply)


# ══════════════════════════════════════════════════════════════════
#  SETTINGS PANEL  (full 5-row layout)
# ══════════════════════════════════════════════════════════════════

class _Modal(discord.ui.Modal):
    def __init__(self, field: str, label: str, current: str,
                 placeholder: str = "", max_len: int = 200):
        super().__init__(title=f"✏️  {label}")
        self.field = field
        self.inp = discord.ui.TextInput(
            label=label, default=str(current), placeholder=placeholder,
            max_length=max_len,
            style=discord.TextStyle.paragraph if max_len > 80
                  else discord.TextStyle.short,
        )
        self.add_item(self.inp)

    async def on_submit(self, i: discord.Interaction):
        val = self.inp.value.strip()
        if self.field == "age":
            try:    val = int(val)
            except: val = aishu.age
        aishu.set(self.field, val, force_save=True)
        if self.field == "status_text":
            await i.client.change_presence(activity=discord.Game(name=val))
        await i.response.send_message(
            f"✅  **{self.field}** updated → `{val}`", ephemeral=True)


class _LoverModal(discord.ui.Modal, title="💕  Set Aishu's Special Person"):
    uid_inp = discord.ui.TextInput(
        label="Discord User ID",
        placeholder="Right-click user → Copy ID  (Developer Mode required)",
        max_length=25)
    name_inp = discord.ui.TextInput(
        label="Their nickname", placeholder="e.g.  Alex", max_length=50)

    async def on_submit(self, i: discord.Interaction):
        try:    uid = int(self.uid_inp.value.strip())
        except: await i.response.send_message("❌ Invalid ID.", ephemeral=True); return
        name = self.name_inp.value.strip()
        aishu.set_many({"lover_id": uid, "lover_name": name})
        await i.response.send_message(
            f"💕  Lover set to **{name}** (`{uid}`)", ephemeral=True)


class _AnnouncementModal(discord.ui.Modal, title="📢  Send Announcement"):
    title_inp = discord.ui.TextInput(
        label="Title", placeholder="e.g. Server Update 🌸", max_length=100)
    body_inp = discord.ui.TextInput(
        label="Message", style=discord.TextStyle.paragraph,
        placeholder="Write the announcement here...", max_length=1500)
    color_inp = discord.ui.TextInput(
        label="Color (pink / blue / green / red / purple)",
        placeholder="pink", max_length=10, required=False)

    async def on_submit(self, i: discord.Interaction):
        cmap = {"pink": C_PINK, "blue": C_BLUE, "green": C_GREEN,
                "red": C_RED, "purple": C_PURPLE}
        col = cmap.get(self.color_inp.value.strip().lower(), C_PINK)
        embed = discord.Embed(
            title=self.title_inp.value.strip(),
            description=self.body_inp.value.strip(),
            color=col,
        )
        embed.set_author(name=aishu.name,
                         icon_url=i.client.user.display_avatar.url)
        embed.set_footer(text=f"Announcement by {i.user.display_name}")
        embed.timestamp = discord.utils.utcnow()
        await i.response.send_message("✅ Sent!", ephemeral=True)
        await i.channel.send(embed=embed)


class _MoodSelect(discord.ui.Select):
    def __init__(self):
        options = [
            discord.SelectOption(label=m.capitalize(), value=m,
                emoji=MOOD_EMOJIS.get(m, "🌸"),
                default=(m == aishu.mood))
            for m in MOODS
        ]
        super().__init__(placeholder="🎭  Set mood...",
                         options=options, row=0)

    async def callback(self, i: discord.Interaction):
        aishu.set("mood", self.values[0], force_save=True)
        aishu.set("mood_score", 0, force_save=True)
        await i.response.send_message(
            f"Mood → **{self.values[0]}** {MOOD_EMOJIS.get(self.values[0],'🌸')}",
            ephemeral=True)


class _StyleSelect(discord.ui.Select):
    _STYLES = {
        "casual":   ("💬", "Short, lowercase, emojis, texting feel"),
        "poetic":   ("🌙", "Flowery, emotional, metaphors, soft"),
        "short":    ("⚡", "Ultra-short 1-2 sentence snappy replies"),
        "detailed": ("📖", "Longer, explains feelings and thoughts"),
        "playful":  ("🎉", "Teasing, jokey, lots of 😂 energy"),
    }
    def __init__(self):
        cur = aishu.get("reply_style", "casual")
        options = [
            discord.SelectOption(label=s.capitalize(), value=s,
                emoji=e, description=d[:50], default=(s == cur))
            for s, (e, d) in self._STYLES.items()
        ]
        super().__init__(placeholder="💬  Reply style...",
                         options=options, row=1)

    async def callback(self, i: discord.Interaction):
        aishu.set("reply_style", self.values[0], force_save=True)
        await i.response.send_message(
            f"Reply style → **{self.values[0]}**", ephemeral=True)


def _panel_embed(guild: discord.Guild | None, bot_user=None) -> discord.Embed:
    embed = discord.Embed(
        title=f"🌸  {aishu.name}  —  Settings Panel",
        description=(
            "Use the dropdowns and buttons below to customise Aishu.\n"
            "All changes apply to the **next message** she sends."
        ),
        color=C_ROSE,
    )
    if bot_user:
        embed.set_thumbnail(url=bot_user.display_avatar.url)

    # ── Identity ────
    embed.add_field(
        name="👤  Identity",
        value=(
            f"```\n"
            f"Name  : {aishu.name}\n"
            f"Age   : {aishu.age}\n"
            f"Mood  : {aishu.mood} {aishu.mood_emoji()}  (score {aishu.get('mood_score',0):+d})\n"
            f"```"
        ), inline=True)

    # ── Style ────
    style = aishu.get("reply_style", "casual")
    embed.add_field(
        name="💬  Style",
        value=(
            f"```\n"
            f"Reply : {style}\n"
            f"Status: {aishu.status_text[:30]}\n"
            f"```"
        ), inline=True)

    # ── Spacer ────
    embed.add_field(name="\u200b", value="\u200b", inline=True)

    # ── Personality ────
    embed.add_field(
        name="✨  Personality",
        value=(
            f"**Traits:** {aishu.personality}\n"
            f"**Likes:** {aishu.likes}\n"
            f"**Dislikes:** {aishu.dislikes}"
        ), inline=False)

    # ── Relationships ────
    lover_val = (
        f"💕 **{aishu.lover_name}** (`{aishu.lover_id}`)"
        if aishu.lover_id else "not set"
    )
    embed.add_field(name="💕  Special Person", value=lover_val, inline=True)

    # ── Server ────
    if guild:
        auto_ch = aishu.get_auto_channel(guild.id)
        embed.add_field(
            name="🔧  Auto-reply Channel",
            value=f"<#{auto_ch}>" if auto_ch else "not set",
            inline=True)

    # ── Custom note ────
    if aishu.custom_note:
        embed.add_field(
            name="📝  Custom Note",
            value=aishu.custom_note[:200],
            inline=False)

    embed.set_footer(text="🌸  Settings Panel  •  Timeout: 5 min")
    embed.timestamp = discord.utils.utcnow()
    return embed


class SettingsPanelView(discord.ui.View):
    def __init__(self, guild, bot_user=None):
        super().__init__(timeout=300)
        self.guild    = guild
        self.bot_user = bot_user
        self.add_item(_MoodSelect())
        self.add_item(_StyleSelect())

    # Row 2 — Identity basics
    @discord.ui.button(label="✏️ Name", style=discord.ButtonStyle.secondary, row=2)
    async def btn_name(self, i: discord.Interaction, _):
        await i.response.send_modal(
            _Modal("name", "Aishu's Name", aishu.name, "e.g. Aishu", 30))

    @discord.ui.button(label="🎂 Age", style=discord.ButtonStyle.secondary, row=2)
    async def btn_age(self, i: discord.Interaction, _):
        await i.response.send_modal(
            _Modal("age", "Age (number)", str(aishu.age), "e.g. 17", 3))

    @discord.ui.button(label="📢 Status", style=discord.ButtonStyle.secondary, row=2)
    async def btn_status(self, i: discord.Interaction, _):
        await i.response.send_modal(
            _Modal("status_text", "Bot Status Text",
                   aishu.status_text, "e.g. chatting 💬", 60))

    @discord.ui.button(label="📝 Custom Note", style=discord.ButtonStyle.secondary, row=2)
    async def btn_note(self, i: discord.Interaction, _):
        await i.response.send_modal(
            _Modal("custom_note", "Extra Rule / Trait",
                   aishu.custom_note, "Any extra personality rule", 300))

    # Row 3 — Personality
    @discord.ui.button(label="✨ Personality", style=discord.ButtonStyle.secondary, row=3)
    async def btn_personality(self, i: discord.Interaction, _):
        await i.response.send_modal(
            _Modal("personality", "Personality Traits",
                   aishu.personality, "e.g. playful, warm, curious", 200))

    @discord.ui.button(label="❤️ Likes", style=discord.ButtonStyle.secondary, row=3)
    async def btn_likes(self, i: discord.Interaction, _):
        await i.response.send_modal(
            _Modal("likes", "Things She Likes",
                   aishu.likes, "e.g. music, anime, sweets", 200))

    @discord.ui.button(label="💔 Dislikes", style=discord.ButtonStyle.secondary, row=3)
    async def btn_dislikes(self, i: discord.Interaction, _):
        await i.response.send_modal(
            _Modal("dislikes", "Things She Dislikes",
                   aishu.dislikes, "e.g. rude people, spicy food", 200))

    # Row 4 — Relationships
    @discord.ui.button(label="💌 Set Lover", style=discord.ButtonStyle.danger, row=4)
    async def btn_lover(self, i: discord.Interaction, _):
        await i.response.send_modal(_LoverModal())

    @discord.ui.button(label="💔 Clear Lover", style=discord.ButtonStyle.danger, row=4)
    async def btn_clear_lover(self, i: discord.Interaction, _):
        aishu.set_many({"lover_id": None, "lover_name": None})
        await i.response.send_message("Lover cleared 💔", ephemeral=True)

    @discord.ui.button(label="😶 Reset Mood", style=discord.ButtonStyle.secondary, row=4)
    async def btn_resetmood(self, i: discord.Interaction, _):
        aishu.set_many({"mood": "happy", "mood_score": 0})
        await i.response.send_message("Mood reset → happy 😊", ephemeral=True)

    @discord.ui.button(label="🔄 Refresh", style=discord.ButtonStyle.primary, row=4)
    async def btn_refresh(self, i: discord.Interaction, _):
        await i.response.edit_message(
            embed=_panel_embed(self.guild, self.bot_user), view=self)


# ══════════════════════════════════════════════════════════════════
#  HELP PAGES
# ══════════════════════════════════════════════════════════════════

def _help_pages(bot_user, prefix: str) -> list[discord.Embed]:
    """Returns list of embed pages for the paginated help menu."""
    p = prefix

    # Page 1 — Overview
    p1 = discord.Embed(
        title=f"🌸  {aishu.name}  —  Help  (1/5)",
        description=(
            f"Hey! I'm **{aishu.name}** — a girl who lives in your Discord server 💕\n"
            f"I remember things, have feelings, and actually like (some of) you.\n\n"
            f"**How to talk to me:**\n"
            f"› Type `{p}aishu your message` or `{p}ai your message`\n"
            f"› @mention me anywhere\n"
            f"› Slide into my DMs 📩\n"
            f"› Use `/chat` slash command\n\n"
            f"**Quick tip:** The more you chat, the higher your fav score 📈\n"
            f"Hit **→** to see all commands!"
        ),
        color=C_PINK,
    )
    p1.set_thumbnail(url=bot_user.display_avatar.url)
    p1.add_field(name="⚡ Prefix", value=f"`{p}`", inline=True)
    p1.add_field(name="🎭 Mood", value=f"{aishu.mood} {aishu.mood_emoji()}", inline=True)
    p1.add_field(name="💬 Style", value=aishu.get("reply_style","casual"), inline=True)
    p1.set_footer(text="Page 1/5  •  Use buttons to navigate")

    # Page 2 — Chat & Memory
    p2 = discord.Embed(
        title=f"💬  Chat & Memory  (2/5)",
        color=C_PURPLE,
    )
    p2.add_field(name="💬  Chat Commands", value=(
        f"`{p}aishu <msg>` · `{p}ai` · `{p}a` · `{p}ask`\n"
        f"**Aliases:** all do the same thing\n"
        f"`/chat <message>` — slash version\n\n"
        f"You can also just **@mention** me or **DM** me!"
    ), inline=False)
    p2.add_field(name="🧠  Memory Commands", value=(
        f"`{p}memories` · `/memories`\n"
        f"  → See everything I remember about you\n\n"
        f"`{p}forget <topic>` · `/forget <keyword>`\n"
        f"  → Delete memories about a specific topic\n\n"
        f"`{p}reset` · `/reset`\n"
        f"  → Wipe **all** your memory with me (fresh start)\n\n"
        f"💡 Memory is saved by your **Discord ID** — renaming\n"
        f"   yourself won't lose anything!"
    ), inline=False)
    p2.set_footer(text="Page 2/5  •  Memory stores facts, preferences & questions")

    # Page 3 — Social & Profile
    p3 = discord.Embed(
        title=f"💕  Social & Profile  (3/5)",
        color=C_ROSE,
    )
    p3.add_field(name="💕  Leaderboard", value=(
        f"`{p}leaderboard` · `{p}lb` · `{p}fav` · `{p}top`\n"
        f"`/leaderboard`\n"
        f"  → My favorite people in this server + scores\n"
        f"  → Score high enough (200pts) and become my special person 💕"
    ), inline=False)
    p3.add_field(name="👤  Profile", value=(
        f"`{p}profile [@user]` · `{p}p [@user]`\n"
        f"`/profile [@member]`\n"
        f"  → View your (or someone else's) profile\n"
        f"  → Shows rank, score, messages, and what I remember"
    ), inline=False)
    p3.add_field(name="😊  Mood", value=(
        f"`{p}mood` · `/mood`\n"
        f"  → See my current mood + score bar\n\n"
        f"`{p}family` · `/family`\n"
        f"  → Learn about RavenAI and Mia (my siblings)"
    ), inline=False)
    p3.set_footer(text="Page 3/5  •  Fav score increases with every message")

    # Page 4 — Utility & Admin
    p4 = discord.Embed(
        title=f"🛠️  Utility & Admin  (4/5)",
        color=C_BLUE,
    )
    p4.add_field(name="🛠️  Utility", value=(
        f"`{p}ping` · `/ping`\n"
        f"  → WebSocket + API latency\n\n"
        f"`{p}purge <1-100>` — Delete messages *(Manage Messages)*\n\n"
        f"`{p}serverinfo` · `/serverinfo`\n"
        f"  → This server's info + stats\n\n"
        f"`{p}botinfo` · `/botinfo`\n"
        f"  → My stats (uptime, memory, users)\n\n"
        f"`{p}whois [@user]` · `/whois`\n"
        f"  → Detailed Discord user info"
    ), inline=False)
    p4.add_field(name="🔧  Admin Commands", value=(
        f"`/setchannel [#channel]` — Set auto-reply channel\n"
        f"`/removechannel` — Disable auto-reply\n"
        f"`/announce` — Send a styled announcement embed\n\n"
        f"*Requires Administrator permission*"
    ), inline=False)
    p4.set_footer(text="Page 4/5  •  Admin commands require Administrator permission")

    # Page 5 — Owner Commands
    p5 = discord.Embed(
        title=f"👑  Owner Commands  (5/5)",
        description="These commands are for the bot owner only.",
        color=C_YELLOW,
    )
    p5.add_field(name="🎛️  Settings Panel", value=(
        f"`/aishu_panel` — Full interactive settings UI\n"
        f"  → Edit name, age, personality, likes, dislikes\n"
        f"  → Set reply style, status, custom notes\n"
        f"  → Set/clear lover\n"
        f"  → Mood dropdown + reset"
    ), inline=False)
    p5.add_field(name="🔧  Quick Owner Commands", value=(
        f"`/setlover @member` — Set my special person\n"
        f"`/setmood <mood>` — Force my mood\n"
        f"`/setstatus <text>` — Change bot status\n"
        f"`/resetmood` — Reset mood score to 0\n"
        f"`/say <channel> <message>` — Speak as me\n"
        f"`/clearshared` — Clear this server's shared memory\n"
        f"`/stats` — Full bot stats"
    ), inline=False)
    p5.add_field(name="🌸  About Shared Memory", value=(
        "When people talk to me, I remember what was said.\n"
        "If someone asks *'what did Alex say?'* — I can tell them.\n"
        "Shared memory auto-expires after **6 hours** per server."
    ), inline=False)
    p5.set_footer(text=f"Page 5/5  •  Owner ID: {config.BOT_OWNER_ID}")

    return [p1, p2, p3, p4, p5]


class HelpView(discord.ui.View):
    """Paginated help navigator."""
    def __init__(self, pages: list[discord.Embed]):
        super().__init__(timeout=120)
        self.pages   = pages
        self.current = 0
        self._update_buttons()

    def _update_buttons(self):
        self.btn_prev.disabled = self.current == 0
        self.btn_next.disabled = self.current == len(self.pages) - 1
        self.btn_page.label    = f"{self.current+1} / {len(self.pages)}"

    @discord.ui.button(emoji="◀️", style=discord.ButtonStyle.secondary)
    async def btn_prev(self, i: discord.Interaction, _):
        self.current -= 1
        self._update_buttons()
        await i.response.edit_message(embed=self.pages[self.current], view=self)

    @discord.ui.button(label="1 / 5", style=discord.ButtonStyle.primary, disabled=True)
    async def btn_page(self, i: discord.Interaction, _):
        pass  # display only

    @discord.ui.button(emoji="▶️", style=discord.ButtonStyle.secondary)
    async def btn_next(self, i: discord.Interaction, _):
        self.current += 1
        self._update_buttons()
        await i.response.edit_message(embed=self.pages[self.current], view=self)


# ══════════════════════════════════════════════════════════════════
#  COG
# ══════════════════════════════════════════════════════════════════

class Chat(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot      = bot
        self._start   = time.time()
        self._register_slash()

    # ── Slash command registration ────────────────────────────────
    def _register_slash(self):
        tree = self.bot.tree

        # /aishu_panel
        @tree.command(name="aishu_panel",
                      description="🌸 Open Aishu's full settings panel (Owner only)")
        async def panel(i: discord.Interaction):
            if i.user.id != config.BOT_OWNER_ID:
                await i.response.send_message("Owner only! 🚫", ephemeral=True); return
            await i.response.send_message(
                embed=_panel_embed(i.guild, i.client.user),
                view=SettingsPanelView(i.guild, i.client.user),
                ephemeral=True)

        # /chat
        @tree.command(name="chat", description="Chat with Aishu 💬")
        @app_commands.describe(message="What do you want to say?")
        async def slash_chat(i: discord.Interaction, message: str):
            uid = i.user.id
            if uid in FAMILY_IDS:
                await i.response.send_message("hi! 🌸", ephemeral=True); return
            if limiter.is_limited(uid):
                await i.response.send_message(
                    f"slow down! {limiter.cooldown(uid):.1f}s 😅", ephemeral=True); return
            await i.response.defer()
            guild_id = i.guild.id if i.guild else 0
            if guild_id != 0 and uid not in FAMILY_IDS:
                shared_mem.record(guild_id, uid, str(i.user), i.user.display_name, message)
            reply = await asyncio.get_running_loop().run_in_executor(
                None, get_reply, uid, message, guild_id,
                str(i.user), i.user.display_name)
            aishu.process_mood(message)
            aishu.update_fav(guild_id, uid, str(i.user), SW_MSG)
            mem.record(uid, str(i.user), i.user.display_name, message, reply)
            chunks = _split_safely(reply)
            await i.followup.send(chunks[0])
            for c in chunks[1:]:
                await asyncio.sleep(random.uniform(0.4, 0.9))
                await i.followup.send(c)

        # /memories
        @tree.command(name="memories", description="See what Aishu remembers about you")
        async def slash_mem(i: discord.Interaction):
            um = mem.load(i.user.id, str(i.user), i.user.display_name)
            await i.response.send_message(embed=_memories_embed(i.user, um), ephemeral=True)

        # /forget
        @tree.command(name="forget", description="Make Aishu forget a topic")
        @app_commands.describe(keyword="Topic to forget")
        async def slash_forget(i: discord.Interaction, keyword: str):
            um = mem.get(i.user.id)
            removed = um.forget(keyword.strip()) if um else False
            if um and removed: um.flush()
            await i.response.send_message(
                f"✨ Removed memories about `{keyword}`." if removed
                else f"No memories found about `{keyword}`.", ephemeral=True)

        # /reset
        @tree.command(name="reset", description="Wipe ALL your memory with Aishu")
        async def slash_reset(i: discord.Interaction):
            um = mem.get(i.user.id)
            if um: um.clear_all(); um.flush()
            await i.response.send_message("done! fresh start~ 🌸", ephemeral=True)

        # /leaderboard
        @tree.command(name="leaderboard", description="Aishu's favorite people 💕")
        async def slash_lb(i: discord.Interaction):
            if not i.guild:
                await i.response.send_message("Server only!", ephemeral=True); return
            await i.response.defer()
            await i.followup.send(embed=_lb_embed(i.guild, self.bot))

        # /profile
        @tree.command(name="profile", description="View someone's Aishu profile")
        @app_commands.describe(member="Leave blank = yourself")
        async def slash_profile(i: discord.Interaction, member: discord.Member = None):
            m   = member or i.user
            gid = i.guild.id if i.guild else 0
            await i.response.send_message(embed=_profile_embed(m, gid))

        # /mood
        @tree.command(name="mood", description="See Aishu's current mood")
        async def slash_mood(i: discord.Interaction):
            await i.response.send_message(embed=_mood_embed())

        # /family
        @tree.command(name="family", description="Learn about Aishu's family 🌸")
        async def slash_family(i: discord.Interaction):
            await i.response.send_message(embed=_family_embed(i.client.user.id))

        # /ping
        @tree.command(name="ping", description="Check latency 🏓")
        async def slash_ping(i: discord.Interaction):
            ws = round(self.bot.latency * 1000)
            embed = _e("🏓  Pong!", color=C_GREEN)
            embed.add_field(name="WebSocket", value=f"`{ws}ms`", inline=True)
            await i.response.send_message(embed=embed)

        # /whois
        @tree.command(name="whois", description="Detailed info about a Discord user")
        @app_commands.describe(member="The member to look up")
        async def slash_whois(i: discord.Interaction, member: discord.Member = None):
            m = member or i.user
            await i.response.send_message(embed=_whois_embed(m))

        # /serverinfo
        @tree.command(name="serverinfo", description="This server's information")
        async def slash_serverinfo(i: discord.Interaction):
            if not i.guild:
                await i.response.send_message("Server only!", ephemeral=True); return
            await i.response.send_message(embed=_serverinfo_embed(i.guild))

        # /botinfo
        @tree.command(name="botinfo", description="Aishu's stats and info")
        async def slash_botinfo(i: discord.Interaction):
            await i.response.send_message(embed=_botinfo_embed(self.bot, self._start))


        # /help
        @tree.command(name="help", description="Show all commands 🌸")
        async def slash_help(i: discord.Interaction):
            pages = _help_pages(self.bot.user, config.PREFIX)
            await i.response.send_message(embed=pages[0], view=HelpView(pages))

        # ── Admin slash commands ──────────────────────────────────

        # /setchannel
        @tree.command(name="setchannel",
                      description="Set Aishu's auto-reply channel (Admin)")
        @app_commands.describe(channel="Leave blank = current channel")
        @app_commands.default_permissions(administrator=True)
        async def slash_setch(i: discord.Interaction,
                               channel: discord.TextChannel = None):
            ch = channel or i.channel
            aishu.set_auto_channel(i.guild.id, ch.id)
            await i.response.send_message(
                f"✅  Auto-reply → {ch.mention}", ephemeral=True)

        # /removechannel
        @tree.command(name="removechannel",
                      description="Disable auto-reply channel (Admin)")
        @app_commands.default_permissions(administrator=True)
        async def slash_remch(i: discord.Interaction):
            aishu.set_auto_channel(i.guild.id, None)
            await i.response.send_message(
                "✅  Auto-reply disabled. Use `!aishu` or @mention.", ephemeral=True)

        # /announce
        @tree.command(name="announce",
                      description="Send a styled announcement embed (Admin)")
        @app_commands.default_permissions(administrator=True)
        async def slash_announce(i: discord.Interaction):
            await i.response.send_modal(_AnnouncementModal())

        # ── Owner slash commands ──────────────────────────────────

        # /setlover
        @tree.command(name="setlover",
                      description="Set Aishu's special person (Owner)")
        @app_commands.describe(member="The member")
        async def slash_setlover(i: discord.Interaction, member: discord.Member):
            if i.user.id != config.BOT_OWNER_ID:
                await i.response.send_message("Owner only!", ephemeral=True); return
            aishu.set_many({"lover_id": member.id, "lover_name": member.display_name})
            await i.response.send_message(
                f"💕  Lover → **{member.display_name}**", ephemeral=True)

        # /setmood
        @tree.command(name="setmood", description="Force Aishu's mood (Owner)")
        @app_commands.choices(mood=[
            app_commands.Choice(name=f"{MOOD_EMOJIS.get(m,'🌸')} {m.capitalize()}",
                                value=m) for m in MOODS])
        async def slash_setmood(i: discord.Interaction, mood: str):
            if i.user.id != config.BOT_OWNER_ID:
                await i.response.send_message("Owner only!", ephemeral=True); return
            aishu.set("mood", mood, force_save=True)
            await i.response.send_message(
                f"Mood → **{mood}** {MOOD_EMOJIS.get(mood,'🌸')}", ephemeral=True)

        # /setstatus
        @tree.command(name="setstatus", description="Change bot status text (Owner)")
        @app_commands.describe(text="Status text")
        async def slash_setstatus(i: discord.Interaction, text: str):
            if i.user.id != config.BOT_OWNER_ID:
                await i.response.send_message("Owner only!", ephemeral=True); return
            aishu.set("status_text", text, force_save=True)
            await self.bot.change_presence(activity=discord.Game(name=text))
            await i.response.send_message(f"✅  Status: `{text}`", ephemeral=True)

        # /resetmood
        @tree.command(name="resetmood",
                      description="Reset mood score to 0 (Owner)")
        async def slash_resetmood(i: discord.Interaction):
            if i.user.id != config.BOT_OWNER_ID:
                await i.response.send_message("Owner only!", ephemeral=True); return
            aishu.set_many({"mood": "happy", "mood_score": 0})
            await i.response.send_message("Mood reset → happy 😊", ephemeral=True)

        # /say
        @tree.command(name="say",
                      description="Make Aishu say something in a channel (Owner)")
        @app_commands.describe(channel="Target channel", message="What to say")
        async def slash_say(i: discord.Interaction,
                             channel: discord.TextChannel, message: str):
            if i.user.id != config.BOT_OWNER_ID:
                await i.response.send_message("Owner only!", ephemeral=True); return
            await channel.send(message)
            await i.response.send_message("✅  Sent!", ephemeral=True)

        # /clearshared
        @tree.command(name="clearshared",
                      description="Clear this server's shared memory (Owner)")
        async def slash_clearshared(i: discord.Interaction):
            if i.user.id != config.BOT_OWNER_ID:
                await i.response.send_message("Owner only!", ephemeral=True); return
            if i.guild:
                gsm = shared_mem._get(i.guild.id)
                gsm._events.clear()
                gsm.flush()
            await i.response.send_message(
                "✅  Shared memory cleared for this server.", ephemeral=True)

        # /stats
        @tree.command(name="stats", description="Full bot stats (Owner)")
        async def slash_stats(i: discord.Interaction):
            if i.user.id != config.BOT_OWNER_ID:
                await i.response.send_message("Owner only!", ephemeral=True); return
            await i.response.send_message(
                embed=_botinfo_embed(self.bot, self._start, detailed=True))

    # ── Prefix commands ───────────────────────────────────────────

    @commands.command(name="aishu", aliases=["ai","ask","chat","a"])
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def aishu_cmd(self, ctx: commands.Context, *, text: str = ""):
        if not text:
            await ctx.send(f"talk to me! 🌸  e.g. `{config.PREFIX}aishu hey!`"); return
        uid = ctx.author.id
        if uid in FAMILY_IDS: return
        if limiter.is_limited(uid):
            await ctx.send(f"slow down! {limiter.cooldown(uid):.1f}s 😅",
                           delete_after=4); return
        guild_id = ctx.guild.id if ctx.guild else 0
        await _do_reply(ctx.message, uid, guild_id,
                        str(ctx.author), ctx.author.display_name, text)

    @commands.command(name="memories",
                      aliases=["whatdoyouknow","mymemory","know","mem"])
    async def memories_cmd(self, ctx: commands.Context):
        um = mem.load(ctx.author.id, str(ctx.author), ctx.author.display_name)
        await ctx.send(embed=_memories_embed(ctx.author, um))

    @commands.command(name="forget")
    async def forget_cmd(self, ctx: commands.Context, *, keyword: str = ""):
        if not keyword:
            await ctx.send("what should i forget? e.g. `!forget gaming`"); return
        um = mem.get(ctx.author.id)
        if um and um.forget(keyword.strip()):
            um.flush()
            await ctx.send(embed=_e("Forgotten ✨",
                f"removed everything about `{keyword}`", C_GREEN))
        else:
            await ctx.send(embed=_e("Nothing found",
                f"no memories about `{keyword}`", C_YELLOW))

    @commands.command(name="reset", aliases=["clearmemory"])
    async def reset_cmd(self, ctx: commands.Context):
        um = mem.get(ctx.author.id)
        if um: um.clear_all(); um.flush()
        await ctx.send(embed=_e("Memory Wiped 🌸", "done! fresh start~ ✨"))

    @commands.command(name="leaderboard",
                      aliases=["fav","lb","top","favorite"])
    async def lb_cmd(self, ctx: commands.Context):
        if not ctx.guild:
            await ctx.send("use in a server! 🌸"); return
        async with ctx.typing():
            embed = _lb_embed(ctx.guild, self.bot)
        await ctx.send(embed=embed)

    @commands.command(name="purge", aliases=["clear","prune"])
    @commands.has_permissions(manage_messages=True)
    @commands.cooldown(1, 5, commands.BucketType.channel)
    async def purge_cmd(self, ctx: commands.Context, amount: int = 10):
        n = max(1, min(amount, 100))
        await ctx.message.delete()
        deleted = await ctx.channel.purge(limit=n)
        msg = await ctx.send(embed=_e("Purged 🗑️",
            f"deleted **{len(deleted)}** messages", C_GREEN))
        await asyncio.sleep(3); await msg.delete()

    @commands.command(name="ping")
    async def ping_cmd(self, ctx: commands.Context):
        t = time.perf_counter()
        m = await ctx.send("...")
        ms = round((time.perf_counter() - t) * 1000)
        embed = _e("🏓  Pong!", color=C_GREEN)
        embed.add_field(name="WebSocket", value=f"`{round(self.bot.latency*1000)}ms`",
                        inline=True)
        embed.add_field(name="API Round-trip", value=f"`{ms}ms`", inline=True)
        await m.edit(content=None, embed=embed)

    @commands.command(name="mood")
    async def mood_cmd(self, ctx: commands.Context):
        await ctx.send(embed=_mood_embed())

    @commands.command(name="profile", aliases=["p"])
    async def profile_cmd(self, ctx: commands.Context,
                           member: discord.Member = None):
        m   = member or ctx.author
        gid = ctx.guild.id if ctx.guild else 0
        await ctx.send(embed=_profile_embed(m, gid))

    @commands.command(name="family")
    async def family_cmd(self, ctx: commands.Context):
        await ctx.send(embed=_family_embed(self.bot.user.id))

    @commands.command(name="serverinfo", aliases=["server","si"])
    async def serverinfo_cmd(self, ctx: commands.Context):
        if not ctx.guild:
            await ctx.send("use in a server!"); return
        await ctx.send(embed=_serverinfo_embed(ctx.guild))

    @commands.command(name="botinfo", aliases=["about","bi"])
    async def botinfo_cmd(self, ctx: commands.Context):
        await ctx.send(embed=_botinfo_embed(self.bot, self._start))

    @commands.command(name="whois", aliases=["userinfo","ui"])
    async def whois_cmd(self, ctx: commands.Context,
                         member: discord.Member = None):
        m = member or ctx.author
        await ctx.send(embed=_whois_embed(m))



    @commands.command(name="help", aliases=["h","commands","cmds"])
    async def help_cmd(self, ctx: commands.Context):
        pages = _help_pages(self.bot.user, config.PREFIX)
        await ctx.send(embed=pages[0], view=HelpView(pages))


# ══════════════════════════════════════════════════════════════════
#  EMBED BUILDERS
# ══════════════════════════════════════════════════════════════════

def _mood_embed() -> discord.Embed:
    score = aishu.get("mood_score", 0)
    filled = max(0, min(10, (score + 20) // 4))
    bar    = "█" * filled + "░" * (10 - filled)
    embed  = discord.Embed(
        title=f"{aishu.mood_emoji()}  Aishu's Mood",
        color=C_PINK,
    )
    embed.add_field(name="Current Mood", value=f"**{aishu.mood}** {aishu.mood_emoji()}",
                    inline=True)
    embed.add_field(name="Score", value=f"`{score:+d}` / ±20", inline=True)
    embed.add_field(name="Meter",
                    value=f"`[{bar}]`\n`-20` {'━'*8} `0` {'━'*8} `+20`",
                    inline=False)
    embed.set_footer(text="Mood shifts based on how people talk to Aishu")
    return embed


def _family_embed(bot_uid: int) -> discord.Embed:
    embed = discord.Embed(
        title="🌸  Aishu's Family",
        description=(
            "Aishu is the youngest of three AI siblings.\n"
            "RavenAI and Mia exist in this server as **silent bot accounts** —\n"
            "they represent her story family but don't actually chat."
        ),
        color=C_PINK,
    )
    embed.add_field(
        name="🔮  RavenAI  —  Big Brother",
        value=(
            f"`ID: 1280182802599383092`\n"
            "Quiet, smart, protective. The responsible one.\n"
            "Aishu looks up to him even though she teases him constantly."
        ), inline=False)
    embed.add_field(
        name="🌺  Mia  —  Older Sister",
        value=(
            f"`ID: 1156069336184787045`\n"
            "Loud, fashionable, dramatic, loves music.\n"
            "She and Aishu are close but compete over absolutely everything."
        ), inline=False)
    embed.add_field(
        name="🌸  Aishu  —  Youngest",
        value=(
            f"`ID: {bot_uid}`\n"
            "Curious, emotional, still figuring herself out.\n"
            "She chats, remembers, and forms real connections with everyone."
        ), inline=False)
    embed.set_footer(text="Family order: Raven > Mia > Aishu")
    return embed


def _memories_embed(user: discord.User | discord.Member, um) -> discord.Embed:
    embed = discord.Embed(
        title=f"🧠  What I Remember About {um.display_name}",
        color=C_PURPLE,
    )
    embed.set_thumbnail(url=user.display_avatar.url)

    # Identity row
    embed.add_field(name="🪪 ID",          value=f"`{um.user_id}`",     inline=True)
    embed.add_field(name="👤 Username",    value=f"`{um.username}`",     inline=True)
    embed.add_field(name="💬 Messages",   value=f"`{um.message_count}`", inline=True)
    embed.add_field(name="📅 First seen", value=um.first_seen[:10],      inline=True)
    embed.add_field(name="\u200b",         value="\u200b",               inline=True)
    embed.add_field(name="\u200b",         value="\u200b",               inline=True)

    if um.facts:
        embed.add_field(
            name="📌  Facts",
            value="\n".join(f"› {f[:90]}" for f in um.facts[-8:]),
            inline=False)
    if um.preferences:
        embed.add_field(
            name="❤️  Preferences",
            value="\n".join(f"› {p[:90]}" for p in um.preferences[-8:]),
            inline=False)
    if um.questions:
        embed.add_field(
            name="❓  Topics You Care About",
            value="\n".join(f"› {q[:90]}" for q in um.questions[-5:]),
            inline=False)
    if not um.facts and not um.preferences and not um.questions:
        embed.description = "I only know your name so far! keep chatting~ 🌸"

    embed.set_footer(
        text=f"!forget <topic>  •  !reset to wipe all  •  {aishu.name}")
    return embed


def _lb_embed(guild: discord.Guild, bot: commands.Bot) -> discord.Embed:
    top = [x for x in aishu.get_leaderboard(guild.id, 12)
           if x[0] not in FAMILY_IDS][:10]
    if not top:
        return _e("💕  No Data Yet",
                  "Nobody's chatted with me here yet! Talk to me first~ 💕")
    embed = discord.Embed(
        title=f"💕  {aishu.name}'s Favorite People",
        description=f"*in {guild.name}  •  based on chats, facts shared, questions asked*",
        color=C_ROSE,
    )
    embed.set_thumbnail(url=bot.user.display_avatar.url)
    for i, (uid, uname, score) in enumerate(top):
        medal  = MEDALS[i] if i < 3 else f"`#{i+1}`"
        member = guild.get_member(uid)
        name   = member.display_name if member else uname
        mention= member.mention      if member else f"`{uname}`"
        tags   = " 💕" if aishu.is_lover(uid) else ""
        bar    = "▓" * min(10, int(score / 20)) + "░" * max(0, 10 - int(score / 20))
        embed.add_field(
            name=f"{medal}  {name}{tags}",
            value=f"{mention}\n`{bar}` **{score:.0f} pts**",
            inline=False)
    embed.set_footer(
        text=f"Scores update every message  •  {aishu.name} {aishu.mood_emoji()}")
    _ts(embed)
    return embed


def _profile_embed(member: discord.Member | discord.User,
                    guild_id: int) -> discord.Embed:
    if member.id in FAMILY_IDS:
        info  = FAMILY[member.id]
        embed = discord.Embed(
            title=f"🌸  {info['name']}  —  {info['role'].title()}",
            description=(
                f"{info['description']}\n\n"
                f"*Character bot — Aishu's family. Does not chat.*"
            ),
            color=C_PINK,
        )
        embed.set_thumbnail(url=member.display_avatar.url)
        embed.set_footer(text=f"Family of {aishu.name}")
        return embed

    um    = mem.load(member.id, str(member), member.display_name)
    lb    = aishu.get_leaderboard(guild_id, 100)
    rank  = next((i+1 for i,(uid,_,_) in enumerate(lb) if uid==member.id), None)
    score = next((s for uid,_,s in lb if uid==member.id), 0.0)
    bar   = "▓" * min(10, int(score/20)) + "░" * max(0, 10-int(score/20))

    embed = discord.Embed(
        title=f"👤  {member.display_name}",
        color=C_PURPLE,
    )
    embed.set_thumbnail(url=member.display_avatar.url)
    embed.add_field(name="🪪 Discord ID",  value=f"`{member.id}`",          inline=True)
    embed.add_field(name="👤 Username",    value=f"`{str(member)}`",          inline=True)
    embed.add_field(name="💬 Messages",   value=f"`{um.message_count}`",      inline=True)
    embed.add_field(name="📅 First seen", value=um.first_seen[:10],           inline=True)
    embed.add_field(name="🏆 Server Rank",
                    value=f"`#{rank}`" if rank else "`unranked`",             inline=True)
    embed.add_field(name="⭐ Fav Score",  value=f"`{score:.0f} pts`",         inline=True)
    embed.add_field(name="📊 Score Bar",
                    value=f"`[{bar}]`",                                       inline=False)
    if aishu.is_lover(member.id):
        embed.add_field(name="💕 Status",
                        value="Aishu's **special person** 💕",               inline=False)
    if um.facts or um.preferences:
        known = (um.facts + um.preferences)[-4:]
        embed.add_field(
            name="🧠  Aishu Remembers",
            value="\n".join(f"› {x[:80]}" for x in known),
            inline=False)
    embed.set_footer(text=f"Memory keyed to ID {member.id}  •  {aishu.name}")
    _ts(embed)
    return embed


def _whois_embed(member: discord.Member) -> discord.Embed:
    embed = discord.Embed(
        title=f"🔍  {member.display_name}",
        color=member.color if member.color.value else C_BLUE,
    )
    embed.set_thumbnail(url=member.display_avatar.url)
    embed.add_field(name="🪪 User ID",       value=f"`{member.id}`",         inline=True)
    embed.add_field(name="👤 Username",      value=f"`{str(member)}`",        inline=True)
    embed.add_field(name="🤖 Bot?",          value="Yes" if member.bot else "No", inline=True)
    embed.add_field(name="📅 Account Created",
                    value=discord.utils.format_dt(member.created_at, "D"),   inline=True)
    if hasattr(member, "joined_at") and member.joined_at:
        embed.add_field(name="📥 Joined Server",
                    value=discord.utils.format_dt(member.joined_at, "D"),    inline=True)
    if hasattr(member, "roles"):
        roles = [r.mention for r in member.roles if r.name != "@everyone"]
        if roles:
            embed.add_field(
                name=f"🎭 Roles ({len(roles)})",
                value=" ".join(roles[-10:]) if len(roles) <= 10
                      else " ".join(roles[-10:]) + f" +{len(roles)-10} more",
                inline=False)
    embed.set_footer(text=f"Requested  •  {aishu.name}")
    _ts(embed)
    return embed


def _serverinfo_embed(guild: discord.Guild) -> discord.Embed:
    embed = discord.Embed(
        title=f"🏠  {guild.name}",
        color=C_BLUE,
    )
    if guild.icon:
        embed.set_thumbnail(url=guild.icon.url)
    embed.add_field(name="🪪 Server ID",   value=f"`{guild.id}`",           inline=True)
    embed.add_field(name="👑 Owner",        value=f"<@{guild.owner_id}>",    inline=True)
    embed.add_field(name="📅 Created",
                    value=discord.utils.format_dt(guild.created_at, "D"),   inline=True)
    embed.add_field(name="👥 Members",      value=f"`{guild.member_count}`", inline=True)
    embed.add_field(name="💬 Channels",
                    value=f"`{len(guild.channels)}`",                        inline=True)
    embed.add_field(name="🎭 Roles",
                    value=f"`{len(guild.roles)}`",                           inline=True)
    if guild.description:
        embed.add_field(name="📝 Description", value=guild.description, inline=False)
    embed.set_footer(text=f"{aishu.name}  •  Server Info")
    _ts(embed)
    return embed


def _botinfo_embed(bot: commands.Bot, start_time: float,
                   detailed: bool = False) -> discord.Embed:
    uptime_secs = int(time.time() - start_time)
    h, rem = divmod(uptime_secs, 3600)
    m, s   = divmod(rem, 60)
    uptime = f"{h}h {m}m {s}s"

    embed = discord.Embed(
        title=f"🌸  {aishu.name}  —  Bot Info",
        color=C_PINK,
    )
    embed.set_thumbnail(url=bot.user.display_avatar.url)
    embed.add_field(name="🪪 Bot ID",    value=f"`{bot.user.id}`",           inline=True)
    embed.add_field(name="🏓 Latency",   value=f"`{round(bot.latency*1000)}ms`",inline=True)
    embed.add_field(name="⏱️ Uptime",    value=f"`{uptime}`",                inline=True)
    embed.add_field(name="🏠 Servers",   value=f"`{len(bot.guilds)}`",       inline=True)
    embed.add_field(name="👥 Users",     value=f"`{mem.user_count()}`",      inline=True)
    embed.add_field(name="🎭 Mood",
                    value=f"{aishu.mood} {aishu.mood_emoji()}",               inline=True)
    if detailed:
        embed.add_field(name="💬 Prefix",   value=f"`{config.PREFIX}`",      inline=True)
        embed.add_field(name="💕 Style",
                        value=aishu.get("reply_style","casual"),              inline=True)
        embed.add_field(name="⭐ Lover",    value=aishu.lover_name,           inline=True)
    embed.set_footer(text=f"discord.py  •  {aishu.name}")
    _ts(embed)
    return embed


async def setup(bot: commands.Bot):
    await bot.add_cog(Chat(bot))