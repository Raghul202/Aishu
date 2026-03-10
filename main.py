"""
main.py — Aishu Bot
Run: python main.py
Tokens in config.py — no .env, no os.getenv
"""

import asyncio, random, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import discord
from discord.ext import commands

import config
from core.memory import mem
from core.aishu_state import aishu
from core.shared_memory import shared_mem
from core.ai import get_reply
from core.ratelimit import limiter
from core.logger import get_logger

log = get_logger("main")


def _create_bot() -> commands.Bot:
    intents = discord.Intents.default()
    intents.message_content = True
    intents.members = True
    return commands.Bot(
        command_prefix=config.PREFIX,
        intents=intents,
        help_command=None,
        case_insensitive=True,
    )


async def _send_ai(channel: discord.TextChannel,
                   message: discord.Message,
                   uid: int, guild_id: int,
                   username: str, display_name: str, text: str):
    from commands.chat import _do_reply
    await _do_reply(message, uid, guild_id, username, display_name, text)


async def main():
    if "PASTE_YOUR" in config.DISCORD_TOKEN:
        print("❌  Set DISCORD_TOKEN in config.py"); sys.exit(1)
    if "PASTE_YOUR" in config.OPENROUTER_API_KEY:
        print("❌  Set OPENROUTER_API_KEY in config.py"); sys.exit(1)

    bot = _create_bot()

    @bot.event
    async def on_ready():
        await bot.change_presence(activity=discord.Game(name=aishu.status_text))
        try:
            synced = await bot.tree.sync()
            log.info(f"Synced {len(synced)} slash commands")
        except Exception as e:
            log.warning(f"Slash sync failed: {e}")
        log.info(f"Online: {bot.user} | {len(bot.guilds)} guilds | {mem.user_count()} users")
        print(f"\n{'═'*48}")
        print(f"  {aishu.name} is online!  {bot.user}")
        print(f"  Guilds: {len(bot.guilds)}  •  Users: {mem.user_count()}")
        print(f"  Mood: {aishu.mood} {aishu.mood_emoji()}")
        print(f"{'═'*48}\n")

    @bot.event
    async def on_command_error(ctx, error):
        if isinstance(error, commands.CommandNotFound): return
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("you don't have permission for that 🚫", delete_after=5)
        elif isinstance(error, commands.CommandOnCooldown):
            await ctx.send(f"slow down! {error.retry_after:.1f}s 😅", delete_after=4)
        elif isinstance(error, commands.MissingRequiredArgument):
            await ctx.send(f"missing: `{error.param.name}`", delete_after=5)
        else:
            log.error(f"Error in {ctx.command}: {error}")

    @bot.event
    async def on_message(message: discord.Message):
        if message.author.bot:
            return

        uid          = message.author.id
        username     = str(message.author)
        display_name = message.author.display_name

        # ── DM path ───────────────────────────────────────────────
        if not message.guild:
            text = message.content.strip()
            if not text: return
            if limiter.is_limited(uid):
                await message.channel.send(
                    f"slow down! {limiter.cooldown(uid):.1f}s 😅", delete_after=4)
                return
            await _send_ai(message.channel, message, uid, 0, username, display_name, text)
            return

        await bot.process_commands(message)

        guild_id  = message.guild.id
        auto_ch   = aishu.get_auto_channel(guild_id)
        mentioned = bot.user in message.mentions
        in_ch     = message.channel.id == auto_ch

        if not (in_ch or mentioned):
            return

        text = message.content.replace(f"<@{bot.user.id}>", "").strip()
        if not text: return

        if limiter.is_limited(uid):
            await message.reply(f"slow down! {limiter.cooldown(uid):.1f}s 😅",
                                 delete_after=4, mention_author=False)
            return

        await _send_ai(message.channel, message, uid, guild_id, username, display_name, text)

    await bot.load_extension("commands.chat")

    try:
        await bot.start(config.DISCORD_TOKEN)
    finally:
        mem.flush_all()
        aishu.flush()
        shared_mem.flush_all()
        log.info("Saved. Goodbye!")


if __name__ == "__main__":
    asyncio.run(main())