"""Toha PLAY Telegram bot + Mini App backend.
Python 3.11+. Requirements: python-telegram-bot>=21,<23, aiohttp>=3.9
Secrets/configuration are read from environment variables (Railway Variables).
"""
from __future__ import annotations
import os, re, json, time, hmac, hashlib, secrets, sqlite3, asyncio, logging, base64
from email.message import EmailMessage
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qsl

import aiohttp
from aiohttp import web
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("zotik-play")
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
CRYPTO_PAY_TOKEN = os.getenv("CRYPTO_PAY_TOKEN", "").strip()
EMAIL_ADDRESS = os.getenv("EMAIL_ADDRESS", "").strip()
EMAIL_APP_PASSWORD = os.getenv("EMAIL_APP_PASSWORD", "").strip()
CHANNEL = os.getenv("REQUIRED_CHANNEL", "@tohAa2280").strip()
CHANNEL_URL = os.getenv("CHANNEL_URL", "https://t.me/tohAa2280").strip()
WEBAPP_URL = os.getenv("WEBAPP_URL", "https://zotovanton76-huesos.github.io/zotik-bot2/").strip()
DB_PATH = os.getenv("DATABASE_PATH", "game_arena.db")
PORT = int(os.getenv("PORT", "8080"))
ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()}
BOT_USERNAME = os.getenv("BOT_USERNAME", "")
INIT_DATA_MAX_AGE = int(os.getenv("INIT_DATA_MAX_AGE", "86400"))
READY_SECONDS = 180
CRYPTO_API = os.getenv("CRYPTO_PAY_API", "https://pay.crypt.bot/api")

if not BOT_TOKEN:
    log.warning("BOT_TOKEN is empty; Telegram polling cannot start until configured.")


def now_ts() -> int: return int(time.time())
def connect() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA journal_mode=WAL")
    return c

@contextmanager
def db():
    c = connect()
    try:
        yield c
        c.commit()
    except Exception:
        c.rollback(); raise
    finally: c.close()

def columns(c, table: str) -> set[str]:
    return {r[1] for r in c.execute(f"PRAGMA table_info({table})").fetchall()}

