app=request.app['telegram_app']; await notify_ready(app,tid); asyncio.create_task(ready_timeout(app,tid,deadline))
            return web.json_response({'success':True,'players':count,'max_players':t['max_players'],'ready_check':count==t['max_players']})
        if path=='/api/tournament-room':
            tid=int(payload.get('tournament_id',0)); room_id=str(payload.get('room_id','')).strip()[:100]; room_code=str(payload.get('room_code','')).strip()[:100]
            with db() as c:
                t=c.execute('SELECT * FROM tournaments WHERE id=?',(tid,)).fetchone()
                if not t or t['creator_id']!=user_id: return web.json_response({'error':'Только организатор может добавить данные комнаты'},status=403)
                if not room_id or not room_code: return web.json_response({'error':'Заполни ID матча и код комнаты'},status=400)
                c.execute('UPDATE tournaments SET room_id=?,room_code=? WHERE id=?',(room_id,room_code,tid))
                ready=c.execute('SELECT COUNT(*) n FROM tournament_players WHERE tournament_id=? AND status="ready"',(tid,)).fetchone()['n']
                total=c.execute('SELECT COUNT(*) n FROM tournament_players WHERE tournament_id=? AND status IN ("joined","ready")',(tid,)).fetchone()['n']
                ids=[r['user_id'] for r in c.execute('SELECT user_id FROM tournament_players WHERE tournament_id=? AND status="ready"',(tid,)).fetchall()]
                if total==t['max_players'] and ready==total and t['status'] in ('ready_for_room','ready_check'):
                    c.execute("UPDATE tournaments SET status='in_progress' WHERE id=?",(tid,))
            if total==t['max_players'] and ready==total:
                for uid in ids:
                    try: await request.app['telegram_app'].bot.send_message(uid,f'🎮 Все готовы!\nТурнир: {t["title"]}\nID матча: {room_id}\nКод комнаты: {room_code}')
                    except Exception: pass
            return web.json_response({'success':True,'sent':bool(total==t['max_players'] and ready==total)})
        if path=='/api/tournament-mine':
            with db() as c:
                rows=c.execute('SELECT t.*,p.status player_status FROM tournaments t LEFT JOIN tournament_players p ON t.id=p.tournament_id AND p.user_id=? WHERE p.user_id=? OR t.creator_id=? ORDER BY t.created_at DESC',(user_id,user_id,user_id)).fetchall()
                result=[]
                for t in rows:
                    n=c.execute("SELECT COUNT(*) n FROM tournament_players WHERE tournament_id=? AND status IN ('joined','ready')",(t['id'],)).fetchone()['n']
                    d=public_tournament(t,n); d['player_status']=t['player_status'] or ('organizer' if t['creator_id']==user_id else ''); d['is_creator']=t['creator_id']==user_id; result.append(d)
            return web.json_response({'tournaments':result})
        return web.json_response({'error':'Неизвестный API маршрут'},status=404)
    except web.HTTPException as e:
        return web.json_response({'error':e.text or 'Ошибка доступа'},status=e.status)
    except Exception as e:
        print('API error',request.path,repr(e))
        return web.json_response({'error':'Внутренняя ошибка сервера'},status=500)

async def ready_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q=update.callback_query
    try:
        _,tid_s=q.data.split(':',1); tid=int(tid_s); uid=q.from_user.id
        with db() as c:
            t=c.execute('SELECT * FROM tournaments WHERE id=?',(tid,)).fetchone()
            p=c.execute('SELECT status FROM tournament_players WHERE tournament_id=? AND user_id=?',(tid,uid)).fetchone()
            if not t or t['status']!='ready_check' or not p or p['status']!='joined':
                await q.answer('Подтверждение уже закрыто',show_alert=True); return
            c.execute("UPDATE tournament_players SET status='ready',ready_at=? WHERE tournament_id=? AND user_id=?",(int(time.time()),tid,uid))
        await q.answer('Готовность подтверждена!')
        await maybe_finish_ready(context.application,tid)
    except Exception as e:
        print('ready callback',repr(e)); await q.answer('Не удалось подтвердить',show_alert=True)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    kb=InlineKeyboardMarkup([[InlineKeyboardButton('📢 ПОДПИСАТЬСЯ НА КАНАЛ',url='https://t.me/tohAa2280')],[InlineKeyboardButton('✅ Я ПОДПИСАЛСЯ',callback_data='check_subscription')]])
    await update.message.reply_text('🎮 ZOTIK PLAY\n\nПодпишись на наш Telegram-канал, затем нажми «Я подписался».',reply_markup=kb)

async def check_subscription(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q=update.callback_query; await q.answer()
    try:
        member=await context.bot.get_chat_member(CHANNEL,q.from_user.id)
        if member.status not in ('member','administrator','creator'):
            await q.message.reply_text('❌ Сначала подпишись на канал.'); return
        kb=ReplyKeyboardMarkup([[KeyboardButton('🎮 Открыть ZOTIK PLAY',web_app=WebAppInfo(url=WEB_APP_URL))]],resize_keyboard=True)
        await q.message.reply_text('✅ Подписка подтверждена! Открывай приложение.',reply_markup=kb)
    except Exception as e:
        print('subscription check',repr(e)); await q.message.reply_text('Не удалось проверить подписку. Проверь, что бот добавлен администратором канала.')

async def health(request): return web.json_response({'status':'ok','app':'ZOTIK PLAY'})
async def options(request):
    return web.Response(status=204,headers={'Access-Control-Allow-Origin':ALLOWED_ORIGIN,'Access-Control-Allow-Methods':'GET, POST, OPTIONS','Access-Control-Allow-Headers':'Content-Type','Access-Control-Max-Age':'86400'})

async def start_web_server(application):
    @web.middleware
    async def cors(request,handler):
        if request.method=='OPTIONS': return await options(request)
        response=await handler(request)
        origin=request.headers.get('Origin')
        if origin==ALLOWED_ORIGIN:
            response.headers['Access-Control-Allow-Origin']=origin; response.headers['Vary']='Origin'
        return response
    webapp=web.Application(middlewares=[cors],client_max_size=1024*1024)
    webapp['telegram_app']=application
    webapp.router.add_get('/health',health)
    for path in ['/api/account-status','/api/send-email-code','/api/verify-email-code','/api/register','/api/balance','/api/create-invoice','/api/payment-status','/api/tournaments','/api/tournament-create','/api/tournament-join','/api/tournament-room','/api/tournament-mine']:
        webapp.router.add_post(path,api_handler)
        webapp.router.add_options(path,options)
    runner=web.AppRunner(webapp); await runner.setup(); site=web.TCPSite(runner,'0.0.0.0',int(os.getenv('PORT','8080'))); await site.start()
    application.bot_data['web_runner']=runner; print('ZOTIK PLAY API started')

async def stop_web_server(application):
    runner=application.bot_data.get('web_runner')
    if runner: await runner.cleanup()

def main():
    if not TOKEN: raise RuntimeError('Не задан BOT_TOKEN')
    init_db(); app=Application.builder().token(TOKEN).build(); app.post_init=start_web_server; app.post_shutdown=stop_web_server
    app.add_handler(CommandHandler('start',start)); app.add_handler(CallbackQueryHandler(check_subscription,pattern='^check_subscription$')); app.add_handler(CallbackQueryHandler(ready_callback,pattern=r'^ready:\d+$'))
    app.run_polling()

if __name__=='__main__': main()
