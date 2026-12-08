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
DB_NAME = "giveaway.db"
BOT_API = f"https://api.telegram.org/bot{BOT_TOKEN}/"

app = Flask(__name__)
creator_states = {}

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
        db.execute("""
            CREATE TABLE IF NOT EXISTS giveaways (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                creator_id INTEGER NOT NULL,
                channels TEXT,
                winners_count INTEGER,
                end_time INTEGER,
                is_finished INTEGER DEFAULT 0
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
def check_subscription(user_id, channels_list):
    # Если каналов нет, сразу возвращаем True (подписка не требуется)
    if not channels_list or channels_list == ['']:
        return True, ""
        
    for channel in channels_list:
        channel = channel.strip()
        if not channel: continue
        result = telegram("getChatMember", {"chat_id": channel, "user_id": user_id})
        if not result.get("ok"):
            return False, f"Бот не может проверить канал {channel}. Убедитесь, что бот админ."
        status = result["result"].get("status")
        if status in ("creator", "administrator", "member") or (status == "restricted" and result["result"].get("is_member")):
            continue
        return False, f"Подпишитесь на канал {channel}"
    return True, ""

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
    
    user_id = body.get("user_id")
    if not user_id:
        return jsonify({"status": "error", "message": "Нет ID"}), 401

    giveaway_id = str(body.get("giveaway_id", "1"))
    
    with sqlite3.connect(DB_NAME) as db:
        gw = db.execute("SELECT channels, end_time, is_finished FROM giveaways WHERE id=?", (giveaway_id,)).fetchone()
    
    if not gw:
        return jsonify({"status": "error", "message": "Розыгрыш не найден."})
    
    if gw[2] == 1 or time.time() > gw[1]:
        return jsonify({"status": "error", "message": "Розыгрыш уже завершен."})
        
    # Если каналы указаны, проверяем подписку
    if gw[0] and gw[0].strip() != "-":
        channels = [c.strip() for c in gw[0].split(",")]
        subscribed, msg = check_subscription(user_id, channels)
        if not subscribed: 
            return jsonify({"status": "error", "message": msg})

    with sqlite3.connect(DB_NAME) as db:
        cursor = db.execute("""
            INSERT OR IGNORE INTO participants (giveaway_id, user_id, username, first_name, joined_at)
            VALUES (?, ?, ?, ?, ?)
        """, (giveaway_id, user_id, body.get("username", ""), body.get("first_name", ""), int(time.time())))
        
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
                
                # --- ОБРАБОТКА НАЖАТИЙ НА КНОПКИ ---
                if "callback_query" in update:
                    cb = update["callback_query"]
                    cb_id = cb["id"]
                    chat_id = cb["message"]["chat"]["id"]
                    user_id = cb["from"]["id"]
                    data = cb["data"]

                    if data == "create_gw":
                        creator_states[chat_id] = {"step": "channels", "user_id": user_id}
                        send_message(chat_id, "1️⃣ Напиши каналы для обязательной подписки через запятую (например: <code>@channel1, @channel2</code>).\n\nЕсли подписка НЕ нужна, напиши <b>нет</b> или поставь <b>-</b>")
                        telegram("answerCallbackQuery", {"callback_query_id": cb_id})
                    continue

                # --- ОБРАБОТКА ТЕКСТА ---
                message = update.get("message")
                if not message: continue

                chat_id = message["chat"]["id"]
                text = message.get("text", "").strip()
                user_id = message["from"]["id"]

                if chat_id in creator_states:
                    state = creator_states[chat_id]
                    
                    if state["step"] == "channels":
                        # Если написали "нет" или "-", то оставляем каналы пустыми
                        if text.lower() == "нет" or text == "-":
                            state["channels"] = ""
                        else:
                            state["channels"] = text
                            
                        state["step"] = "winners"
                        send_message(chat_id, "2️⃣ Сколько победителей будет? (Напиши число)")
                    
                    elif state["step"] == "winners":
                        try:
                            state["winners"] = int(text)
                            state["step"] = "time"
                            send_message(chat_id, "3️⃣ Через сколько часов закончится? (Напиши число, например: 24)")
                        except:
                            send_message(chat_id, "❌ Напиши просто число (например: 3)")
                    
                    elif state["step"] == "time":
                        try:
                            hours = int(text)
                            end_time = int(time.time()) + (hours * 3600)
                            
                            with sqlite3.connect(DB_NAME) as db:
                                cur = db.execute("""
                                    INSERT INTO giveaways (creator_id, channels, winners_count, end_time) 
                                    VALUES (?, ?, ?, ?)
                                """, (state["user_id"], state["channels"], state["winners"], end_time))
                                gw_id = cur.lastrowid
                            
                            del creator_states[chat_id]
                            
                            link = f"{APP_URL}?id={gw_id}"
                            
                            # ⚠️ ВОТ ТУТ ИЗМЕНЕНИЕ: web_app вместо url
                            keyboard = {"inline_keyboard": [[{"text": "🎁 Открыть розыгрыш", "web_app": {"url": link}}]]}
                            
                            send_message(chat_id, f"✅ Розыгрыш создан! ID: <b>{gw_id}</b>\n\nСсылка для участников:\n{link}\n\nЧтобы узнать победителей, напиши /my_results {gw_id}", keyboard)
                        except:
                            send_message(chat_id, "❌ Напиши просто число (например: 24)")
                    continue

                # --- КОМАНДЫ ---
                if text == "/start":
                    keyboard = {
                        "inline_keyboard": [
                            [{"text": "➕ Создать розыгрыш", "callback_data": "create_gw"}]
                        ]
                    }
                    send_message(chat_id, "👋 Привет! Ты можешь создать свой розыгрыш. Нажми кнопку ниже.", keyboard)
                
                elif text.startswith("/my_results"):
                    try:
                        parts = text.split()
                        gw_id = parts[1]
                        
                        with sqlite3.connect(DB_NAME) as db:
                            gw = db.execute("SELECT creator_id, winners_count, is_finished FROM giveaways WHERE id=?", (gw_id,)).fetchone()
                            
                            if not gw or gw[0] != user_id:
                                send_message(chat_id, "❌ Это не твой розыгрыш.")
                                continue
                                
                            if gw[2] == 0:
                                users = db.execute("SELECT user_id, first_name, username FROM participants WHERE giveaway_id=?", (gw_id,)).fetchall()
                                if not users:
                                    send_message(chat_id, "❌ В розыгрыше нет участников.")
                                    continue
                                
                                winners_count = min(gw[1], len(users))
                                winners = random.sample(users, winners_count)
                                
                                win_text = f"🏆 <b>Победители розыгрыша {gw_id}:</b>\n\n"
                                for w in winners:
                                    name = w[1] or "Без имени"
                                    username = f" (@{w[2]})" if w[2] else ""
                                    win_text += f"👤 {name}{username} (ID: {w[0]})\n"
                                
                                send_message(chat_id, win_text)
                                db.execute("UPDATE giveaways SET is_finished=1 WHERE id=?", (gw_id,))
                                db.commit()
                    except:
                        send_message(chat_id, "❌ Ошибка. Напиши: /my_results <ID_розыгрыша>")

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