def init_db():
    with db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS users(
            user_id INTEGER PRIMARY KEY, email TEXT, nickname TEXT, password_hash TEXT,
            balance_cents INTEGER NOT NULL DEFAULT 0, wins INTEGER NOT NULL DEFAULT 0,
            losses INTEGER NOT NULL DEFAULT 0, earned_cents INTEGER NOT NULL DEFAULT 0,
            created_at INTEGER NOT NULL DEFAULT 0, email_verified INTEGER NOT NULL DEFAULT 0)""")
        # Safe additive migrations: never drop/recreate existing user or wallet data.
        ucols = columns(c, "users")
        additions = {
            "email": "TEXT", "nickname": "TEXT", "password_hash": "TEXT",
            "balance_cents": "INTEGER NOT NULL DEFAULT 0", "wins": "INTEGER NOT NULL DEFAULT 0",
            "losses": "INTEGER NOT NULL DEFAULT 0", "earned_cents": "INTEGER NOT NULL DEFAULT 0",
            "created_at": "INTEGER NOT NULL DEFAULT 0", "email_verified": "INTEGER NOT NULL DEFAULT 0"
        }
        for name, typ in additions.items():
            if name not in ucols: c.execute(f"ALTER TABLE users ADD COLUMN {name} {typ}")
        c.execute("CREATE TABLE IF NOT EXISTS email_verifications(user_id INTEGER PRIMARY KEY,email TEXT NOT NULL,code_hash TEXT NOT NULL,expires_at INTEGER NOT NULL,attempts INTEGER NOT NULL DEFAULT 0,created_at INTEGER NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS payments(id INTEGER PRIMARY KEY AUTOINCREMENT,user_id INTEGER NOT NULL,invoice_id TEXT UNIQUE NOT NULL,amount_cents INTEGER NOT NULL,asset TEXT NOT NULL DEFAULT 'USDT',status TEXT NOT NULL DEFAULT 'pending',created_at INTEGER NOT NULL,paid_at INTEGER)")
        c.execute("CREATE TABLE IF NOT EXISTS tournaments(id INTEGER PRIMARY KEY AUTOINCREMENT,creator_id INTEGER NOT NULL,title TEXT NOT NULL,game TEXT NOT NULL,mode TEXT NOT NULL,entry_fee_cents INTEGER NOT NULL DEFAULT 0,capacity INTEGER NOT NULL,format TEXT NOT NULL DEFAULT 'single',rules TEXT DEFAULT '',starts_at TEXT DEFAULT '',status TEXT NOT NULL DEFAULT 'open',room_id TEXT DEFAULT '',room_code TEXT DEFAULT '',created_at INTEGER NOT NULL,ready_deadline INTEGER)")
        c.execute("CREATE TABLE IF NOT EXISTS tournament_players(id INTEGER PRIMARY KEY AUTOINCREMENT,tournament_id INTEGER NOT NULL,user_id INTEGER NOT NULL,paid_cents INTEGER NOT NULL DEFAULT 0,status TEXT NOT NULL DEFAULT 'joined',ready_at INTEGER,joined_at INTEGER NOT NULL,UNIQUE(tournament_id,user_id),FOREIGN KEY(tournament_id) REFERENCES tournaments(id))")
        c.execute("CREATE TABLE IF NOT EXISTS matches(id INTEGER PRIMARY KEY AUTOINCREMENT,tournament_id INTEGER,user_id INTEGER,opponent_id INTEGER,game TEXT,mode TEXT,result TEXT,evidence TEXT,status TEXT DEFAULT 'pending',created_at INTEGER)")
        c.execute("CREATE TABLE IF NOT EXISTS wallet_ledger(id INTEGER PRIMARY KEY AUTOINCREMENT,user_id INTEGER NOT NULL,amount_cents INTEGER NOT NULL,kind TEXT NOT NULL,reference TEXT,created_at INTEGER NOT NULL)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_players_tournament ON tournament_players(tournament_id,status)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_payments_user ON payments(user_id,created_at)")


def verify_init_data(init_data: str) -> dict[str, Any]:
    if not init_data or not BOT_TOKEN: raise ValueError("Не удалось подтвердить Telegram")
    pairs = dict(parse_qsl(init_data, keep_blank_values=True))
    received = pairs.pop("hash", None)
    if not received: raise ValueError("Некорректные данные Telegram")
    auth_date = int(pairs.get("auth_date", "0"))
    if auth_date <= 0 or now_ts() - auth_date > INIT_DATA_MAX_AGE or auth_date > now_ts() + 60:
        raise ValueError("Сессия Telegram устарела. Перезапустите приложение")
    data_check = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret_key = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret_key, data_check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received): raise ValueError("Ошибка проверки Telegram")
    user = json.loads(pairs.get("user", "{}"))
    uid = int(user.get("id", 0))
    if not uid: raise ValueError("Пользователь Telegram не найден")
    return {"user_id": uid, "telegram_user": user}
@web.middleware
async def cors_middleware(request, handler):
    if request.method == "OPTIONS": response = web.Response(status=204)
    else:
        try: response = await handler(request)
        except web.HTTPException as e: response = web.Response(status=e.status, text=e.text)
        except Exception:
            log.exception("API error")
            response = web.json_response({"ok": False, "error": "Внутренняя ошибка сервера"}, status=500)
    response.headers["Access-Control-Allow-Origin"] = os.getenv("CORS_ORIGIN", "*")
    response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    response.headers["Vary"] = "Origin"
    return response

async def body(request):
    try: data = await request.json()
    except Exception: raise web.HTTPBadRequest(text="Ожидается JSON")
    if not isinstance(data, dict): raise web.HTTPBadRequest(text="Некорректный запрос")
    return data

def auth(data):
    try: return verify_init_data(str(data.get("initData", "")))
    except Exception as e: raise web.HTTPUnauthorized(text=str(e))

def user_row(uid):
    with db() as c: return c.execute("SELECT * FROM users WHERE user_id=?", (uid,)).fetchone()

def password_digest(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 240000).hex()
    return f"pbkdf2_sha256${salt}${digest}"

def code_digest(uid: int, email: str, code: str) -> str:
    return hashlib.sha256(f"{uid}:{email.lower()}:{code}".encode()).hexdigest()


async def send_email(to_email: str, code: str):
    from email.message import EmailMessage
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build

    if not EMAIL_ADDRESS:
        raise RuntimeError("EMAIL_ADDRESS не настроен в Railway Variables")

    token_b64 = os.environ.get("GMAIL_TOKEN_B64")
    credentials_b64 = os.environ.get("GMAIL_CREDENTIALS_B64")

    if not token_b64 or not credentials_b64:
        raise RuntimeError("Не настроены GMAIL_TOKEN_B64 или GMAIL_CREDENTIALS_B64")

    SCOPES = ["https://www.googleapis.com/auth/gmail.send"]

    def _send():
        token_info = json.loads(base64.b64decode(token_b64).decode("utf-8"))
        client_info = json.loads(base64.b64decode(credentials_b64).decode("utf-8"))

        client = client_info.get("installed") or client_info.get("web")
        if not client:
            raise RuntimeError("Неверный формат GMAIL_CREDENTIALS_B64")

        token_info.setdefault("client_id", client["client_id"])
        token_info.setdefault("client_secret", client["client_secret"])
        token_info.setdefault("token_uri", client.get("token_uri", "https://oauth2.googleapis.com/token"))

        creds = Credentials.from_authorized_user_info(token_info, SCOPES)

        if creds.expired and creds.refresh_token:
            creds.refresh(Request())

        msg = EmailMessage()
        msg["Subject"] = "Код подтверждения TohaPlay"
        msg["From"] = EMAIL_ADDRESS
        msg["To"] = to_email
        msg.set_content(
            f"Ваш код подтверждения TohaPlay: {code}\n"
            "Код действует 10 минут. Если вы не запрашивали код, проигнорируйте письмо."
        )

        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("utf-8")

        service = build("gmail", "v1", credentials=creds, cache_discovery=False)
        service.users().messages().send(
            userId="me",
            body={"raw": raw}
        ).execute()

    await asyncio.to_thread(_send)


async def api_health(request): return web.json_response({"ok": True, "service": "zotik-play"})
async def api_account_status(request):
    d = await body(request); a = auth(d); row = user_row(a["user_id"])
    registered = bool(row and row["email_verified"] and row["nickname"] and row["password_hash"])
    return web.json_response({"ok": True, "registered": registered, "is_registered": registered,
        "user": ({"id": a["user_id"], "email": row["email"], "nickname": row["nickname"]} if row else None)})

async def api_send_email_code(request):
    d = await body(request); uid = auth(d)["user_id"]
    email = str(d.get("email", "")).strip().lower()
    if len(email) > 254 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email): raise web.HTTPBadRequest(text="Введите корректный Email")
    with db() as c:
        existing = c.execute("SELECT user_id FROM users WHERE lower(email)=? AND user_id<>? AND email_verified=1", (email, uid)).fetchone()
        if existing: raise web.HTTPConflict(text="Этот Email уже используется")
    code = f"{secrets.randbelow(1000000):06d}"
    try:
        await send_email(email, code)
    except Exception:
        log.exception("ОШИБКА ОТПРАВКИ EMAIL")
        raise web.HTTPInternalServerError(
            text="Не удалось отправить письмо. Проверьте настройки Email."
        )
    with db() as c:
        c.execute("INSERT INTO email_verifications(user_id,email,code_hash,expires_at,attempts,created_at) VALUES(?,?,?,?,0,?) ON CONFLICT(user_id) DO UPDATE SET email=excluded.email,code_hash=excluded.code_hash,expires_at=excluded.expires_at,attempts=0,created_at=excluded.created_at", (uid,email,code_digest(uid,email,code),now_ts()+600,now_ts()))
        c.execute("INSERT OR IGNORE INTO users(user_id,created_at) VALUES(?,?)", (uid,now_ts()))
    return web.json_response({"ok": True, "message": "Код отправлен на Email"})

async def api_verify_email_code(request):
    d = await body(request); uid = auth(d)["user_id"]; email = str(d.get("email", "")).strip().lower(); code = str(d.get("code", "")).strip()
    with db() as c:
        row = c.execute("SELECT * FROM email_verifications WHERE user_id=?", (uid,)).fetchone()
        if not row or row["email"] != email: raise web.HTTPBadRequest(text="Сначала запросите код для этого Email")
        if row["expires_at"] < now_ts(): raise web.HTTPBadRequest(text="Код истёк. Запросите новый")
        if row["attempts"] >= 5: raise web.HTTPTooManyRequests(text="Слишком много попыток. Запросите новый код")
        if not hmac.compare_digest(row["code_hash"], code_digest(uid,email,code)):
            c.execute("UPDATE email_verifications SET attempts=attempts+1 WHERE user_id=?", (uid,))
            raise web.HTTPBadRequest(text="Неверный код")
        c.execute("UPDATE users SET email=?,email_verified=1 WHERE user_id=?", (email,uid))
        c.execute("DELETE FROM email_verifications WHERE user_id=?", (uid,))
    return web.json_response({"ok": True, "verified": True})

async def api_register(request):
    d = await body(request); uid = auth(d)["user_id"]
    email = str(d.get("email", "")).strip().lower(); nickname = str(d.get("nickname", "")).strip(); password = str(d.get("password", ""))
    if not 3 <= len(nickname) <= 20 or not re.fullmatch(r"[\wА-Яа-яЁё-]+", nickname): raise web.HTTPBadRequest(text="Никнейм: 3–20 символов, буквы, цифры, _ или -")
    if not 8 <= len(password) <= 128: raise web.HTTPBadRequest(text="Пароль должен содержать от 8 до 128 символов")
    with db() as c:
        row = c.execute("SELECT email,email_verified FROM users WHERE user_id=?", (uid,)).fetchone()
        if not row or not row["email_verified"] or row["email"] != email: raise web.HTTPForbidden(text="Сначала подтвердите Email")
        if c.execute("SELECT 1 FROM users WHERE lower(nickname)=? AND user_id<>?", (nickname.lower(),uid)).fetchone(): raise web.HTTPConflict(text="Этот никнейм уже занят")
        c.execute("UPDATE users SET nickname=?,password_hash=? WHERE user_id=?", (nickname,password_digest(password),uid))
    return web.json_response({"ok": True, "registered": True, "user": {"id":uid,"email":email,"nickname":nickname}})

async def api_balance(request):
    d = await body(request); uid = auth(d)["user_id"]
    with db() as c:
        r = c.execute("SELECT balance_cents,wins,losses,earned_cents,nickname,email FROM users WHERE user_id=?", (uid,)).fetchone()
        if not r: return web.json_response({"ok":True,"balance":0,"balance_cents":0,"wins":0,"losses":0,"earned":0})
        return web.json_response({"ok":True,"balance":r["balance_cents"]/100,"balance_cents":r["balance_cents"],"wins":r["wins"],"losses":r["losses"],"earned":r["earned_cents"]/100,"earned_cents":r["earned_cents"],"nickname":r["nickname"],"email":r["email"]})
async def api_create_invoice(request):
    d = await body(request); uid = auth(d)["user_id"]
    try: amount = float(d.get("amount", 0))
    except Exception: raise web.HTTPBadRequest(text="Некорректная сумма")
    if not 1 <= amount <= 500: raise web.HTTPBadRequest(text="Сумма пополнения должна быть от 1 до 500 USDT")
    cents = round(amount*100); payload = json.dumps({"uid":uid,"nonce":secrets.token_hex(8)})
    result = await crypto_request("createInvoice", {"asset":"USDT","amount":f"{cents/100:.2f}","description":"Пополнение баланса Toha PLAY","payload":payload,"allow_comments":False,"allow_anonymous":False})
    invoice_id = str(result["invoice_id"])
    with db() as c: c.execute("INSERT INTO payments(user_id,invoice_id,amount_cents,asset,status,created_at) VALUES(?,?,?,'USDT','pending',?)", (uid,invoice_id,cents,now_ts()))
    return web.json_response({"ok":True,"invoice_url":result.get("bot_invoice_url") or result.get("pay_url"),"invoice_id":invoice_id})

async def api_check_invoice(request):
    d = await body(request); uid = auth(d)["user_id"]; invoice_id = str(d.get("invoice_id", ""))
    with db() as c: payment = c.execute("SELECT * FROM payments WHERE invoice_id=? AND user_id=?", (invoice_id,uid)).fetchone()
    if not payment: raise web.HTTPNotFound(text="Счёт не найден")
    if payment["status"] != "paid":
        remote = await crypto_request("getInvoices", {"invoice_ids":invoice_id})
        items = remote.get("items", []) if isinstance(remote,dict) else []
        inv = next((x for x in items if str(x.get("invoice_id")) == invoice_id), None)
        if inv and inv.get("status") == "paid":
            try: payload = json.loads(inv.get("payload", "{}"))
            except Exception: payload = {}
            remote_amount = round(float(inv.get("amount", 0))*100)
            if int(payload.get("uid", -1)) != uid or inv.get("asset") != "USDT" or remote_amount != payment["amount_cents"]:
                raise web.HTTPForbidden(text="Не удалось подтвердить параметры платежа")
            with db() as c:
                changed = c.execute("UPDATE payments SET status='paid',paid_at=? WHERE invoice_id=? AND user_id=? AND status='pending'", (now_ts(),invoice_id,uid)).rowcount
                if changed == 1:
                    c.execute("UPDATE users SET balance_cents=balance_cents+? WHERE user_id=?", (payment["amount_cents"],uid))
                    c.execute("INSERT INTO wallet_ledger(user_id,amount_cents,kind,reference,created_at) VALUES(?,?,'deposit',?,?)", (uid,payment["amount_cents"],invoice_id,now_ts()))
    with db() as c:
        p = c.execute("SELECT status FROM payments WHERE invoice_id=?", (invoice_id,)).fetchone()
        u = c.execute("SELECT balance_cents FROM users WHERE user_id=?", (uid,)).fetchone()
    return web.json_response({"ok":True,"status":p["status"],"paid":p["status"]=="paid","balance_cents":u["balance_cents"] if u else 0,"balance":(u["balance_cents"]/100 if u else 0)})

async def api_payment_history(request):
    d = await body(request)
    uid = auth(d)["user_id"]

    with db() as c:
        rows = c.execute(
            """
            SELECT
                invoice_id,
                amount_cents,
                asset,
                status,
                created_at,
                paid_at
            FROM payments
            WHERE user_id = ?
            ORDER BY created_at DESC
            LIMIT 50
            """,
            (uid,)
        ).fetchall()

    payments = []
    for row in rows:
        payments.append({
            "invoice_id": row["invoice_id"],
            "amount_cents": row["amount_cents"],
            "amount": row["amount_cents"] / 100,
            "asset": row["asset"],
            "status": row["status"],
            "created_at": row["created_at"],
            "paid_at": row["paid_at"]
        })

    return web.json_response({
        "ok": True,
        "payments": payments
    })

async def api_tournament_list(request):
    with db() as c:
        rows=c.execute("SELECT t.*, (SELECT COUNT(*) FROM tournament_players p WHERE p.tournament_id=t.id AND p.status IN ('joined','ready')) AS players FROM tournaments t WHERE t.status IN ('open','full','ready_check','started') ORDER BY t.created_at DESC LIMIT 100").fetchall()
    return web.json_response({"ok":True,"tournaments":[dict(x) for x in rows]})

async def api_tournament_create(request):
    d=await body(request); uid=auth(d)["user_id"]
    title=str(d.get("title","Турнир")).strip()[:70]; game=str(d.get("game",""))[:30]; mode=str(d.get("mode",""))[:40]
    try: fee=round(float(d.get("entry_fee",0))*100); capacity=int(d.get("capacity",2))
    except Exception: raise web.HTTPBadRequest(text="Проверьте взнос и количество мест")
    if not game or not mode or not 2<=capacity<=256 or not 0<=fee<=100000: raise web.HTTPBadRequest(text="Некорректные параметры турнира")
    fmt=str(d.get("format","single"))[:30]; rules=str(d.get("rules",""))[:2000]; starts=str(d.get("starts_at",""))[:80]
    with db() as c:
        cur=c.execute("INSERT INTO tournaments(creator_id,title,game,mode,entry_fee_cents,capacity,format,rules,starts_at,status,created_at) VALUES(?,?,?,?,?,?,?,?,?,'open',?)",(uid,title,game,mode,fee,capacity,fmt,rules,starts,now_ts()))
        tid=cur.lastrowid
    return web.json_response({"ok":True,"tournament_id":tid})

async def api_tournament_join(request):
    d=await body(request); uid=auth(d)["user_id"]
    try: tid=int(d.get("tournament_id"))
    except Exception: raise web.HTTPBadRequest(text="Некорректный турнир")
    with db() as c:
        t=c.execute("SELECT * FROM tournaments WHERE id=?",(tid,)).fetchone()
        if not t or t["status"]!='open': raise web.HTTPConflict(text="Запись в этот турнир закрыта")
        if c.execute("SELECT 1 FROM tournament_players WHERE tournament_id=? AND user_id=?",(tid,uid)).fetchone(): raise web.HTTPConflict(text="Вы уже записаны")
        count=c.execute("SELECT COUNT(*) FROM tournament_players WHERE tournament_id=? AND status IN ('joined','ready')",(tid,)).fetchone()[0]
        if count>=t["capacity"]: raise web.HTTPConflict(text="Свободных мест нет")
        u=c.execute("SELECT balance_cents FROM users WHERE user_id=?",(uid,)).fetchone()
        if not u: raise web.HTTPForbidden(text="Сначала зарегистрируйтесь")
        fee=t["entry_fee_cents"]
        if u["balance_cents"]<fee: raise web.HTTPPaymentRequired(text="Недостаточно средств на балансе")
        if fee:
            changed=c.execute("UPDATE users SET balance_cents=balance_cents-? WHERE user_id=? AND balance_cents>=?",(fee,uid,fee)).rowcount
            if changed!=1: raise web.HTTPPaymentRequired(text="Недостаточно средств на балансе")
            c.execute("INSERT INTO wallet_ledger(user_id,amount_cents,kind,reference,created_at) VALUES(?,?,'tournament_entry',?,?)",(uid,-fee,str(tid),now_ts()))
        c.execute("INSERT INTO tournament_players(tournament_id,user_id,paid_cents,status,joined_at) VALUES(?,?,?,'joined',?)",(tid,uid,fee,now_ts()))
        count+=1
        if count==t["capacity"]:
            deadline=now_ts()+READY_SECONDS
            c.execute("UPDATE tournaments SET status='ready_check',ready_deadline=? WHERE id=?",(deadline,tid))
            asyncio.create_task(ready_timeout(tid, deadline))
            asyncio.create_task(notify_tournament_ready(tid))
    return web.json_response({"ok":True,"joined":True,"ready_check":count==t["capacity"]})
async def notify_tournament_ready(tid):
    if not APP: return
    with db() as c:
        t=c.execute("SELECT title FROM tournaments WHERE id=?",(tid,)).fetchone()
        ps=c.execute("SELECT user_id FROM tournament_players WHERE tournament_id=? AND status='joined'",(tid,)).fetchall()
    for p in ps:
        try: await APP.bot.send_message(p["user_id"],f"Турнир «{t['title']}» заполнен! Подтвердите готовность в течение 3 минут.",reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("ГОТОВ",callback_data=f"ready:{tid}")]]))
        except Exception: log.exception("Cannot notify player %s",p["user_id"])

async def ready_timeout(tid, deadline):
    await asyncio.sleep(max(0,deadline-now_ts()))
    with db() as c:
        t=c.execute("SELECT status,ready_deadline FROM tournaments WHERE id=?",(tid,)).fetchone()
        if not t or t["status"]!='ready_check' or t["ready_deadline"]!=deadline: return
        missed=c.execute("SELECT user_id,paid_cents FROM tournament_players WHERE tournament_id=? AND status='joined'",(tid,)).fetchall()
        for p in missed:
            if p["paid_cents"]:
                c.execute("UPDATE users SET balance_cents=balance_cents+? WHERE user_id=?",(p["paid_cents"],p["user_id"]))
                c.execute("INSERT INTO wallet_ledger(user_id,amount_cents,kind,reference,created_at) VALUES(?,?,'tournament_refund',?,?)",(p["user_id"],p["paid_cents"],str(tid),now_ts()))
            c.execute("UPDATE tournament_players SET status='removed' WHERE tournament_id=? AND user_id=?",(tid,p["user_id"]))
        ready=c.execute("SELECT COUNT(*) FROM tournament_players WHERE tournament_id=? AND status='ready'",(tid,)).fetchone()[0]
        c.execute("UPDATE tournaments SET status='open',ready_deadline=NULL WHERE id=?",(tid,))
    if APP:
        for p in missed:
            try: await APP.bot.send_message(p["user_id"],"Вы не подтвердили готовность. Место освобождено, взнос возвращён на баланс.")
            except Exception: pass
        with db() as c: active=c.execute("SELECT user_id FROM tournament_players WHERE tournament_id=? AND status='ready'",(tid,)).fetchall()
        for p in active:
            try: await APP.bot.send_message(p["user_id"],"Проверка готовности завершена. Организатор может повторно заполнить свободные места.")
            except Exception: pass
async def api_tournament_ready(request):
    d=await body(request); uid=auth(d)["user_id"]
    try: tid=int(d.get("tournament_id"))
    except Exception: raise web.HTTPBadRequest(text="Некорректный турнир")
    with db() as c:
        t=c.execute("SELECT status FROM tournaments WHERE id=?",(tid,)).fetchone()
        if not t or t["status"]!='ready_check': raise web.HTTPConflict(text="Сейчас подтверждение не требуется")
        changed=c.execute("UPDATE tournament_players SET status='ready',ready_at=? WHERE tournament_id=? AND user_id=? AND status='joined'",(now_ts(),tid,uid)).rowcount
        if changed!=1: raise web.HTTPConflict(text="Вы уже подтвердили готовность или не участвуете")
        count=c.execute("SELECT COUNT(*) FROM tournament_players WHERE tournament_id=? AND status='ready'",(tid,)).fetchone()[0]
        total=c.execute("SELECT COUNT(*) FROM tournament_players WHERE tournament_id=? AND status IN ('joined','ready')",(tid,)).fetchone()[0]
        if count==total and total>0: c.execute("UPDATE tournaments SET status='full' WHERE id=?",(tid,))
    return web.json_response({"ok":True,"ready":True,"ready_count":count,"participant_count":total})

async def api_tournament_room(request):
    d=await body(request); uid=auth(d)["user_id"]
    try: tid=int(d.get("tournament_id"))
    except Exception: raise web.HTTPBadRequest(text="Некорректный турнир")
    with db() as c:
        t=c.execute("SELECT * FROM tournaments WHERE id=?",(tid,)).fetchone()
        if not t or (uid!=t["creator_id"] and uid not in ADMIN_IDS): raise web.HTTPForbidden(text="Только организатор может добавить комнату")
        if t["status"] not in ('full','started'): raise web.HTTPConflict(text="Сначала все участники должны подтвердить готовность")
        room_id=str(d.get("room_id",""))[:100]; room_code=str(d.get("room_code",""))[:100]
        if not room_id and not room_code: raise web.HTTPBadRequest(text="Укажите ID или код комнаты")
        c.execute("UPDATE tournaments SET room_id=?,room_code=?,status='started' WHERE id=?",(room_id,room_code,tid))
        players=c.execute("SELECT user_id FROM tournament_players WHERE tournament_id=? AND status='ready'",(tid,)).fetchall()
    if APP:
        for p in players:
            try: await APP.bot.send_message(p["user_id"],f"Комната турнира готова!\nID: {room_id or '—'}\nКод: {room_code or '—'}")
            except Exception: pass
    return web.json_response({"ok":True,"started":True})
async def api_tournament_result(request):
    d=await body(request); uid=auth(d)["user_id"]
    try: tid=int(d.get("tournament_id")); winner=int(d.get("winner_id"))
    except Exception: raise web.HTTPBadRequest(text="Некорректные данные результата")
    evidence=str(d.get("evidence",""))[:1000]
    with db() as c:
        t=c.execute("SELECT * FROM tournaments WHERE id=?",(tid,)).fetchone()
        if not t or (uid!=t["creator_id"] and uid not in ADMIN_IDS): raise web.HTTPForbidden(text="Нет прав")
        if t["status"]!='started': raise web.HTTPConflict(text="Турнир ещё не начался")
        c.execute("INSERT INTO matches(tournament_id,user_id,game,mode,result,evidence,status,created_at) VALUES(?,?,?,?,?,?,'pending',?)",(tid,winner,t["game"],t["mode"],"win",evidence,now_ts()))
    return web.json_response({"ok":True,"message":"Результат отправлен на проверку администратору"})
async def api_admin_result(request):
    d=await body(request); uid=auth(d)["user_id"]
    if uid not in ADMIN_IDS: raise web.HTTPForbidden(text="Нет доступа")
    try: match_id=int(d.get("match_id")); winner=int(d.get("winner_id")); loser=int(d.get("loser_id"))
    except Exception: raise web.HTTPBadRequest(text="Некорректные данные")
    with db() as c:
        m=c.execute("SELECT * FROM matches WHERE id=? AND status='pending'",(match_id,)).fetchone()
        if not m: raise web.HTTPNotFound(text="Заявка не найдена")
        c.execute("UPDATE users SET wins=wins+1,earned_cents=earned_cents+0 WHERE user_id=?",(winner,))
        c.execute("UPDATE users SET losses=losses+1 WHERE user_id=?",(loser,))
        c.execute("UPDATE matches SET status='approved' WHERE id=?",(match_id,))
    return web.json_response({"ok":True})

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

APP: Application | None = None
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
        await update.message.reply_text("Добро пожаловать в Toha PLAY!\nСначала подпишитесь на наш Telegram-канал, затем нажмите «Я подписался».",reply_markup=InlineKeyboardMarkup(kb)); return
    await update.message.reply_text("Добро пожаловать в Toha PLAY! Откройте игровую платформу:",reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Открыть Toha PLAY",web_app=WebAppInfo(url=WEBAPP_URL))]]))
async def callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q=update.callback_query; await q.answer()
    if q.data=="check_sub":
        try:
            m=await context.bot.get_chat_member(CHANNEL,q.from_user.id)
            ok=m.status in ("member","administrator","creator")
        except Exception: ok=False
        if ok: await q.edit_message_text("Подписка подтверждена! Откройте приложение:",reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Открыть Toha PLAY",web_app=WebAppInfo(url=WEBAPP_URL))]]))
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

    if not BOT_TOKEN:
        raise RuntimeError("Добавьте BOT_TOKEN в Railway Variables")

    application = (
        Application.builder()
        .token(BOT_TOKEN)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )

    application.add_handler(CommandHandler("start", start_cmd))
    application.add_handler(CallbackQueryHandler(callback_handler))

    log.info("TohaPlay starting")

    await application.initialize()
    await application.start()

    # Запускаем веб-сервер для Mini App
    await start_web_server(application)

    await application.updater.start_polling(
        drop_pending_updates=False
    )

    try:
        while True:
            await asyncio.sleep(3600)
    finally:
        await application.updater.stop()
        await stop_web_server(application)
        await application.stop()
        await application.shutdown()


if __name__ == "__main__":
    asyncio.run(main())

