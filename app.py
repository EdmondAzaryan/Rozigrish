import os
import json
import time
import hmac
import hashlib
import sqlite3
import threading
import requests
import random

from urllib.parse import parse_qsl
from flask import Flask, request, jsonify

# =============== НАСТРОЙКИ ===============
BOT_TOKEN = "8316070421:AAEohM_uWKTdfCFHxexEwMPf403ViGYQp5g"
APP_URL = "https://edmondazaryan.github.io/Rozigrish/"

# ⚠️ ТУТ ТВОИ КАНАЛЫ (можешь менять)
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
    response = requests.post(BOT_API + method, json=data or {}, timeout=40)
    return response.json()

def send_message(chat_id, text, keyboard=None):
    data = {"chat_id": chat_id, "text": text, "parse_mode": "HTML"}
    if keyboard:
        data["reply_markup"] = keyboard
    return telegram("sendMessage", data)

# =============== ПРОВЕРКА ПОДПИСКИ ===============
def check_subscription(user_id):
    for channel in SPONSOR_CHANNELS:
        result = telegram("getChatMember", {"chat_id": channel, "user_id": user_id})
        if not result.get("ok"):
            print("CHANNEL ERROR:", result)
            return False, f"Ошибка проверки канала {channel}. Бот должен быть админом."
        status = result["result"].get("status")
        if status in ("creator", "administrator", "member") or (status == "restricted" and result["result"].get("is_member")):
            continue
        return False, f"Подпишитесь на канал {channel}"
    return True, ""

# =============== ПРОВЕРКА INIT DATA ===============
def verify_init_data(init_data):
    if not init_data: return None
    try:
        parsed = dict(parse_qsl(init_data, keep_blank_values=True))
        received_hash = parsed.pop("hash", None)
        if not received_hash: return None
        data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(parsed.items()))
        secret_key = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
        calculated_hash = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(calculated_hash, received_hash): return None
        return json.loads(parsed["user"])
    except:
        return None

# =============== API ДЛЯ HTML ===============
@app.after_request
def add_cors(response):
    response.headers["Access-Control-Allow-Origin"] = "https://edmondazaryan.github.io"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type"
    response.headers["Access-Control-Allow-Methods"] = "POST, OPTIONS"
    return response

@app.route("/api/join", methods=["POST", "OPTIONS"])
def join():
    if request.method == "OPTIONS": return "", 204
    body = request.get_json(silent=True) or {}
    
    # Если HTML передал ID = 1, мы его просто игнорируем и юзаем "1"
    giveaway_id = str(body.get("giveaway_id", "1"))
    
    user = verify_init_data(body.get("init_data", ""))
    if not user:
        return jsonify({"status": "error", "message": "Ошибка Telegram"}), 401

    subscribed, msg = check_subscription(user["id"])
    if not subscribed: 
        return jsonify({"status": "error", "message": msg})

    with sqlite3.connect(DB_NAME) as db:
        cursor = db.execute("""
            INSERT OR IGNORE INTO participants (giveaway_id, user_id, username, first_name, joined_at)
            VALUES (?, ?, ?, ?, ?)
        """, (giveaway_id, user["id"], user.get("username", ""), user.get("first_name", ""), int(time.time())))
        
        if cursor.rowcount == 0:
            return jsonify({"status": "already"})
    return jsonify({"status": "success"})

@app.route("/health")
def health(): return jsonify({"status": "online"})

# =============== БОТ ===============
def run_bot():
    print("BOT STARTED")
    offset = None

    while True:
        try:
            params = {"timeout": 30}
            if offset: params["offset"] = offset
            res = requests.get(BOT_API + "getUpdates", params=params, timeout=40).json()
            if not res.get("ok"): continue

            for update in res["result"]:
                offset = update["update_id"] + 1
                message = update.get("message")
                if not message: continue

                chat_id = message["chat"]["id"]
                text = message.get("text", "").strip()
                user_id = message["from"]["id"]

                # Команда /pick (выбор победителей)
                if text.startswith("/pick"):
                    try:
                        with sqlite3.connect(DB_NAME) as db:
                            users = db.execute("SELECT user_id, first_name, username FROM participants").fetchall()
                        if not users:
                            send_message(chat_id, "❌ Нет участников.")
                        else:
                            winners = random.sample(users, min(3, len(users))) # Выбирает 3-х
                            win_text = "🏆 <b>Победители:</b>\n\n"
                            for w in winners:
                                win_text += f"👤 {w[1]} (@{w[2]}) ID: {w[0]}\n"
                            send_message(chat_id, win_text)
                    except Exception as e:
                        send_message(chat_id, "❌ Ошибка.")
                    continue

                # Обычный старт
                if text == "/start":
                    keyboard = {
                        "inline_keyboard": [[
                            {
                                "text": "🎁 Участвовать в розыгрыше",
                                "web_app": {"url": APP_URL}
                            }
                        ]]
                    }
                    send_message(chat_id, "🎉 Нажми кнопку ниже, чтобы проверить подписку и участвовать!", keyboard)

        except Exception as e:
            print("BOT ERROR:", e)
            time.sleep(3)

# =============== ЗАПУСК ===============
def run_server():
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False, use_reloader=False, threaded=True)

if __name__ == "__main__":
    threading.Thread(target=run_server, daemon=True).start()
    time.sleep(2)
    run_bot()
