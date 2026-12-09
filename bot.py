from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    WebAppInfo,
    ReplyKeyboardMarkup,
    KeyboardButton
)

from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ContextTypes,
    filters
)

import os
import sqlite3
import hashlib
import secrets
import re
import json
import aiohttp
from aiohttp import web
import threading
import hmac
import time
from urllib.parse import parse_qsl
from decimal import Decimal
import smtplib
from email.message import EmailMessage
import asyncio

TOKEN = os.getenv("BOT_TOKEN")
CRYPTO_PAY_TOKEN = os.getenv("CRYPTO_PAY_TOKEN")
CRYPTO_PAY_API = "https://pay.crypt.bot/api"
async def create_crypto_invoice(user_id, amount):
    if not CRYPTO_PAY_TOKEN:
        raise RuntimeError("Не найден CRYPTO_PAY_TOKEN")

    headers = {
        "Crypto-Pay-API-Token": CRYPTO_PAY_TOKEN
    }

    data = {
        "asset": "USDT",
        "amount": str(amount),
        "description": f"Пополнение TohaPlay, пользователь {user_id}",
        "payload": str(user_id),
        "allow_comments": False,
        "allow_anonymous": False
    }

    async with aiohttp.ClientSession() as session:
        async with session.post(
            f"{CRYPTO_PAY_API}/createInvoice",
            headers=headers,
            json=data
        ) as response:
            result = await response.json()

    if not result.get("ok"):
        raise RuntimeError("CryptoBot не создал счёт")

    return result["result"]
async def check_crypto_invoice(invoice_id):
    headers = {
        "Crypto-Pay-API-Token": CRYPTO_PAY_TOKEN
    }

    data = {
        "invoice_ids": str(invoice_id)
    }

    async with aiohttp.ClientSession() as session:
        async with session.post(
            f"{CRYPTO_PAY_API}/getInvoices",
            headers=headers,
            json=data
        ) as response:
            result = await response.json()

    if not result.get("ok"):
        return None

    invoices = result.get("result", {}).get("items", [])

    if not invoices:
        return None

    return invoices[0]
def save_payment(invoice_id, user_id, amount):
    amount_cents = int(
        (Decimal(str(amount)) * 100).quantize(Decimal("1"))
    )

    with sqlite3.connect(DATABASE) as conn:
        conn.execute(
            """
            INSERT INTO payments
            (invoice_id, user_id, amount_cents, status)
            VALUES (?, ?, ?, 'pending')
            """,
            (str(invoice_id), user_id, amount_cents)
        )
CHANNEL = "@tohAa2280"

WEB_APP_URL = "https://zotovanton76-huesos.github.io/zotik-bot2/"
DATABASE = os.getenv("DATABASE_PATH", "game_arena.db")
EMAIL_ADDRESS = os.getenv("EMAIL_ADDRESS")
EMAIL_APP_PASSWORD = os.getenv("EMAIL_APP_PASSWORD")


def send_verification_email(email, code):
    msg = EmailMessage()
    msg["Subject"] = "Код регистрации TohaPlay"
    msg["From"] = EMAIL_ADDRESS
    msg["To"] = email

    msg.set_content(
        f"""
Добро пожаловать в TohaPlay!

Твой код подтверждения: {code}

Код действует 10 минут.
Если ты не регистрировался, просто проигнорируй это письмо.
"""
    )

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as smtp:
        smtp.login(EMAIL_ADDRESS, EMAIL_APP_PASSWORD)
        smtp.send_message(msg)

