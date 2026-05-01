# Telegram Arkanoid Bot

Python Telegram bot that launches an Arkanoid game as a Telegram Web App, with a tiny `aiohttp` web server for the game and score API.

## Setup

1. Create a bot with [@BotFather](https://t.me/BotFather) and copy its token.
2. Copy `.env.example` to `.env` and set:

   ```env
   BOT_TOKEN=123456:your-token
   PUBLIC_URL=https://your-public-https-domain
   ```

Telegram Web Apps require an HTTPS public URL. For local testing, expose the container with a tunnel such as ngrok or Cloudflare Tunnel and use that URL as `PUBLIC_URL`.

## Run With Docker

```bash
docker build -t telegram-arkanoid-bot .
docker run --env-file .env -p 8080:8080 -v "$(pwd)/data:/data" telegram-arkanoid-bot
```

Open your bot in Telegram and send `/play`.

## Optional Telegram Game Mode

If you create a game in BotFather, set:

```env
GAME_SHORT_NAME=your_game_short_name
```

The bot will then use Telegram's `sendGame` flow. Without `GAME_SHORT_NAME`, it sends a Web App button, which is easier to deploy.

## Development

```bash
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
BOT_TOKEN=... PUBLIC_URL=https://... python bot.py
```

The game server listens on `PORT`, defaulting to `8080`.
