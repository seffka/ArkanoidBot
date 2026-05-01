from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import signal
import time
from pathlib import Path
from urllib.parse import parse_qsl

from aiohttp import web
from telegram import (
    CallbackGame,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Update,
    WebAppInfo,
)
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
)


logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    level=os.getenv("LOG_LEVEL", "INFO"),
)
LOGGER = logging.getLogger("arkanoid-bot")
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("telegram").setLevel(logging.WARNING)
logging.getLogger("telegram.ext").setLevel(logging.INFO)

BOT_TOKEN = os.environ["BOT_TOKEN"]
PUBLIC_URL = os.getenv("PUBLIC_URL", "").rstrip("/")
GAME_SHORT_NAME = os.getenv("GAME_SHORT_NAME", "").strip()
PORT = int(os.getenv("PORT", "8080"))
DATA_DIR = Path(os.getenv("DATA_DIR", "/data"))
SCORES_FILE = DATA_DIR / "scores.json"
INITDATA_MAX_AGE = int(os.getenv("INITDATA_MAX_AGE", "86400"))


def game_url() -> str:
    if PUBLIC_URL:
        return f"{PUBLIC_URL}/game"
    return ""


def play_markup() -> InlineKeyboardMarkup | None:
    url = game_url()
    if not url:
        return None

    if GAME_SHORT_NAME:
        return InlineKeyboardMarkup(
            [[InlineKeyboardButton("Play Arkanoid", callback_game=CallbackGame())]]
        )

    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("Play Arkanoid", web_app=WebAppInfo(url=url))]]
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = (
        "Arkanoid is ready.\n\n"
        "Use /play to launch the game. Move the paddle, break the bricks, "
        "and try to beat the high score."
    )
    await update.effective_message.reply_text(text, reply_markup=play_markup())


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(
        "Commands:\n"
        "/play - launch Arkanoid\n"
        "/scores - show the leaderboard\n"
        "/help - show this help"
    )


async def play(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    markup = play_markup()
    if not markup:
        await update.effective_message.reply_text(
            "Set PUBLIC_URL to your HTTPS domain first, then restart the bot."
        )
        return

    if GAME_SHORT_NAME:
        await context.bot.send_game(
            chat_id=update.effective_chat.id,
            game_short_name=GAME_SHORT_NAME,
            reply_markup=markup,
        )
        return

    await update.effective_message.reply_text(
        "Tap to play Arkanoid.", reply_markup=markup
    )


async def scores(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    rows = load_scores()
    if not rows:
        await update.effective_message.reply_text("No scores yet. First brick awaits.")
        return

    lines = ["Top Arkanoid scores:"]
    for idx, row in enumerate(rows[:10], start=1):
        lines.append(f"{idx}. {row['name']} - {row['score']}")
    await update.effective_message.reply_text("\n".join(lines))


async def game_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.game_short_name:
        return

    if query.game_short_name != GAME_SHORT_NAME:
        await query.answer(text="Unknown game.", show_alert=True)
        return

    await query.answer(url=game_url())


def verify_init_data(init_data: str) -> dict:
    if not init_data:
        raise web.HTTPUnauthorized(text="Missing Telegram initData")

    pairs = dict(parse_qsl(init_data, keep_blank_values=True))
    received_hash = pairs.pop("hash", None)
    if not received_hash:
        raise web.HTTPUnauthorized(text="Missing initData hash")

    data_check_string = "\n".join(f"{key}={pairs[key]}" for key in sorted(pairs))
    secret = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
    expected_hash = hmac.new(
        secret, data_check_string.encode(), hashlib.sha256
    ).hexdigest()

    if not hmac.compare_digest(expected_hash, received_hash):
        raise web.HTTPUnauthorized(text="Invalid initData signature")

    auth_date = int(pairs.get("auth_date", "0") or "0")
    if INITDATA_MAX_AGE and time.time() - auth_date > INITDATA_MAX_AGE:
        raise web.HTTPUnauthorized(text="Expired initData")

    user = json.loads(pairs.get("user", "{}"))
    if not user.get("id"):
        raise web.HTTPUnauthorized(text="Missing Telegram user")
    return user


def load_scores() -> list[dict]:
    try:
        return json.loads(SCORES_FILE.read_text())
    except FileNotFoundError:
        return []
    except json.JSONDecodeError:
        LOGGER.warning("Ignoring invalid scores file at %s", SCORES_FILE)
        return []


def save_score(user: dict, score: int) -> list[dict]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    rows = load_scores()
    name = (
        user.get("username")
        or " ".join(filter(None, [user.get("first_name"), user.get("last_name")]))
        or f"Player {user['id']}"
    )
    rows.append(
        {
            "user_id": user["id"],
            "name": name,
            "score": score,
            "created_at": int(time.time()),
        }
    )
    rows.sort(key=lambda item: item["score"], reverse=True)

    best_by_user = {}
    for row in rows:
        best_by_user.setdefault(row["user_id"], row)
    rows = sorted(best_by_user.values(), key=lambda item: item["score"], reverse=True)
    rows = rows[:10]
    SCORES_FILE.write_text(json.dumps(rows, indent=2))
    return rows


async def get_scores(request: web.Request) -> web.Response:
    return web.json_response({"scores": load_scores()[:10]})


async def post_score(request: web.Request) -> web.Response:
    payload = await request.json()
    score = max(0, int(payload.get("score", 0)))
    user = verify_init_data(payload.get("initData", ""))
    rows = save_score(user, score)
    return web.json_response({"ok": True, "scores": rows})


async def index(request: web.Request) -> web.FileResponse:
    return web.FileResponse(Path(__file__).parent / "web" / "index.html")


async def root(request: web.Request) -> web.HTTPFound:
    return web.HTTPFound("/game")


def create_web_app() -> web.Application:
    app = web.Application()
    app.router.add_get("/api/scores", get_scores)
    app.router.add_post("/api/score", post_score)
    app.router.add_get("/", root)
    app.router.add_get("/game", index)
    app.router.add_get("/game/", index)
    return app


async def main() -> None:
    telegram_app = Application.builder().token(BOT_TOKEN).build()
    telegram_app.add_handler(CommandHandler("start", start))
    telegram_app.add_handler(CommandHandler("help", help_command))
    telegram_app.add_handler(CommandHandler("play", play))
    telegram_app.add_handler(CommandHandler("scores", scores))
    telegram_app.add_handler(CallbackQueryHandler(game_callback))

    runner = web.AppRunner(create_web_app())
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()
    LOGGER.info("Game server listening on port %s", PORT)

    await telegram_app.initialize()
    await telegram_app.start()
    await telegram_app.updater.start_polling(drop_pending_updates=True)
    LOGGER.info("Telegram bot polling started")

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop_event.set)

    await stop_event.wait()
    LOGGER.info("Shutting down")
    await telegram_app.updater.stop()
    await telegram_app.stop()
    await telegram_app.shutdown()
    await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