def init_db():
    with sqlite3.connect(DATABASE) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                email TEXT UNIQUE,
                nickname TEXT,
                password_hash TEXT,
                balance_cents INTEGER NOT NULL DEFAULT 0
            )
        """)

        columns = {
            row[1] for row in conn.execute(
                "PRAGMA table_info(users)"
            ).fetchall()
        }

        if "balance_cents" not in columns:
            conn.execute("""
                ALTER TABLE users
                ADD COLUMN balance_cents INTEGER NOT NULL DEFAULT 0
            """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS email_verifications (
                user_id INTEGER PRIMARY KEY,
                email TEXT NOT NULL,
                code_hash TEXT NOT NULL,
                expires_at INTEGER NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                verified_at INTEGER
            )
        """)

        verification_columns = {
            row[1] for row in conn.execute(
                "PRAGMA table_info(email_verifications)"
            ).fetchall()
        }

        if "verified_at" not in verification_columns:
            conn.execute("""
                ALTER TABLE email_verifications
                ADD COLUMN verified_at INTEGER
            """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS payments (
                invoice_id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                amount_cents INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                paid_at TEXT,
                FOREIGN KEY (user_id) REFERENCES users(user_id)
            )
        """)


def get_user(user_id):
    with sqlite3.connect(DATABASE) as conn:
        return conn.execute(
            "SELECT * FROM users WHERE user_id = ?",
            (user_id,)
).fetchone()


def save_user(user_id, email, nickname, password_hash):
    try:
        with sqlite3.connect(DATABASE) as conn:
            conn.execute(
                """INSERT INTO users
                (user_id, email, nickname, password_hash)
                VALUES (?, ?, ?, ?)""",
                (user_id, email, nickname, password_hash)
            )
        return True
    except sqlite3.IntegrityError:
        return False


def app_keyboard():
    return ReplyKeyboardMarkup(
        [[KeyboardButton(
            "🎮 Открыть ZOTIK PLAY",
            web_app=WebAppInfo(url=WEB_APP_URL)
        )]],
        resize_keyboard=True
    )

def hash_password(password):
    salt = secrets.token_hex(16)
    password_hash = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode(),
        salt.encode(),
        100000
    ).hex()
    return salt + ":" + password_hash  


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🎮 ZOTIK PLAY\n\n"
        "Добро пожаловать!\n\n"
        "Чтобы продолжить, подпишись на наш Telegram-канал:",
        reply_markup=subscription_keyboard()
    )

def subscription_keyboard():
    keyboard = [
        [InlineKeyboardButton(
            "📢 ПОДПИСАТЬСЯ НА КАНАЛ",
            url="https://t.me/tohAa2280"
        )],
        [InlineKeyboardButton(
            "✅ Я ПОДПИСАЛСЯ",
            callback_data="check_subscription"
        )]
    ]
    return InlineKeyboardMarkup(keyboard)
     
async def check_subscription(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    try:
        bot_info = await context.bot.get_me()
        print("ИМЯ БОТА:", bot_info.username)
        print("КАНАЛ:", CHANNEL)
        member = await context.bot.get_chat_member(
            chat_id=CHANNEL,
            user_id=query.from_user.id
        )

        if member.status not in ("member", "administrator", "creator"):
            await query.message.reply_text(
                "❌ Ты ещё не подписался на наш канал!"
            )
            return

        user = get_user(query.from_user.id)

        if user:
            await query.message.reply_text(
                f"🎮 С возвращением, {user[2]}!",
                reply_markup=app_keyboard()
            )
        else:
            await query.message.reply_text(
                "🎮 ZOTIK PLAY\n\n"
                "Подписка подтверждена! Открой приложение для регистрации.",
                reply_markup=app_keyboard()
            )

    except Exception as e:
        print("ОШИБКА ПРОВЕРКИ ПОДПИСКИ:", repr(e))
        await query.message.reply_text(
            "Не удалось проверить подписку. Попробуй ещё раз."
        )
        
async def menu_buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return

    step = context.user_data.get("registration_step")
    message = update.message.text.strip()

    if not step:
        await update.message.reply_text(
            "Нажми /start, чтобы открыть меню."
        )
        return

    if step == "email":
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", message):
            await update.message.reply_text(
                "Неправильная почта. Попробуй ещё раз:"
            )
            return

        context.user_data["email"] = message.lower()
        context.user_data["registration_step"] = "nickname"

        await update.message.reply_text(
            "Отлично! Теперь придумай никнейм:"
        )
        return

    if step == "nickname":
        if len(message) < 3 or len(message) > 20:
            await update.message.reply_text(
                "Никнейм должен быть от 3 до 20 символов."
            )
            return

        context.user_data["nickname"] = message
        context.user_data["registration_step"] = "password"

        await update.message.reply_text(
            "Придумай пароль минимум из 8 символов:"
        )
        return 

    if step == "password":
        if len(message) < 8:
            await update.message.reply_text(
                "Пароль слишком короткий. Нужно минимум 8 символов:"
            )
            return

        email = context.user_data["email"]
        nickname = context.user_data["nickname"]
        password_hash = hash_password(message)

        saved = save_user(
            update.effective_user.id,
            email,
            nickname,
            password_hash
        )

        context.user_data.clear()

        if not saved:
            await update.message.reply_text(
                "Эта почта уже зарегистрирована. "
                "Напиши /start и попробуй другую."
            )
            return

        await update.message.reply_text(
            "✅ Регистрация завершена!\n\n"
            f"Твой никнейм: {nickname}\n\n"
            "Теперь можешь открыть GAME ARENA:",
            reply_markup=app_keyboard()
        )
        return

async def web_app_data(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):
    try:
        raw_data = update.effective_message.web_app_data.data
        data = json.loads(raw_data)

        action = data.get("action")

        if action == "top_up":
            keyboard = [
                [
                    InlineKeyboardButton("$5", callback_data="topup_5"),
                    InlineKeyboardButton("$10", callback_data="topup_10")
                ],
                [
                    InlineKeyboardButton("$25", callback_data="topup_25"),
                    InlineKeyboardButton("$50", callback_data="topup_50")
                ]
            ]

            await update.effective_message.reply_text(
                "💎 Выбери сумму пополнения TohaPlay:",
                reply_markup=InlineKeyboardMarkup(keyboard)
            )
            return

        if action == "choose_game":
            game = data.get("game", "неизвестная игра")

            await update.effective_message.reply_text(
                f"🎮 Ты выбрал: {game}!\n\n"
                "Скоро здесь появятся турниры!"
            )
            return

    except Exception as error:
        print(f"Ошибка Web App: {error}")
        await update.effective_message.reply_text(
            "Не удалось обработать запрос. Попробуй ещё раз."
        )

async def topup_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    try:
        amount = int(query.data.replace("topup_", ""))

        if amount not in (5, 10, 25, 50):
            return

        invoice = await create_crypto_invoice(
            query.from_user.id,
            amount
        )

        save_payment(
            invoice["invoice_id"],
            query.from_user.id,
            amount
        )

        keyboard = [[
            InlineKeyboardButton(
                "💎 Оплатить через CryptoBot",
                url=invoice["bot_invoice_url"]
            )
        ]]

        await query.message.reply_text(
            f"💳 Счёт на {amount} USDT создан!\n"
            "После оплаты баланс будет пополнен после проверки платежа.",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )

    except Exception as error:
        print(f"Ошибка создания счёта: {error}")
        await query.message.reply_text(
            "Не удалось создать счёт. Попробуй позже."
        )

async def start_web_server(application):
    @web.middleware
    async def cors_middleware(request, handler):
        response = await handler(request)

        origin = request.headers.get("Origin")

        if origin == "https://zotovanton76-huesos.github.io":
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Vary"] = "Origin"
            response.headers["Access-Control-Allow-Methods"] = "POST, OPTIONS"
            response.headers["Access-Control-Allow-Headers"] = "Content-Type"

        return response

    web_app = web.Application(
        middlewares=[cors_middleware]
    )
    # Гарантируем наличие таблицы подтверждения почты
    with sqlite3.connect(DATABASE) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS email_verifications (
                user_id INTEGER PRIMARY KEY,
                email TEXT NOT NULL,
                code_hash TEXT NOT NULL,
                expires_at INTEGER NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                verified_at INTEGER
            )
        """)

        columns = {
            row[1] for row in conn.execute(
                "PRAGMA table_info(email_verifications)"
            ).fetchall()
        }

        if "verified_at" not in columns:
            conn.execute("""
                ALTER TABLE email_verifications
                ADD COLUMN verified_at INTEGER
            """)

    async def health(request):
        return web.json_response({
            "status": "ok",
            "app": "TohaPlay"
        })
    async def account_status(request):
        if request.headers.get("Origin", "") != "https://zotovanton76-huesos.github.io":
            return web.json_response(
                {"error": "Доступ запрещён"},
                status=403
            )

        try:
            payload = await request.json()

            user_data = verify_telegram_init_data(
                payload.get("initData", "")
            )

            if not user_data:
                return web.json_response(
                    {"error": "Проверка Telegram не пройдена"},
                    status=401
                )

            user_id = int(user_data["id"])

            with sqlite3.connect(DATABASE) as conn:
                user = conn.execute(
                    "SELECT nickname FROM users WHERE user_id = ?",
                    (user_id,)
                ).fetchone()

            return web.json_response({
                "registered": bool(user),
                "nickname": user[0] if user else None
            })

        except Exception as error:
            print("Ошибка проверки аккаунта:", repr(error))
            return web.json_response(
                {"error": "Ошибка сервера"},
                status=500
            )

    web_app.router.add_get("/health", health)

    web_app.router.add_post(
    "/api/account-status",
    account_status 
)

    
async def send_email_code_api(request):
    try:
        payload = await request.json()

        user_data = verify_telegram_init_data(
                payload.get("initData", "")
        )

        if not user_data:
             return web.json_response(
             {"error": "Ошибка авторизации Telegram"},
             status=401
             )

             user_id = int(user_data["id"])
             email = payload.get("email", "").strip().lower()

             if "@" not in email or "." not in email:
                 return web.json_response(
                     {"error": "Введите правильный email"},
                     status=400
                 )

             with sqlite3.connect(DATABASE) as conn:
                 existing = conn.execute(
                     "SELECT user_id FROM users WHERE email = ?",
                     (email,)
                 ).fetchone()

                 if existing:
                     return web.json_response(
                         {"error": "Эта почта уже зарегистрирована"},
                         status=409
                     )
                     code = str(secrets.randbelow(900000) + 100000)
                 code_hash = hashlib.sha256(
                     code.encode()
                 ).hexdigest()

                 conn.execute("""
                     INSERT OR REPLACE INTO email_verifications
                     (user_id, email, code_hash, expires_at, attempts, verified_at)
                     VALUES (?, ?, ?, ?, 0, NULL)
                 """, (
                     user_id,
                     email,
                     code_hash,
                     int(time.time()) + 600
                 ))

             await asyncio.to_thread(
                 send_verification_email,
                 email,
                 code
             )

             return web.json_response({
                 "success": True,
                 "message": "Код отправлен на почту"
             })

             except Exception as error:
                 print("Ошибка отправки кода:", repr(error))
                 return web.json_response(
                     {"error": "Не удалось отправить код"},
                     status=500
             )
