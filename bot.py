from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    WebAppInfo
)
from telegram.ext import (
    Application,
    CommandHandler,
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

TOKEN = os.getenv("BOT_TOKEN")

WEB_APP_URL = "https://zotovanton76-huesos.github.io/zotik-bot2/"
DATABASE = os.getenv("DATABASE_PATH", "game_arena.db")


def init_db():
    with sqlite3.connect(DATABASE) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                email TEXT UNIQUE,
                nickname TEXT,
                password_hash TEXT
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
        from telegram import ReplyKeyboardMarkup, KeyboardButton

def app_keyboard():
    return ReplyKeyboardMarkup(
        [[KeyboardButton(
            "🎮 Открыть GAME ARENA",
            web_app=WebAppInfo(url=WEB_APP_URL)
        )]],
        resize_keyboard=True
    )
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    user = get_user(user_id)

    if user:
        await update.message.reply_text(
            f"🎮 С возвращением, {user[2]}!",
            reply_markup=app_keyboard()
        )
        return

    context.user_data.clear()
    context.user_data["registration_step"] = "email"

    await update.message.reply_text(
        "🎮 GAME ARENA\n\n"
        "Добро пожаловать!\n"
        "Для регистрации введи свою электронную почту:"
    )


async def menu_buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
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
async def menu_buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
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
        
        try:
            await update.message.delete()
        except Exception:
            pass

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
           


app = Application.builder().token(TOKEN).build()
async def web_app_data(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):
    data = json.loads(update.effective_message.web_app_data.data)
    game = data.get("game", "неизвестная игра")

    await update.message.reply_text(
        f"🎮 Ты выбрал: {game}!\n\n"
        "Скоро здесь появятся турниры!"
    )


app = Application.builder().token(TOKEN).build()
app.add_handler(CommandHandler("start", start))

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

init_db()

app.run_polling()
