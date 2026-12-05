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

keyboard = [
    [KeyboardButton("👤 Профиль"), KeyboardButton("📊 Статистика")],
    [KeyboardButton("🏆 Победы"), KeyboardButton("❌ Поражения")],
    [KeyboardButton("💰 Выиграно денег")],
    [KeyboardButton("🎮 Записаться на турнир")]
]

menu = ReplyKeyboardMarkup(
    keyboard,
    resize_keyboard=True
)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Привет! Я Zotik 👋\nДобро пожаловать!\n\nВыбери нужный раздел:",
        reply_markup=menu
    )

async def menu_buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Этот раздел мы скоро настроим! 🔧",
        reply_markup=menu
    )

app = Application.builder().token(TOKEN).build()

app.add_handler(CommandHandler("start", start))
app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, menu_buttons))

app.run_polling()