async def verify_email_code_api(request):
        try:
            payload = await request.json()

            user_data = verify_telegram_init_data(
                payload.get("initData", "")
            )

            if not user_data:
                return web.json_response(
                    {"error": "Ошибка авторизации Telegram"},
                    status=401
                )

            user_id = int(user_data["id"])
            email = payload.get("email", "").strip().lower()
            code = payload.get("code", "").strip()

            if len(code) != 6 or not code.isdigit():
                return web.json_response(
                    {"error": "Введите шестизначный код"},
                    status=400
                )

            with sqlite3.connect(DATABASE) as conn:
                row = conn.execute("""
                    SELECT email, code_hash, expires_at, attempts
                    FROM email_verifications
                    WHERE user_id = ?
                """, (user_id,)).fetchone()

                if not row:
                    return web.json_response(
                        {"error": "Сначала запросите код"},
                        status=400
                    )

                saved_email, saved_hash, expires_at, attempts = row
 if saved_email != email:
                    return web.json_response(
                        {"error": "Email не совпадает"},
                        status=400
                    )

                if int(time.time()) > expires_at:
                    return web.json_response(
                        {"error": "Срок действия кода истёк"},
                        status=400
                    )

                if attempts >= 5:
                    return web.json_response(
                        {"error": "Слишком много попыток"},
                        status=429
                    )

                entered_hash = hashlib.sha256(
                    code.encode()
                ).hexdigest()

                if not hmac.compare_digest(
                    entered_hash, saved_hash
                ):
                    conn.execute("""
                        UPDATE email_verifications
                        SET attempts = attempts + 1
                        WHERE user_id = ?
                    """, (user_id,))

                    return web.json_response(
                        {"error": "Неверный код"},
                        status=400
                    )

                conn.execute("""
                    UPDATE email_verifications
                    SET verified_at = ?
                    WHERE user_id = ?
                """, (int(time.time()), user_id))

            return web.json_response({
                "success": True,
                "message": "Email подтверждён"
            })

        except Exception as error:
            print("Ошибка проверки кода:", repr(error))
            return web.json_response(
                {"error": "Ошибка сервера"},
                status=500
            )
