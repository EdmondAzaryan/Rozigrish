import os
import json
import time
import hmac
import hashlib
import sqlite3
import threading
import requests

from urllib.parse import parse_qsl
from flask import Flask, request, jsonify


# =============== НАСТРОЙКИ ===============

BOT_TOKEN = "8316070421:AAEohM_uWKTdfCFHxexEwMPf403ViGYQp5g"

APP_URL = "https://edmondazaryan.github.io/Rozigrish/"

SPONSOR_CHANNELS = [
    "@grandrpnewsbot",
    "@ModsAndSoft"
]

DB_NAME = "giveaway.db"
MAX_AUTH_AGE = 86400

BOT_API = f"https://api.telegram.org/bot{BOT_TOKEN}/"

app = Flask(__name__)


# =============== БАЗА ДАННЫХ ===============

def init_db():
    with sqlite3.connect(DB_NAME) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS participants (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                giveaway_id TEXT NOT NULL,
                user_id INTEGER NOT NULL,
                username TEXT,
                first_name TEXT,
                joined_at INTEGER,
                UNIQUE(giveaway_id, user_id)
            )
        """)


init_db()


# =============== TELEGRAM API ===============

def telegram(method, data=None):
    response = requests.post(
        BOT_API + method,
        json=data or {},
        timeout=40
    )
    return response.json()


def send_message(chat_id, text, keyboard=None):
    data = {
        "chat_id": chat_id,
        "text": text
    }

    if keyboard:
        data["reply_markup"] = keyboard

    return telegram("sendMessage", data)


# =============== ПРОВЕРКА TELEGRAM INIT DATA ===============

def verify_init_data(init_data):
    if not init_data:
        return None

    try:
        parsed = dict(parse_qsl(init_data, keep_blank_values=True))
        received_hash = parsed.pop("hash", None)

        if not received_hash:
            return None

        data_check_string = "\n".join(
            f"{key}={value}"
            for key, value in sorted(parsed.items())
        )

        secret_key = hmac.new(
            b"WebAppData",
            BOT_TOKEN.encode(),
            hashlib.sha256
        ).digest()

        calculated_hash = hmac.new(
            secret_key,
            data_check_string.encode(),
            hashlib.sha256
        ).hexdigest()

        if not hmac.compare_digest(calculated_hash, received_hash):
            return None

        auth_date = int(parsed.get("auth_date", 0))

        if time.time() - auth_date > MAX_AUTH_AGE:
            return None

        if auth_date > time.time() + 60:
            return None

        user = json.loads(parsed["user"])

        if not isinstance(user.get("id"), int):
            return None

        return user

    except Exception as e:
        print("INIT DATA ERROR:", e)
        return None


# =============== ПРОВЕРКА ПОДПИСКИ ===============

def check_subscription(user_id):
    for channel in SPONSOR_CHANNELS:

        result = telegram("getChatMember", {
            "chat_id": channel,
            "user_id": user_id
        })

        if not result.get("ok"):
            print("CHANNEL ERROR:", channel, result)
            return False, "Не удалось проверить канал " + channel

        member = result["result"]
        status = member.get("status")

        if status in ("creator", "administrator", "member"):
            continue

        if status == "restricted" and member.get("is_member"):
            continue

        return False, "Подпишитесь на канал " + channel

    return True, ""


# =============== MINI APP API ===============

@app.after_request
def add_cors(response):
    response.headers["Access-Control-Allow-Origin"] = (
        "https://edmondazaryan.github.io"
    )
    response.headers["Access-Control-Allow-Headers"] = "Content-Type"
    response.headers["Access-Control-Allow-Methods"] = "POST, OPTIONS"
    return response


@app.route("/api/join", methods=["POST", "OPTIONS"])
def join():

    if request.method == "OPTIONS":
        return "", 204

    body = request.get_json(silent=True) or {}

    user = verify_init_data(body.get("init_data", ""))

    if not user:
        return jsonify({
            "status": "error",
            "message": "Не удалось подтвердить данные Telegram. Откройте приложение заново."
        }), 401

    giveaway_id = str(body.get("giveaway_id", "1"))

    user_id = user["id"]
    username = user.get("username", "")
    first_name = user.get("first_name", "")

    subscribed, message = check_subscription(user_id)

    if not subscribed:
        return jsonify({
            "status": "error",
            "message": message
        })

    with sqlite3.connect(DB_NAME) as db:

        cursor = db.execute("""
            INSERT OR IGNORE INTO participants
            (giveaway_id, user_id, username, first_name, joined_at)
            VALUES (?, ?, ?, ?, ?)
        """, (
            giveaway_id,
            user_id,
            username,
            first_name,
            int(time.time())
        ))

        if cursor.rowcount == 0:
            return jsonify({"status": "already"})

    return jsonify({"status": "success"})


@app.route("/health")
def health():
    return jsonify({
        "status": "online",
        "service": "Giveaway Backend"
    })


# =============== ЗАПУСК СЕРВЕРА ===============

def run_server():
    print("GIVEAWAY SERVER STARTED")
    port = int(os.environ.get("PORT", 5000))
    app.run(
        host="0.0.0.0",
        port=port,
        debug=False,
        use_reloader=False,
        threaded=True
    )


# =============== TELEGRAM BOT ===============

def run_bot():
    print("TELEGRAM BOT STARTED")

    offset = None

    while True:
        try:
            params = {"timeout": 30}

            if offset is not None:
                params["offset"] = offset

            result = requests.get(
                BOT_API + "getUpdates",
                params=params,
                timeout=40
            ).json()

            if not result.get("ok"):
                print("BOT ERROR:", result)
                time.sleep(3)
                continue

            for update in result["result"]:

                offset = update["update_id"] + 1

                message = update.get("message")

                if not message:
                    continue

                chat_id = message["chat"]["id"]
                text = message.get("text", "")

                if text == "/start":

                    keyboard = {
                        "inline_keyboard": [[
                            {
                                "text": "🎁 Участвовать в розыгрыше",
                                "web_app": {
                                    "url": APP_URL
                                }
                            }
                        ]]
                    }

                    send_message(
                        chat_id,
                        "🎉 Добро пожаловать!\n\n"
                        "Нажми кнопку ниже, чтобы проверить "
                        "подписку и принять участие в розыгрыше.",
                        keyboard
                    )

        except Exception as e:
            print("BOT ERROR:", e)
            time.sleep(3)


# =============== СТАРТ ВСЕГО ===============

if __name__ == "__main__":

    server_thread = threading.Thread(
        target=run_server,
        daemon=True
    )

    server_thread.start()

    time.sleep(2)

    run_bot()