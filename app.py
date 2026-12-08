
import os
import json
import time
import hmac
import hashlib
import sqlite3
import threading
import random
import secrets
import html
import requests

from urllib.parse import parse_qsl
from flask import Flask, request, jsonify

# =============== SETTINGS ===============

BOT_TOKEN = os.environ.get("BOT_TOKEN", "8316070421:AAEohM_uWKTdfCFHxexEwMPf403ViGYQp5g")
APP_URL = "https://edmondazaryan.github.io/Rozigrish/"
BOT_API = f"https://api.telegram.org/bot{BOT_TOKEN}/"

DB_NAME = "giveaway.db"
MAX_AUTH_AGE = 86400
ALLOWED_ORIGIN = "https://edmondazaryan.github.io"

app = Flask(__name__)

# =============== DATABASE ===============

def connect_db():
    db = sqlite3.connect(DB_NAME, timeout=20)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db

def init_db():
    with connect_db() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            created_at INTEGER
        );

        CREATE TABLE IF NOT EXISTS giveaways (
            id TEXT PRIMARY KEY,
            owner_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            description TEXT,
            prize TEXT NOT NULL,
            winner_count INTEGER NOT NULL,
            channels TEXT NOT NULL,
            status TEXT DEFAULT 'active',
            created_at INTEGER NOT NULL,
            FOREIGN KEY(owner_id) REFERENCES users(user_id)
        );

        CREATE TABLE IF NOT EXISTS participants (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            giveaway_id TEXT NOT NULL,
            user_id INTEGER NOT NULL,
            username TEXT,
            first_name TEXT,
            joined_at INTEGER NOT NULL,
            UNIQUE(giveaway_id, user_id),
            FOREIGN KEY(giveaway_id) REFERENCES giveaways(id)
                ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS winners (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            giveaway_id TEXT NOT NULL,
            user_id INTEGER NOT NULL,
            username TEXT,
            first_name TEXT,
            selected_at INTEGER NOT NULL,
            FOREIGN KEY(giveaway_id) REFERENCES giveaways(id)
                ON DELETE CASCADE
        );
        """)

init_db()

# =============== TELEGRAM API ===============

def telegram(method, data=None):
    if not BOT_TOKEN:
        return {"ok": False, "description": "BOT_TOKEN is not configured"}

    try:
        response = requests.post(
            BOT_API + method,
            json=data or {},
            timeout=20
        )
        return response.json()
    except Exception as e:
        print("TELEGRAM ERROR:", e)
        return {"ok": False}

def send_message(chat_id, text, keyboard=None):
    data = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML"
    }
    if keyboard:
        data["reply_markup"] = keyboard
    return telegram("sendMessage", data)

# =============== AUTHENTICATION ===============

def verify_init_data(init_data):
    if not init_data or not BOT_TOKEN:
        return None

    try:
        parsed = dict(parse_qsl(init_data, keep_blank_values=True))
        received_hash = parsed.pop("hash", None)

        if not received_hash:
            return None

        auth_date = int(parsed.get("auth_date", 0))
        now = int(time.time())

        if auth_date <= 0 or now - auth_date > MAX_AUTH_AGE:
            return None

        if auth_date > now + 60:
            return None

        data_check = "\n".join(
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
            data_check.encode(),
            hashlib.sha256
        ).hexdigest()

        if not hmac.compare_digest(calculated_hash, received_hash):
            return None

        user = json.loads(parsed["user"])

        if not isinstance(user.get("id"), int):
            return None

        return user

    except Exception as e:
        print("AUTH ERROR:", e)
        return None

def get_user():
    body = request.get_json(silent=True) or {}
    init_data = body.get("init_data", "")

    if not init_data:
        init_data = request.headers.get("X-Telegram-Init-Data", "")

    user = verify_init_data(init_data)

    if not user:
        return None

    with connect_db() as db:
        db.execute("""
            INSERT INTO users(user_id, username, first_name, created_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                username=excluded.username,
                first_name=excluded.first_name
        """, (
            user["id"],
            user.get("username", ""),
            user.get("first_name", ""),
            int(time.time())
        ))

    return user

# =============== SUBSCRIPTION ===============

def check_subscription(user_id, channels):
    for channel in channels:
        result = telegram("getChatMember", {
            "chat_id": channel,
            "user_id": user_id
        })

        if not result.get("ok"):
            return False, (
                f"Не удалось проверить {channel}. "
                "Проверь, добавлен ли бот в канал и имеет ли он права администратора."
            )

        status = result["result"].get("status")

        is_member = (
            status in ("creator", "administrator", "member")
            or (
                status == "restricted"
                and result["result"].get("is_member")
            )
        )

        if not is_member:
            return False, f"Подпишитесь на канал {channel}"

    return True, ""

# =============== CORS ===============

@app.after_request
def cors(response):
    origin = request.headers.get("Origin", "")

    if origin == ALLOWED_ORIGIN:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Vary"] = "Origin"

    response.headers["Access-Control-Allow-Headers"] = (
        "Content-Type, X-Telegram-Init-Data"
    )
    response.headers["Access-Control-Allow-Methods"] = (
        "GET, POST, OPTIONS"
    )
    return response

@app.before_request
def options_handler():
    if request.method == "OPTIONS":
        return "", 204

# =============== HELPERS ===============

def error(message, code=400):
    return jsonify({"status": "error", "message": message}), code

def get_giveaway(giveaway_id):
    with connect_db() as db:
        return db.execute(
            "SELECT * FROM giveaways WHERE id=?",
            (giveaway_id,)
        ).fetchone()

# =============== USER PROFILE ===============

@app.route("/api/me", methods=["POST"])
def me():
    user = get_user()

    if not user:
        return error("Ошибка авторизации Telegram", 401)

    with connect_db() as db:
        count = db.execute(
            "SELECT COUNT(*) FROM giveaways WHERE owner_id=?",
            (user["id"],)
        ).fetchone()[0]

    return jsonify({
        "status": "success",
        "user": user,
        "giveaways_count": count
    })

# =============== CREATE GIVEAWAY ===============

@app.route("/api/create", methods=["POST"])
def create():
    body = request.get_json(silent=True) or {}
    user = get_user()

    if not user:
        return error("Ошибка авторизации", 401)

    title = str(body.get("title", "")).strip()[:80]
    description = str(body.get("description", "")).strip()[:1000]
    prize = str(body.get("prize", "")).strip()[:200]
    winner_count = body.get("winner_count", 1)
    channels = body.get("channels", [])

    if not title or not prize:
        return error("Заполните название и приз")

    try:
        winner_count = int(winner_count)
        if not 1 <= winner_count <= 100:
            return error("Количество победителей: от 1 до 100")
    except (ValueError, TypeError):
        return error("Неверное количество победителей")

    if not isinstance(channels, list) or len(channels) > 10:
        return error("Можно добавить максимум 10 каналов")

    clean_channels = []

    for channel in channels:
        channel = str(channel).strip()

        if not channel:
            continue

        if not channel.startswith("@"):
            return error("Канал должен начинаться с @")

        if len(channel) > 64:
            return error("Слишком длинное имя канала")

        if channel not in clean_channels:
            clean_channels.append(channel)

    giveaway_id = secrets.token_hex(6)

    with connect_db() as db:
        db.execute("""
            INSERT INTO giveaways(
                id, owner_id, title, description, prize,
                winner_count, channels, status, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?)
        """, (
            giveaway_id,
            user["id"],
            title,
            description,
            prize,
            winner_count,
            json.dumps(clean_channels),
            int(time.time())
        ))

    return jsonify({
        "status": "success",
        "id": giveaway_id,
        "url": APP_URL + "?id=" + giveaway_id
    })

# =============== MY GIVEAWAYS ===============

@app.route("/api/mine", methods=["POST"])
def mine():
    user = get_user()

    if not user:
        return error("Ошибка авторизации", 401)

    with connect_db() as db:
        rows = db.execute("""
            SELECT g.*,
            (SELECT COUNT(*) FROM participants p
             WHERE p.giveaway_id=g.id) AS participants_count
            FROM giveaways g
            WHERE g.owner_id=?
            ORDER BY g.created_at DESC
        """, (user["id"],)).fetchall()

    result = []

    for row in rows:
        item = dict(row)
        item["channels"] = json.loads(item["channels"])
        result.append(item)

    return jsonify({"status": "success", "giveaways": result})

# =============== PUBLIC GIVEAWAY ===============

@app.route("/api/public", methods=["POST"])
def public_giveaway():
    body = request.get_json(silent=True) or {}
    giveaway_id = str(body.get("id", ""))

    with connect_db() as db:
        row = db.execute("""
            SELECT g.*,
            (SELECT COUNT(*) FROM participants p
             WHERE p.giveaway_id=g.id) AS participants_count
            FROM giveaways g
            WHERE g.id=?
        """, (giveaway_id,)).fetchone()

    if not row:
        return error("Розыгрыш не найден", 404)

    item = dict(row)
    item["channels"] = json.loads(item["channels"])
    item.pop("owner_id", None)

    return jsonify({"status": "success", "giveaway": item})

# =============== JOIN ===============

@app.route("/api/join", methods=["POST"])
def join():
    body = request.get_json(silent=True) or {}
    user = get_user()

    if not user:
        return error("Откройте приложение через Telegram", 401)

    giveaway_id = str(body.get("id", ""))

    with connect_db() as db:
        giveaway = db.execute(
            "SELECT * FROM giveaways WHERE id=?",
            (giveaway_id,)
        ).fetchone()

        if not giveaway:
            return error("Розыгрыш не найден", 404)

        if giveaway["status"] != "active":
            return error("Этот розыгрыш уже завершён")

        channels = json.loads(giveaway["channels"])

    subscribed, message = check_subscription(user["id"], channels)

    if not subscribed:
        return jsonify({
            "status": "not_subscribed",
            "message": message
        })

    with connect_db() as db:
        try:
            db.execute("""
                INSERT INTO participants(
                    giveaway_id, user_id, username, first_name, joined_at
                )
                VALUES (?, ?, ?, ?, ?)
            """, (
                giveaway_id,
                user["id"],
                user.get("username", ""),
                user.get("first_name", ""),
                int(time.time())
            ))

            return jsonify({"status": "success"})

        except sqlite3.IntegrityError:
            return jsonify({"status": "already"})

# =============== PARTICIPANTS ===============

@app.route("/api/participants", methods=["POST"])
def participants():
    body = request.get_json(silent=True) or {}
    user = get_user()

    if not user:
        return error("Ошибка авторизации", 401)

    giveaway_id = str(body.get("id", ""))

    with connect_db() as db:
        giveaway = db.execute(
            "SELECT owner_id FROM giveaways WHERE id=?",
            (giveaway_id,)
        ).fetchone()

        if not giveaway or giveaway["owner_id"] != user["id"]:
            return error("Нет доступа", 403)

        rows = db.execute("""
            SELECT user_id, username, first_name, joined_at
            FROM participants
            WHERE giveaway_id=?
            ORDER BY joined_at
        """, (giveaway_id,)).fetchall()

    return jsonify({
        "status": "success",
        "participants": [dict(r) for r in rows]
    })

# =============== DRAW WINNERS ===============

@app.route("/api/draw", methods=["POST"])
def draw():
    body = request.get_json(silent=True) or {}
    user = get_user()

    if not user:
        return error("Ошибка авторизации", 401)

    giveaway_id = str(body.get("id", ""))

    try:
        with connect_db() as db:
            db.execute("BEGIN IMMEDIATE")

            giveaway = db.execute(
                "SELECT * FROM giveaways WHERE id=?",
                (giveaway_id,)
            ).fetchone()

            if not giveaway or giveaway["owner_id"] != user["id"]:
                return error("Нет доступа", 403)

            if giveaway["status"] != "active":
                return error("Розыгрыш уже завершён")

            users = db.execute("""
                SELECT user_id, username, first_name
                FROM participants
                WHERE giveaway_id=?
            """, (giveaway_id,)).fetchall()

            if not users:
                return error("Нет участников")

            winners = random.SystemRandom().sample(
                list(users),
                min(giveaway["winner_count"], len(users))
            )

            now = int(time.time())

            for winner in winners:
                db.execute("""
                    INSERT INTO winners(
                        giveaway_id, user_id, username,
                        first_name, selected_at
                    )
                    VALUES (?, ?, ?, ?, ?)
                """, (
                    giveaway_id,
                    winner["user_id"],
                    winner["username"],
                    winner["first_name"],
                    now
                ))

            db.execute("""
                UPDATE giveaways
                SET status='finished'
                WHERE id=?
            """, (giveaway_id,))

        result = []

        for winner in winners:
            result.append({
                "user_id": winner["user_id"],
                "username": winner["username"],
                "first_name": winner["first_name"]
            })

            name = html.escape(
                winner["first_name"] or "Участник"
            )
            username = html.escape(winner["username"] or "")

            send_message(
                winner["user_id"],
                "🏆 <b>Поздравляем!</b>\n"
                "Вы стали победителем розыгрыша!\n"
                f"🎁 {html.escape(giveaway['prize'])}"
            )

        return jsonify({
            "status": "success",
            "winners": result
        })

    except Exception as e:
        print("DRAW ERROR:", e)
        return error("Ошибка проведения розыгрыша", 500)

# =============== BOT ===============

def run_bot():
    if not BOT_TOKEN:
        print("BOT_TOKEN is missing")
        return

    print("BOT STARTED")
    offset = None

    while True:
        try:
            params = {"timeout": 30}

            if offset is not None:
                params["offset"] = offset

            res = requests.get(
                BOT_API + "getUpdates",
                params=params,
                timeout=40
            ).json()

            if not res.get("ok"):
                time.sleep(3)
                continue

            for update in res["result"]:
                offset = update["update_id"] + 1
                message = update.get("message")

                if not message:
                    continue

                text = message.get("text", "")
                chat_id = message["chat"]["id"]

                if text.startswith("/start"):
                    keyboard = {
                        "inline_keyboard": [[{
                            "text": "🎁 Открыть AZARYAN GIVEAWAY",
                            "web_app": {"url": APP_URL}
                        }]]
                    }

                    send_message(
                        chat_id,
                        "🎉 <b>AZARYAN GIVEAWAY</b>\n\n"
                        "Создавай собственные розыгрыши совершенно бесплатно!",
                        keyboard
                    )

        except Exception as e:
            print("BOT ERROR:", e)
            time.sleep(3)

# =============== SERVER ===============

@app.route("/health")
def health():
    return jsonify({"status": "online"})

if __name__ == "__main__":
    if BOT_TOKEN:
        threading.Thread(
            target=run_bot,
            daemon=True
        ).start()

    port = int(os.environ.get("PORT", 5000))
    app.run(
        host="0.0.0.0",
        port=port,
        debug=False,
        use_reloader=False
    )