async def register_account_api(request):
        try:
            if request.headers.get("Origin", "") != "https://zotovanton76-huesos.github.io":
                return web.json_response(
                    {"error": "Доступ запрещён"},
                    status=403
                )

            payload = await request.json()

            user_data = verify_telegram_init_data(
                payload.get("initData", "")
            )

            if not user_data:
                return web.json_response(
                    {"error": "Ошибка авторизации Telegram"},
                    status=401
                )

            user_id = int(user_data["id"])
            email = payload.get("email", "").strip().lower()
            nickname = payload.get("nickname", "").strip()
            password = payload.get("password", "")

            if len(nickname) < 3 or len(nickname) > 20:
                return web.json_response(
                    {"error": "Никнейм должен быть от 3 до 20 символов"},
                    status=400
                )

            if len(password) < 8 or len(password) > 128:
                return web.json_response(
                    {"error": "Пароль должен быть от 8 до 128 символов"},
                    status=400
                )
                with sqlite3.connect(DATABASE) as conn:
                user = conn.execute(
                    "SELECT user_id FROM users WHERE user_id = ?",
                    (user_id,)
                ).fetchone()

                if user:
                    return web.json_response(
                        {"error": "Аккаунт уже зарегистрирован"},
                        status=409
                    )

                verification = conn.execute("""
                    SELECT email, expires_at, verified_at
                    FROM email_verifications
                    WHERE user_id = ?
                """, (user_id,)).fetchone()

                if not verification:
                    return web.json_response(
                        {"error": "Сначала подтверди почту"},
                        status=400
                    )

                saved_email, expires_at, verified_at = verification

                if (
                    saved_email != email
                    or not verified_at
                    or int(time.time()) > expires_at
                ):
                    return web.json_response(
                        {"error": "Подтверждение почты недействительно"},
                        status=400
                    )
                    password_hash = hash_password(password)

            saved = save_user(
                user_id,
                email,
                nickname,
                password_hash
            )

            if not saved:
                return web.json_response(
                    {"error": "Эта почта уже используется"},
                    status=409
                )

            with sqlite3.connect(DATABASE) as conn:
                conn.execute(
                    "DELETE FROM email_verifications WHERE user_id = ?",
                    (user_id,)
                )

            return web.json_response({
                "success": True,
                "message": "Регистрация завершена",
                "nickname": nickname
            })

        except Exception as error:
            print("Ошибка регистрации:", repr(error))
            return web.json_response(
                {"error": "Ошибка сервера"},
                status=500
            )
    async def create_invoice_api(request):
        origin = request.headers.get("Origin", "")

        if origin != "https://zotovanton76-huesos.github.io":
            return web.json_response(
                {"error": "Доступ запрещён"},
                status=403
            )

        try:
            payload = await request.json()

            user_data = verify_telegram_init_data(
                payload.get("initData", "")
            )

            if not user_data:
                return web.json_response(
                    {"error": "Проверка Telegram не пройдена"},
                    status=401
                )
            user_id = int(user_data["id"])

            amount = Decimal(str(payload.get("amount", "")))

            if not amount.is_finite() or amount < 1 or amount > 500:
                return web.json_response(
                    {"error": "Сумма должна быть от 1 до 500 USDT"},
                    status=400
                )

            if amount.as_tuple().exponent < -2:
                return web.json_response(
                    {"error": "Максимум два знака после запятой"},
                    status=400
                )
            with sqlite3.connect(DATABASE) as conn:
                user = conn.execute(
                    "SELECT user_id FROM users WHERE user_id = ?",
                    (user_id,)
                ).fetchone()

            if not user:
                return web.json_response(
                    {"error": "Сначала зарегистрируйся"},
                    status=403
                )

            invoice = await create_crypto_invoice(user_id, amount)
            save_payment(
                invoice["invoice_id"],
                user_id,
                amount
            )

            return web.json_response({
                "ok": True,
                "invoice_url": invoice["bot_invoice_url"],
                "invoice_id": invoice["invoice_id"]
            })
        except Exception as error:
            print("Ошибка создания счёта:", error)
            return web.json_response(
                {"error": "Не удалось создать счёт"},
                status=500
            )
    async def invoice_options(request):
        return web.Response(
            status=204,
            headers={
                "Access-Control-Allow-Origin":
                    "https://zotovanton76-huesos.github.io",
                "Access-Control-Allow-Methods": "POST, OPTIONS",
                "Access-Control-Allow-Headers": "Content-Type"
           }
       )
    web_app.router.add_post(
        "/api/create-invoice",
        create_invoice_api
    )

    web_app.router.add_options(
         "/api/create-invoice",
         invoice_options
    )  
    web_app.router.add_post(
        "/api/send-email-code",
        send_email_code_api
    )

    web_app.router.add_options(
        "/api/send-email-code",
        invoice_options
    )

    web_app.router.add_post(
        "/api/verify-email-code",
        verify_email_code_api
    )

    web_app.router.add_options(
        "/api/verify-email-code",
        invoice_options
    )

                
                

    runner = web.AppRunner(web_app)
    await runner.setup()

    port = int(os.getenv("PORT", "8080"))

    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()

    application.bot_data["web_runner"] = runner
    print(f"TohaPlay API запущен на порту {port}")

