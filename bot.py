from __future__ import annotations
import asyncio
from telegram.ext import (

    Application,
    CommandHandler,
    CallbackQueryHandler,
    ContextTypes,
)
async def api_admin_users(request):
    d=await body(request); uid=auth(d)["user_id"]
    if uid not in ADMIN_IDS: raise web.HTTPForbidden(text="Нет доступа")
    with db() as c: rows=c.execute("SELECT user_id,email,nickname,balance_cents,wins,losses,earned_cents,created_at FROM users ORDER BY created_at DESC LIMIT 200").fetchall()
    return web.json_response({"ok":True,"users":[dict(r) for r in rows]})

async def api_admin_adjust_balance(request):
    d=await body(request); uid=auth(d)["user_id"]
    if uid not in ADMIN_IDS: raise web.HTTPForbidden(text="Нет доступа")
    try: target=int(d.get("user_id")); cents=round(float(d.get("amount",0))*100)
    except Exception: raise web.HTTPBadRequest(text="Некорректная сумма")
    if cents==0 or abs(cents)>10000000: raise web.HTTPBadRequest(text="Недопустимая сумма")
    with db() as c:
        if cents<0:
            changed=c.execute("UPDATE users SET balance_cents=balance_cents+? WHERE user_id=? AND balance_cents>=?",(cents,target,-cents)).rowcount
        else: changed=c.execute("UPDATE users SET balance_cents=balance_cents+? WHERE user_id=?",(cents,target)).rowcount
        if changed!=1: raise web.HTTPBadRequest(text="Пользователь не найден или недостаточно средств")
        c.execute("INSERT INTO wallet_ledger(user_id,amount_cents,kind,reference,created_at) VALUES(?,?,'admin_adjustment',?,?)",(target,cents,str(uid),now_ts()))
    return web.json_response({"ok":True})

async def api_profile(request):
    d=await body(request); uid=auth(d)["user_id"]
    with db() as c:
        u=c.execute("SELECT user_id,email,nickname,balance_cents,wins,losses,earned_cents,created_at FROM users WHERE user_id=?",(uid,)).fetchone()
        if not u: raise web.HTTPNotFound(text="Профиль не найден")
    return web.json_response({"ok":True,"profile":dict(u)})

async def create_web_app():
    app=web.Application(middlewares=[cors_middleware],client_max_size=1024*1024)
    routes={
      "GET /health":api_health,
      "POST /api/account-status":api_account_status,
      "POST /api/send-email-code":api_send_email_code,
      "POST /api/verify-email-code":api_verify_email_code,
      "POST /api/register":api_register,
      "POST /api/balance":api_balance,
      "POST /api/profile":api_profile,
      "POST /api/create-invoice":api_create_invoice,
      "POST /api/check-invoice":api_check_invoice,
      "POST /api/payment-history":api_payment_history,
      "GET /api/tournaments":api_tournament_list,
      "POST /api/tournaments":api_tournament_create,
      "POST /api/tournament-join":api_tournament_join,
      "POST /api/tournament-ready":api_tournament_ready,
      "POST /api/tournament-room":api_tournament_room,
      "POST /api/tournament-result":api_tournament_result,
      "POST /api/admin/result":api_admin_result,
      "POST /api/admin/users":api_admin_users,
      "POST /api/admin/balance":api_admin_adjust_balance,
    }
    for route, handler in routes.items():
        method,path=route.split(" "); app.router.add_route(method,path,handler)
    return app

APP = None
async def start_web_server(application: Application):
    app=await create_web_app(); runner=web.AppRunner(app); await runner.setup()
    site=web.TCPSite(runner,"0.0.0.0",PORT); await site.start()
    application.bot_data["web_runner"]=runner
    log.info("Web API listening on port %s",PORT)
async def stop_web_server(application: Application):
    runner=application.bot_data.get("web_runner")
    if runner: await runner.cleanup()

async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid=update.effective_user.id
    try:
        member=await context.bot.get_chat_member(CHANNEL,uid)
        subscribed=member.status in ("member","administrator","creator")
    except Exception:
        subscribed=False
    if not subscribed:
        kb=[[InlineKeyboardButton("Подписаться на канал",url=CHANNEL_URL)],[InlineKeyboardButton("Я подписался",callback_data="check_sub")]]
        await update.message.reply_text("Добро пожаловать в ZOTIK PLAY!\nСначала подпишитесь на наш Telegram-канал, затем нажмите «Я подписался».",reply_markup=InlineKeyboardMarkup(kb)); return
    await update.message.reply_text("Добро пожаловать в ZOTIK PLAY! Откройте игровую платформу:",reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Открыть ZOTIK PLAY",web_app=WebAppInfo(url=WEBAPP_URL))]]))

async def callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q=update.callback_query; await q.answer()
    if q.data=="check_sub":
        try:
            m=await context.bot.get_chat_member(CHANNEL,q.from_user.id)
            ok=m.status in ("member","administrator","creator")
        except Exception: ok=False
        if ok: await q.edit_message_text("Подписка подтверждена! Откройте приложение:",reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Открыть ZOTIK PLAY",web_app=WebAppInfo(url=WEBAPP_URL))]]))
        else: await q.answer("Подписка пока не найдена. Подпишитесь и попробуйте снова.",show_alert=True)
    elif q.data.startswith("ready:"):
        try:
            tid=int(q.data.split(":",1)[1]); uid=q.from_user.id
            with db() as c:
                t=c.execute("SELECT status FROM tournaments WHERE id=?",(tid,)).fetchone()
                if not t or t["status"]!='ready_check': raise ValueError("Время подтверждения завершено")
                changed=c.execute("UPDATE tournament_players SET status='ready',ready_at=? WHERE tournament_id=? AND user_id=? AND status='joined'",(now_ts(),tid,uid)).rowcount
                if changed!=1: raise ValueError("Вы уже подтвердили готовность или не участвуете")
                count=c.execute("SELECT COUNT(*) FROM tournament_players WHERE tournament_id=? AND status='ready'",(tid,)).fetchone()[0]
                total=c.execute("SELECT COUNT(*) FROM tournament_players WHERE tournament_id=? AND status IN ('joined','ready')",(tid,)).fetchone()[0]
                if count==total and total>0: c.execute("UPDATE tournaments SET status='full' WHERE id=?",(tid,))
            await q.edit_message_text("Готовность подтверждена! Ждите данные комнаты от организатора.")
        except Exception as e: await q.answer(str(e),show_alert=True)

async def post_init(application: Application):
    global APP; APP=application
    await start_web_server(application)
async def post_shutdown(application: Application):
    await stop_web_server(application)

async def main():
    init_db()
    if not BOT_TOKEN: raise RuntimeError("Добавьте BOT_TOKEN в Railway Variables")
    application=Application.builder().token(BOT_TOKEN).post_init(post_init).post_shutdown(post_shutdown).build()
    application.add_handler(CommandHandler("start",start_cmd))
    application.add_handler(CallbackQueryHandler(callback_handler))
    log.info("ZOTIK PLAY starting")
    await application.initialize(); await application.start(); await application.updater.start_polling(drop_pending_updates=False)
    try:
        while True: await asyncio.sleep(3600)
    finally:
        await application.updater.stop(); await application.stop(); await application.shutdown()

if __name__ == "__main__":
    asyncio.run(main())
