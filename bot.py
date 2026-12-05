from telegram import Update, ReplyKeyboardMarkup, KeyboardButton
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters
)
import os

TOKEN = os.getenv("BOT_TOKEN")

games_keyboard = [
    [KeyboardButton("🔫 Standoff 2"), KeyboardButton("⭐ Brawl Stars")],
    [KeyboardButton("⚔️ Dota 2"), KeyboardButton("💣 CS2")]
]

games_menu = ReplyKeyboardMarkup(
    games_keyboard,
    resize_keyboard=True
)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🎮 GAME ARENA\n\n"
        "Добро пожаловать на игровую арену!\n\n"
        "Выбери игру, в которой хочешь участвовать:",
        reply_markup=games_menu
    )

async def menu_buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text

    games = [
        "🔫 Standoff 2",
        "⭐ Brawl Stars",
        "⚔️ Dota 2",
        "💣 CS2"
    ]

    if text in games:
        context.user_data["selected_game"] = text

        await update.message.reply_text(
            f"🎮 Ты выбрал {text}!\n\n"
            "Для участия необходимо зарегистрироваться.\n\n"
            "📧 Введи свою электронную почту:"
        )
        context.user_data["registration_step"] = "email"
    else:
        await update.message.reply_text(
            "Пожалуйста, выбери одну из четырёх игр.",
            reply_markup=games_menu
        )

app = Application.builder().token(TOKEN).build()

app.add_handler(CommandHandler("start", start))
app.add_handler(
    MessageHandler(filters.TEXT & ~filters.COMMAND, menu_buttons)
)

app.run_polling()