def verify_telegram_init_data(init_data):
    if not init_data or not TOKEN:
        print("Telegram initData check: missing data", bool(init_data), bool(TOKEN))
        return None

    try:
        data = dict(parse_qsl(init_data))
        print("INITDATA LENGTH:", len(init_data))
        print("INITDATA FIELDS:", sorted(data.keys()))
        print("HASH PRESENT:", bool(data.get("hash")))
        print("AUTH DATE:", data.get("auth_date"))
        received_hash = data.pop("hash", None)

        if not received_hash:
            print("INITDATA ERROR: HASH MISSING")
            return None

        auth_date = int(data.get("auth_date", "0"))

        if time.time() - auth_date > 86400:
            return None

        data_check_string = "\n".join(
            f"{key}={value}"
            for key, value in sorted(data.items())
        )

        secret_key = hmac.new(
          b"WebAppData",
          TOKEN.encode(),
          hashlib.sha256
        ).digest()

        calculated_hash = hmac.new(
            secret_key,
            data_check_string.encode(),
            hashlib.sha256
        ).hexdigest()

        if not hmac.compare_digest(
            calculated_hash,
            received_hash
        ):
            print("INITDATA ERROR: HASH MISMATCH")
            print("Полученные поля:", sorted(data.keys()))
            return None

        user_data = json.loads(data["user"])
        return user_data

    except Exception as error:
        print("Ошибка проверки Telegram:", repr(error))
        return None

async def stop_web_server(application):
    runner = application.bot_data.get("web_runner")

    if runner:
        await runner.cleanup()


def main():
    if not TOKEN:
        raise RuntimeError("Не найден BOT_TOKEN")

    init_db()

    app = Application.builder().token(TOKEN).build()
    app.post_init = start_web_server
    app.post_shutdown = stop_web_server


    app.add_handler(CommandHandler("start", start))
    app.add_handler(
        CallbackQueryHandler(
            topup_callback,
            pattern=r"^topup_(5|10|25|50)$"
        )
    )
 
    app.add_handler(
        CallbackQueryHandler(
            check_subscription,
            pattern="^check_subscription$"
        )
    )

    app.add_handler(
        MessageHandler(
            filters.StatusUpdate.WEB_APP_DATA,
            web_app_data
        )
    )

    app.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND,
            menu_buttons
        )
    )

    app.run_polling()


if __name__ == "__main__":
    main()
