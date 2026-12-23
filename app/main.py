import asyncio, re, secrets, os, uuid, mimetypes, base64, hmac, json, time, threading, ipaddress
from types import SimpleNamespace
from datetime import datetime, timezone, timedelta
from fastapi import FastAPI, Depends, HTTPException, Header, UploadFile, File, Form, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sqlalchemy import desc, text, func, inspect, and_, or_
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from .db import Base, engine, get_db, SessionLocal
from .models import User, Team, TgAccount, Customer, Assignment, Message, Tag, AuditLog, ReadState, PresenceSession, EmployeeAlertConfig, EmployeeAlertState, InboxNotification, AttendanceBotConfig, EmployeeTelegramIdentity, EmployeeBreakState, EmployeeAttendanceEvent, AttendanceIngestReceipt, TelegramLoginChallenge, MessageUserHide, EmployeeIPRule, CustomerUserState, UpgradeContactConfig
from .security import hash_password, verify_password, create_token, decode_token, create_2fa_challenge, encrypt_session, decrypt_session
from .config import settings
from . import telegram_service as tg
import pyotp, qrcode
from io import BytesIO
from zoneinfo import ZoneInfo
from urllib.parse import urlsplit

Base.metadata.create_all(bind=engine)

# Additive compatibility repair for per-employee chat workspace state.
# Older migration attempts may have created this table before all state columns
# were present; create_all() does not add columns to an existing table.
def ensure_customer_user_state_columns():
    inspector = inspect(engine)
    if 'customer_user_states' not in inspector.get_table_names():
        Base.metadata.create_all(bind=engine)
        inspector = inspect(engine)
    columns = {col['name'] for col in inspector.get_columns('customer_user_states')}
    dialect = engine.dialect.name
    timestamp_type = 'TIMESTAMP WITH TIME ZONE' if dialect == 'postgresql' else 'DATETIME'
    updated_at_type = f'{timestamp_type} DEFAULT CURRENT_TIMESTAMP' if dialect == 'postgresql' else 'DATETIME'
    additions = {
        'is_archived': 'BOOLEAN NOT NULL DEFAULT FALSE',
        'is_pinned': 'BOOLEAN NOT NULL DEFAULT FALSE',
        'manual_unread': 'BOOLEAN NOT NULL DEFAULT FALSE',
        'updated_at': updated_at_type,
    }
    with engine.begin() as conn:
        for name, sql_type in additions.items():
            if name not in columns:
                conn.exec_driver_sql(f'ALTER TABLE customer_user_states ADD COLUMN {name} {sql_type}')
        if 'updated_at' in columns or 'updated_at' in additions:
            conn.exec_driver_sql('UPDATE customer_user_states SET updated_at = CURRENT_TIMESTAMP WHERE updated_at IS NULL')

ensure_customer_user_state_columns()

# Telegram display names and generated browser session identifiers are not safely
# bounded at 120 characters. Older PostgreSQL tables keep their original VARCHAR
# width after create_all(), so widen the dynamic text columns in-place. This is
# additive and preserves every existing row and Telegram Session.
def widen_dynamic_text_columns():
    if engine.dialect.name != 'postgresql':
        return
    with engine.begin() as conn:
        for table, column in (
            ('telegram_accounts', 'label'),
            ('customers', 'alias'),
            ('messages', 'sender_label'),
            ('presence_sessions', 'session_key'),
        ):
            conn.exec_driver_sql(f'ALTER TABLE {table} ALTER COLUMN {column} TYPE TEXT')

widen_dynamic_text_columns()

# Add media recovery metadata to existing Railway PostgreSQL/SQLite databases.
# create_all() does not alter an already-created messages table.
def ensure_message_media_columns():
    with engine.begin() as conn:
        columns = {col['name'] for col in inspect(conn).get_columns('messages')}
        if 'media_type' not in columns:
            conn.execute(text("ALTER TABLE messages ADD COLUMN media_type VARCHAR(20) NOT NULL DEFAULT ''"))
        if 'media_pending' not in columns:
            conn.execute(text("ALTER TABLE messages ADD COLUMN media_pending BOOLEAN NOT NULL DEFAULT FALSE"))

ensure_message_media_columns()

# Telegram recipient read receipts are additive; existing message history is preserved.
def ensure_message_read_receipt_column():
    with engine.begin() as conn:
        columns = {col['name'] for col in inspect(conn).get_columns('messages')}
        if 'read_by_recipient' not in columns:
            conn.exec_driver_sql("ALTER TABLE messages ADD COLUMN read_by_recipient BOOLEAN NOT NULL DEFAULT FALSE")


ensure_message_read_receipt_column()

# Additive message pin state and stable manual ordering for the chat workspace.
def ensure_message_pin_columns():
    with engine.begin() as conn:
        columns = {col['name'] for col in inspect(conn).get_columns('messages')}
        if 'is_pinned' not in columns:
            conn.exec_driver_sql('ALTER TABLE messages ADD COLUMN is_pinned BOOLEAN NOT NULL DEFAULT FALSE')
        if 'pin_order' not in columns:
            conn.exec_driver_sql('ALTER TABLE messages ADD COLUMN pin_order INTEGER NOT NULL DEFAULT 0')
        conn.exec_driver_sql('CREATE INDEX IF NOT EXISTS ix_messages_is_pinned ON messages (is_pinned)')

ensure_message_pin_columns()

# Durable per-customer history state: a first-open import is recorded in PostgreSQL
# so browser clicks, worker restarts and Railway redeploys never re-import history.
def ensure_customer_history_columns():
    with engine.begin() as conn:
        columns = {col['name'] for col in inspect(conn).get_columns('customers')}
        dialect = engine.dialect.name
        timestamp_type = 'TIMESTAMP WITH TIME ZONE' if dialect == 'postgresql' else 'DATETIME'
        additions = {
            'history_sync_state': "VARCHAR(20) NOT NULL DEFAULT 'pending'",
            'history_sync_started_at': timestamp_type,
            'history_sync_completed_at': timestamp_type,
            'history_sync_error': "TEXT NOT NULL DEFAULT ''",
            'history_sync_message_count': 'INTEGER NOT NULL DEFAULT 0',
            'history_sync_attempts': 'INTEGER NOT NULL DEFAULT 0',
        }
        for name, sql_type in additions.items():
            if name not in columns:
                conn.exec_driver_sql(f'ALTER TABLE customers ADD COLUMN {name} {sql_type}')
        conn.exec_driver_sql("CREATE INDEX IF NOT EXISTS ix_customers_history_sync_state ON customers (history_sync_state)")
        # Existing messages are preserved. Their customers remain pending for one
        # final deduplicated full import; after that the durable completed flag
        # prevents any later click/redeploy from re-importing the history.

ensure_customer_history_columns()

# Link each connected Telegram personal account to the employee responsible for it.
# Nullable to preserve all existing Telegram account records during upgrade.
def ensure_telegram_owner_column():
    with engine.begin() as conn:
        columns = {col['name'] for col in inspect(conn).get_columns('telegram_accounts')}
        if 'assigned_user_id' not in columns:
            conn.execute(text("ALTER TABLE telegram_accounts ADD COLUMN assigned_user_id INTEGER"))
        try:
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_telegram_accounts_assigned_user_id ON telegram_accounts (assigned_user_id)"))
        except Exception:
            pass

ensure_telegram_owner_column()

# Repair additive Telegram account columns on older Railway databases. SQLAlchemy
# create_all() creates missing tables but does not add columns to existing tables.
def ensure_telegram_account_columns():
    dialect = engine.dialect.name
    timestamp_type = 'TIMESTAMP WITH TIME ZONE' if dialect == 'postgresql' else 'DATETIME'
    additions = {
        'label': "VARCHAR(120) NOT NULL DEFAULT 'Telegram'",
        'phone_masked': "VARCHAR(40) NOT NULL DEFAULT ''",
        'session_ciphertext': "TEXT NOT NULL DEFAULT ''",
        'status': "VARCHAR(30) NOT NULL DEFAULT 'connected'",
        'assigned_user_id': 'INTEGER',
        'created_at': f'{timestamp_type}',
    }
    with engine.begin() as conn:
        columns = {col['name'] for col in inspect(conn).get_columns('telegram_accounts')}
        for name, sql_type in additions.items():
            if name not in columns:
                conn.exec_driver_sql(f'ALTER TABLE telegram_accounts ADD COLUMN {name} {sql_type}')
        conn.exec_driver_sql(
            "CREATE INDEX IF NOT EXISTS ix_telegram_accounts_assigned_user_id "
            "ON telegram_accounts (assigned_user_id)"
        )

ensure_telegram_account_columns()

# Composite indexes used by the 50-seat inbox/presence workload. These are additive
# and idempotent; they do not alter or delete existing records.
with engine.begin() as conn:
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_messages_customer_sent_id ON messages (customer_id, sent_at DESC, id DESC)"))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_assignments_user_active_customer ON assignments (user_id, active, customer_id)"))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_presence_user_last_seen ON presence_sessions (user_id, last_seen DESC)"))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_notifications_user_read_id ON inbox_notifications (user_id, is_read, id)"))

# Fine-grained delegated-admin permissions. Superadmins always bypass this matrix.
ADMIN_PERMISSION_KEYS = {
    'users.create_employee', 'users.create_admin', 'users.manage_status',
    'users.delete', 'users.reset_password', 'users.manage_team', 'users.manage_2fa',
    'teams.manage', 'telegram.connect', 'telegram.sync', 'customers.assign',
    'stats.view',
}
LEGACY_ADMIN_PERMISSIONS = sorted(ADMIN_PERMISSION_KEYS)

def user_permissions(user):
    if user.role == 'superadmin':
        return sorted(ADMIN_PERMISSION_KEYS)
    try:
        value = json.loads(user.permissions or '[]')
        return sorted({p for p in value if p in ADMIN_PERMISSION_KEYS}) if isinstance(value, list) else []
    except Exception:
        return []

def require_permission(actor, permission):
    if actor.role == 'superadmin':
        return
    if actor.role != 'admin' or (permission != 'stats.view' and permission not in user_permissions(actor)):
        raise HTTPException(403, f'Missing administrator permission: {permission}')

def require_any_permission(actor, *permissions):
    if actor.role == 'superadmin':
        return
    allowed=set(user_permissions(actor))
    if actor.role != 'admin' or not (('stats.view' in permissions) or (allowed & set(permissions))):
        raise HTTPException(403, 'Missing administrator permission: ' + ' or '.join(permissions))


def _quota_count(db, model, creator_id):
    return db.query(model).filter(model.created_by_user_id == creator_id).count()

def _aware_utc(value):
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)

def _add_calendar_months(value, months):
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    import calendar
    day = min(value.day, calendar.monthrange(year, month)[1])
    return value.replace(year=year, month=month, day=day)

def _admin_expiry_from_input(validity, exact_value):
    now_utc = datetime.now(timezone.utc)
    if exact_value:
        try:
            parsed = datetime.fromisoformat(str(exact_value).replace('Z', '+00:00'))
            parsed = _aware_utc(parsed)
        except Exception:
            raise HTTPException(400, '管理员到期时间格式无效。')
        if parsed <= now_utc:
            raise HTTPException(400, '管理员到期时间必须晚于当前时间。')
        return parsed
    durations = {'10s': timedelta(seconds=10), '1d': timedelta(days=1), '7d': timedelta(days=7)}
    months = {'1m':1, '3m':3, '6m':6, '1y':12}
    if validity not in (*durations.keys(), *months.keys()):
        raise HTTPException(400, '请选择有效的管理员登录期限。')
    return _add_calendar_months(now_utc, months[validity]) if validity in months else now_utc + durations[validity]

def _expire_admin_if_due(db, user):
    if not user or user.role != 'admin' or not user.expires_at:
        return False
    if _aware_utc(user.expires_at) > datetime.now(timezone.utc):
        return False
    user.active = False
    user.expired_locked = True
    for session in db.query(PresenceSession).filter_by(user_id=user.id, is_active=True).all():
        session.is_active = False
        session.logout_at = datetime.now(timezone.utc)
    return True

def require_plan_feature(actor, feature):
    if actor.role == 'admin' and (actor.plan_tier or 'PROFESSIONAL').upper() == 'STARTER':
        raise HTTPException(403, f'XWALLET_PLAN_UPGRADE:{feature}:STARTER')

def _enforce_admin_quota(db, actor, kind):
    if actor.role == 'superadmin':
        return
    limits = {
        'telegram': (int(actor.telegram_account_limit or 0), TgAccount),
        'employee': (int(actor.employee_account_limit or 0), User),
        'admin': (int(actor.admin_account_limit or 0), User),
    }
    limit, model = limits[kind]
    if kind == 'admin' and limit == 0:  # zero means explicitly unlimited for child-admin creation
        return
    query = db.query(model).filter(model.created_by_user_id == actor.id)
    if kind == 'employee':
        query = query.filter(User.role.in_(['employee','chatting','finding','online_service']))
    elif kind == 'admin':
        query = query.filter(User.role == 'admin')
    count = query.count()
    if limit <= 0 or count >= limit:
        raise HTTPException(403, f'XWALLET_QUOTA:{kind}:{count}:{limit}')

# Backward-compatible migration: add stable public six-digit account IDs without
# changing the internal primary keys used by assignments and foreign keys.
with engine.begin() as conn:
    columns = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(users)").fetchall()} if engine.dialect.name == "sqlite" else {row[0] for row in conn.exec_driver_sql("SELECT column_name FROM information_schema.columns WHERE table_name='users'").fetchall()}
    if "public_id" not in columns:
        conn.exec_driver_sql("ALTER TABLE users ADD COLUMN public_id VARCHAR(6)")
    if "totp_secret" not in columns:
        conn.exec_driver_sql("ALTER TABLE users ADD COLUMN totp_secret VARCHAR(64)")
    if "totp_enabled" not in columns:
        conn.exec_driver_sql("ALTER TABLE users ADD COLUMN totp_enabled BOOLEAN NOT NULL DEFAULT FALSE")
    # TOTP Fernet ciphertext is about 140 characters; VARCHAR(64) is too short.
    if engine.dialect.name == 'postgresql':
        conn.exec_driver_sql("ALTER TABLE users ALTER COLUMN totp_secret TYPE VARCHAR(255)")
    conn.exec_driver_sql("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_public_id ON users (public_id)")
    if "created_by_user_id" not in columns:
        conn.exec_driver_sql("ALTER TABLE users ADD COLUMN created_by_user_id INTEGER")
    if "permissions" not in columns:
        conn.exec_driver_sql("ALTER TABLE users ADD COLUMN permissions TEXT NOT NULL DEFAULT '[]'")
        # Preserve the existing behavior of already-created delegated admins.
        conn.exec_driver_sql("UPDATE users SET permissions = '" + json.dumps(LEGACY_ADMIN_PERMISSIONS) + "' WHERE role = 'admin'")
    for quota_column, legacy_default in (("telegram_account_limit", 5), ("employee_account_limit", 5), ("admin_account_limit", 1)):
        if quota_column not in columns:
            conn.exec_driver_sql(f"ALTER TABLE users ADD COLUMN {quota_column} INTEGER NOT NULL DEFAULT 0")
            conn.exec_driver_sql(f"UPDATE users SET {quota_column} = {legacy_default} WHERE role = 'admin'")
    # Additive administrator subscription metadata migration.
    if engine.dialect.name == 'sqlite':
        user_cols_now = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(users)").fetchall()}
    else:
        user_cols_now = {row[0] for row in conn.exec_driver_sql("SELECT column_name FROM information_schema.columns WHERE table_name='users'").fetchall()}
    if 'plan_tier' not in user_cols_now:
        conn.exec_driver_sql("ALTER TABLE users ADD COLUMN plan_tier VARCHAR(20) NOT NULL DEFAULT 'PROFESSIONAL'")
    if 'expires_at' not in user_cols_now:
        conn.exec_driver_sql("ALTER TABLE users ADD COLUMN expires_at TIMESTAMP WITH TIME ZONE NULL" if engine.dialect.name == 'postgresql' else "ALTER TABLE users ADD COLUMN expires_at DATETIME NULL")
    if 'expired_locked' not in user_cols_now:
        conn.exec_driver_sql("ALTER TABLE users ADD COLUMN expired_locked BOOLEAN NOT NULL DEFAULT FALSE")
    conn.exec_driver_sql("CREATE INDEX IF NOT EXISTS ix_users_expires_at ON users (expires_at)")
    telegram_columns = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(telegram_accounts)").fetchall()} if engine.dialect.name == "sqlite" else {row[0] for row in conn.exec_driver_sql("SELECT column_name FROM information_schema.columns WHERE table_name='telegram_accounts'").fetchall()}
    if "created_by_user_id" not in telegram_columns:
        conn.exec_driver_sql("ALTER TABLE telegram_accounts ADD COLUMN created_by_user_id INTEGER")
    customer_columns = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(customers)").fetchall()} if engine.dialect.name == "sqlite" else {row[0] for row in conn.exec_driver_sql("SELECT column_name FROM information_schema.columns WHERE table_name='customers'").fetchall()}
    if "avatar_path" not in customer_columns:
        conn.exec_driver_sql("ALTER TABLE customers ADD COLUMN avatar_path VARCHAR(500) NOT NULL DEFAULT ''")
    if "dialog_folder" not in customer_columns:
        conn.exec_driver_sql("ALTER TABLE customers ADD COLUMN dialog_folder INTEGER NOT NULL DEFAULT 0")
    if "is_saved_messages" not in customer_columns:
        conn.exec_driver_sql("ALTER TABLE customers ADD COLUMN is_saved_messages BOOLEAN NOT NULL DEFAULT FALSE")

    # Additive migration for older PostgreSQL deployments. create_all() does not
    # add columns to an existing table, so this must run before presence queries.
    presence_columns = (
        {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(presence_sessions)").fetchall()}
        if engine.dialect.name == "sqlite"
        else {row[0] for row in conn.exec_driver_sql(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = 'presence_sessions'"
        ).fetchall()}
    )
    if "channel" not in presence_columns:
        conn.exec_driver_sql(
            "ALTER TABLE presence_sessions "
            "ADD COLUMN channel VARCHAR(40) NOT NULL DEFAULT 'Telegram'"
        )

    message_columns = (
        {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(messages)").fetchall()}
        if engine.dialect.name == 'sqlite'
        else {row[0] for row in conn.exec_driver_sql(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = 'messages'"
        ).fetchall()}
    )
    if 'transcript' not in message_columns:
        conn.exec_driver_sql("ALTER TABLE messages ADD COLUMN transcript TEXT NOT NULL DEFAULT ''")

def make_public_user_id(db):
    for _ in range(200):
        candidate = str(secrets.randbelow(900000) + 100000)
        if not db.query(User).filter_by(public_id=candidate).first():
            return candidate
    raise RuntimeError("Could not allocate a unique six-digit public user ID")

with SessionLocal() as _migration_db:
    for _user in _migration_db.query(User).filter(User.public_id.is_(None)).all():
        _user.public_id = make_public_user_id(_migration_db)
    _migration_db.commit()

app = FastAPI(title='X-Wallet Chat Management', version='7.8.7')
# Telegram profile requests are deliberately throttled. Loading 20+ account
# profiles at once can saturate Telegram clients and make Railway stop responding.
_TELEGRAM_PROFILE_SEMAPHORE = asyncio.Semaphore(2)
_TELEGRAM_PROFILE_LOCKS: dict[int, asyncio.Lock] = {}
_TELEGRAM_PROFILE_CACHE: dict[int, tuple[float, dict]] = {}
_TELEGRAM_PROFILE_CACHE_TTL = 300  # seconds
# Memory fallback is used only when the Railway volume cannot store the photo.
_TELEGRAM_ACCOUNT_AVATAR_CACHE: dict[int, bytes] = {}
# Reuse Telegram dialog snapshots when several avatar requests arrive together.
# This avoids issuing a full get_dialogs RPC for every customer avatar.
_TELEGRAM_DIALOG_CACHE: dict[int, tuple[float, list]] = {}
_TELEGRAM_DIALOG_CACHE_LOCKS: dict[int, asyncio.Lock] = {}
_TELEGRAM_DIALOG_CACHE_SEMAPHORE = asyncio.Semaphore(1)
_TELEGRAM_DIALOG_CACHE_TTL = 60.0

async def _cached_telegram_dialogs(account_id: int, client):
    now_ts = time.time()
    cached = _TELEGRAM_DIALOG_CACHE.get(account_id)
    if cached and now_ts - cached[0] < _TELEGRAM_DIALOG_CACHE_TTL:
        return cached[1]
    lock = _TELEGRAM_DIALOG_CACHE_LOCKS.setdefault(account_id, asyncio.Lock())
    async with lock:
        now_ts = time.time()
        cached = _TELEGRAM_DIALOG_CACHE.get(account_id)
        if cached and now_ts - cached[0] < _TELEGRAM_DIALOG_CACHE_TTL:
            return cached[1]
        async with _TELEGRAM_DIALOG_CACHE_SEMAPHORE:
            dialogs = await asyncio.wait_for(tg.collect_dialogs(client), timeout=20)
        _TELEGRAM_DIALOG_CACHE[account_id] = (time.time(), dialogs)
        return dialogs

# Restrict cross-origin browser access. Same-origin requests need no CORS entry.
_configured_origins = [item.strip().rstrip('/') for item in settings.cors_origins.split(',') if item.strip()]
if '*' in _configured_origins:
    _configured_origins = []
if not _configured_origins:
    _app_parts = urlsplit(settings.app_base_url)
    if _app_parts.scheme and _app_parts.netloc:
        _configured_origins = [f'{_app_parts.scheme}://{_app_parts.netloc}']
if _configured_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_configured_origins,
        allow_credentials=False,
        allow_methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS'],
        allow_headers=['Authorization', 'Content-Type', 'X-Attendance-Secret', 'X-Session-Key'],
        max_age=600,
    )

_GLOBAL_IP_BLOCK_CACHE: dict[str, tuple[float, bool]] = {}
_GLOBAL_IP_BLOCK_CACHE_LOCK = threading.Lock()
_GLOBAL_IP_BLOCK_CACHE_TTL = 30.0
_GLOBAL_IP_BLOCK_CACHE_STALE_TTL = 300.0

def _invalidate_global_ip_block_cache(ip: str):
    with _GLOBAL_IP_BLOCK_CACHE_LOCK:
        _GLOBAL_IP_BLOCK_CACHE.pop(ip, None)

_GLOBAL_IP_BLOCK_LOG_LAST: dict[str, float] = {}

def _log_ip_blacklist_failure(error_type: str):
    now_mono = time.monotonic()
    last = _GLOBAL_IP_BLOCK_LOG_LAST.get(error_type, 0.0)
    if now_mono - last >= 60.0:
        _GLOBAL_IP_BLOCK_LOG_LAST[error_type] = now_mono
        print('global IP blacklist check failed:', error_type)

@app.middleware('http')
async def add_security_headers(request: Request, call_next):
    # Employee IP restrictions are enforced per authenticated account in
    # current_user() and during password/2FA login. A global IP-only middleware
    # check would incorrectly block admins and unrelated employees sharing that IP.
    response = await call_next(request)
    response.headers.setdefault('X-Content-Type-Options', 'nosniff')
    response.headers.setdefault('X-Frame-Options', 'DENY')
    response.headers.setdefault('Referrer-Policy', 'strict-origin-when-cross-origin')
    response.headers.setdefault('Permissions-Policy', 'camera=(), microphone=(), geolocation=()')
    if request.url.scheme == 'https' or request.headers.get('x-forwarded-proto') == 'https':
        response.headers.setdefault('Strict-Transport-Security', 'max-age=31536000; includeSubDomains')
    if request.url.path.startswith('/api/'):
        response.headers.setdefault('Cache-Control', 'no-store')
    return response

@app.get('/favicon.ico', include_in_schema=False)
def favicon():
    return FileResponse('static/favicon.ico', media_type='image/x-icon')

app.mount('/static', StaticFiles(directory='static'), name='static')

# Process-local login throttle. Keep Railway at one web replica unless a shared
# Redis/database limiter is configured.
_AUTH_FAILURES: dict[str, list[float]] = {}
_AUTH_LOCK = threading.Lock()
_AUTH_WINDOW_SECONDS = 15 * 60
_AUTH_MAX_FAILURES = 5

def _auth_bucket(request: Request, username: str) -> str:
    ip = request.client.host if request.client else 'unknown'
    return f'{ip}|{(username or "").strip().lower()[:80]}'

def _prune_auth_failures(key: str) -> list[float]:
    now_mono = time.monotonic()
    attempts = [stamp for stamp in _AUTH_FAILURES.get(key, []) if now_mono - stamp < _AUTH_WINDOW_SECONDS]
    _AUTH_FAILURES[key] = attempts
    return attempts

def _check_auth_limit(key: str):
    with _AUTH_LOCK:
        attempts = _prune_auth_failures(key)
        if len(attempts) >= _AUTH_MAX_FAILURES:
            retry_after = max(1, int(_AUTH_WINDOW_SECONDS - (time.monotonic() - attempts[0])))
            raise HTTPException(429, 'Too many failed sign-in attempts. Please wait 15 minutes and try again.',
                                headers={'Retry-After': str(retry_after)})

def _record_auth_failure(key: str):
    with _AUTH_LOCK:
        attempts = _prune_auth_failures(key)
        attempts.append(time.monotonic())
        _AUTH_FAILURES[key] = attempts

def _clear_auth_failures(key: str):
    with _AUTH_LOCK:
        _AUTH_FAILURES.pop(key, None)

def request_client_ip(request: Request) -> str:
    # Railway terminates public traffic at its ingress proxy. Prefer the original
    # visitor address forwarded by Railway; request.client.host may be the proxy.
    candidates = []
    real_ip = request.headers.get('x-real-ip', '').strip()
    if real_ip:
        candidates.append(real_ip)
    forwarded_for = request.headers.get('x-forwarded-for', '')
    if forwarded_for:
        # The left-most address is the originating client in the forwarded chain.
        candidates.extend(part.strip() for part in forwarded_for.split(',') if part.strip())
    if request.client and request.client.host:
        candidates.append(request.client.host)
    for raw in candidates:
        try:
            parsed = ipaddress.ip_address(raw.strip().strip('"'))
            if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped:
                parsed = parsed.ipv4_mapped
            return str(parsed)
        except ValueError:
            continue
    return ''

def enforce_employee_ip_policy(db: Session, user: User, request: Request):
    if user.role not in ('employee', 'chatting', 'finding', 'online_service'):
        return
    ip = request_client_ip(request)
    if not ip:
        raise HTTPException(403, 'Unable to verify your login IP. Contact an administrator.')
    rules = db.query(EmployeeIPRule).filter(EmployeeIPRule.user_id == user.id).all()
    blocked = {r.ip_address for r in rules if r.rule_type == 'block'}
    allowed = {r.ip_address for r in rules if r.rule_type == 'allow'}
    # An explicit Super Admin allow rule is the recovery override for a blocked IP.
    if ip in allowed:
        return
    if ip in blocked:
        raise HTTPException(403, 'This IP address is blocked for this employee account. Contact Super Admin to whitelist it.')
    if allowed:
        raise HTTPException(403, 'This employee account can only log in from an approved IP address. Contact Super Admin to whitelist this IP.')

class LoginIn(BaseModel): username: str = Field(min_length=1, max_length=80); password: str = Field(min_length=1, max_length=128); expected_role: str = ''; expected_username: str = ''
class TwoFactorVerifyIn(BaseModel): challenge_token: str = Field(min_length=20, max_length=4096); code: str = Field(min_length=6, max_length=8)
class TwoFactorCodeIn(BaseModel): code: str = Field(min_length=6, max_length=8)
class ForwardIn(BaseModel): target_customer_id: int
class UserIn(BaseModel):
    username: str
    password: str = Field(min_length=10)
    role: str = 'chatting'
    team_id: int | None = None
    auto_team: bool = True
    permissions: list[str] = Field(default_factory=list)
    telegram_account_limit: int = 5
    employee_account_limit: int = 5
    admin_account_limit: int = 1
    admin_validity: str | None = None
    admin_expires_at: str | None = None
    admin_plan_tier: str | None = None
class UserPermissionsIn(BaseModel):
    permissions: list[str] = Field(default_factory=list)
    admin_validity: str | None = None
    admin_expires_at: str | None = None
    admin_plan_tier: str | None = None
class TeamIn(BaseModel): name: str
class PhoneIn(BaseModel): phone: str
class CodeIn(BaseModel): phone_code_hash: str; code: str; password: str | None = None
class AssignIn(BaseModel): customer_id: int; user_id: int
class BulkAssignIn(BaseModel): customer_ids: list[int]; user_id: int; account_id: int
class SendIn(BaseModel): text: str = Field(min_length=1, max_length=4096)
class OpenTelegramUserIn(BaseModel): account_id: int; username: str = Field(min_length=2, max_length=64)
class TagIn(BaseModel): key: str; value: str; scope: str = 'private'
class EmployeeAlertConfigIn(BaseModel): bot_token: str = ''; chat_ids: list[str] = Field(default_factory=list); enabled: bool = True
class AttendanceIdentityIn(BaseModel): user_id: int; telegram_user_id: str
class AttendanceBotConfigIn(BaseModel): bot_token: str = ''; bot_id: str = ''; group_chat_id: str = ''; enabled: bool = True; employees: list[AttendanceIdentityIn] = Field(default_factory=list)

UPLOAD_ROOT = os.path.abspath(settings.upload_dir)
os.makedirs(UPLOAD_ROOT, exist_ok=True)
MAX_UPLOAD_BYTES = 50 * 1024 * 1024
ALLOWED_MEDIA_EXTENSIONS = {'.jpg','.jpeg','.png','.gif','.webp','.bmp','.heic','.tif','.tiff','.mp4','.mov','.m4v','.webm','.mkv','.avi','.mpg','.mpeg','.mp3','.m4a','.ogg','.oga','.opus','.wav','.aac','.flac','.aiff','.3gp'}

def utc_iso(value):
    if value is None: return None
    if value.tzinfo is None: value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()

def touch_presence(db: Session, user: User, session_key: str, *, login: bool = False, logout: bool = False):
    key = (session_key or 'default')[:120]
    now_utc = datetime.now(timezone.utc)
    row = db.query(PresenceSession).filter_by(user_id=user.id, session_key=key).first()
    if row is None:
        row = PresenceSession(user_id=user.id, session_key=key, login_at=now_utc, last_seen=now_utc, is_active=True)
        db.add(row)
    else:
        row.last_seen = now_utc
        # A valid authenticated heartbeat proves this device session is active.
        # Restore the flag on every heartbeat, not only on the initial login.
        if not logout:
            row.is_active = True
        if login:
            row.login_at = now_utc
            row.logout_at = None
        if logout:
            row.logout_at = now_utc
            row.is_active = False
    if logout and row is None:
        return
    user.last_seen = now_utc
    db.commit()
    return row

def media_kind(path):
    ext = os.path.splitext(path or '')[1].lower()
    if ext in {'.jpg','.jpeg','.png','.gif','.webp','.bmp','.heic','.tif','.tiff'}: return 'image'
    if ext in {'.mp4','.mov','.m4v','.webm','.mkv','.avi','.mpg','.mpeg'}: return 'video'
    if ext in {'.mp3','.m4a','.ogg','.oga','.opus','.wav','.aac','.flac','.aiff','.3gp'}: return 'audio'
    mime = mimetypes.guess_type(path or '')[0] or ''
    if mime.startswith('image/'): return 'image'
    if mime.startswith('video/'): return 'video'
    if mime.startswith('audio/'): return 'audio'
    return 'file'

def safe_upload_path(relative):
    root_path = os.path.realpath(UPLOAD_ROOT)
    full = os.path.realpath(os.path.join(root_path, relative or ''))
    if not full.startswith(root_path + os.sep) or not os.path.isfile(full):
        raise HTTPException(404, 'Media file not found')
    return full

async def restore_telegram_and_queue_dialog_sync():
    """Restore saved Telegram sessions after the HTTP service is already accepting traffic."""
    try:
        await tg.restore_clients()
        for account_id, client in list(tg._clients.items()):
            if client and client.is_connected():
                tg.queue_account_sync(account_id, sync_messages=False)
    except Exception as exc:
        print('background Telegram restore/sync startup failed:', repr(exc))


@app.on_event('startup')
async def startup():
    db = SessionLocal()
    try:
        if settings.admin_password and not db.query(User).filter_by(username=settings.admin_username).first():
            db.add(User(username=settings.admin_username, public_id=make_public_user_id(db), password_hash=hash_password(settings.admin_password), role='superadmin', active=True)); db.commit()
    finally: db.close()
    tg.recover_interrupted_customer_history_syncs()
    app.state.employee_alert_task = asyncio.create_task(employee_offline_alert_loop())
    # Attendance Bot A runs in its own Railway service. This app only accepts
    # signed attendance events; it must never call getUpdates for Bot A.
    if settings.telegram_api_id and settings.telegram_api_hash and settings.session_encryption_key:
        # Do not block Railway's startup/healthcheck on 20+ Telegram logins.
        # The DB-backed API becomes ready first; account restore and dialog import
        # run in a bounded background task and are visible in admin diagnostics.
        app.state.telegram_restore_task = asyncio.create_task(restore_telegram_and_queue_dialog_sync())

@app.on_event('shutdown')
async def shutdown_employee_alerts():
    for name in ('employee_alert_task', 'telegram_restore_task'):
        task = getattr(app.state, name, None)
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
    # Close Telethon connections cleanly so its internal recv/send tasks are
    # not abandoned when Railway stops or replaces the web container.
    await tg.close_clients()


@app.get('/telegram-crm', include_in_schema=False)
def telegram_crm_page():
    return FileResponse('static/telegram-crm.html', media_type='text/html')


@app.get('/sitemap.xml', include_in_schema=False)
def google_sitemap():
    return FileResponse('static/sitemap.xml', media_type='application/xml')


@app.get('/robots.txt', include_in_schema=False)
def google_robots():
    return FileResponse('static/robots.txt', media_type='text/plain')


@app.get('/')
def home(): return FileResponse('static/index.html')

@app.get('/superadmin-login')
def superadmin_login_page(): return FileResponse('static/index.html')

@app.get('/login/{username}')
def employee_login_link(username: str):
    # Chatting employee link; username is prefilled but never grants access by itself.
    return FileResponse('static/index.html')

@app.get('/admin-login/{username}')
def administrator_login_link(username: str):
    # Dedicated Administrator login link. Credentials are still required;
    # the path only selects the correct role-specific login experience.
    return FileResponse('static/index.html')

@app.get('/finding/{username}')
def finding_login_link(username: str):
    # Finding employee link uses a distinct route and brand, but still requires credentials.
    return FileResponse('static/index.html')

@app.get('/online-service/{username}')
def online_service_login_link(username: str):
    # Shared Telegram inbox for Online Service staff; credentials are still required.
    return FileResponse('static/index.html')


@app.get('/api/auth/account-status/{username}')
def auth_account_status(username: str, db: Session = Depends(get_db)):
    # Minimal public recovery signal for the locked administrator login screen.
    # No user ID, permissions, plan details or account data are exposed.
    user = db.query(User).filter(func.lower(User.username) == username.strip().lower()).first()
    if not user or user.role != 'admin':
        return {'administrator': False, 'can_login': False, 'recovery_required': False, 'contact_url': ''}
    now = datetime.now(timezone.utc)
    expiry_ok = not user.expires_at or _aware_utc(user.expires_at) > now
    can_login = bool(user.active and expiry_ok and not user.expired_locked)
    contact = db.get(UpgradeContactConfig, 1)
    contact_username = (contact.telegram_username or '').strip().lstrip('@') if contact else ''
    return {
        'administrator': True,
        'can_login': can_login,
        'recovery_required': not can_login,
        'contact_url': f'https://t.me/{contact_username}' if contact_username else '',
    }


@app.post('/api/auth/login')
def login(data: LoginIn, request: Request, db: Session = Depends(get_db)):
    # Employee links may preserve mixed-case usernames. Resolve usernames
    # case-insensitively and trim only the username (never the password).
    submitted_username = data.username.strip()
    auth_key = _auth_bucket(request, submitted_username)
    _check_auth_limit(auth_key)
    user = db.query(User).filter(func.lower(User.username) == submitted_username.lower()).first()
    if user and _expire_admin_if_due(db, user):
        db.commit()
        _record_auth_failure(auth_key)
        raise HTTPException(403, '管理员账号登录有效期已结束，账号已自动锁定。请联系超级管理员恢复账号。')

    # Recovery path for the environment-configured bootstrap super administrator.
    # This only works when the submitted password exactly matches Railway's
    # ADMIN_PASSWORD; it cannot reactivate employee or ordinary admin accounts.
    configured_admin = (
        user is not None
        and user.role == 'superadmin'
        and data.username == settings.admin_username
        and bool(settings.admin_password)
        and hmac.compare_digest(data.password, settings.admin_password)
    )
    if configured_admin and not user.active:
        user.active = True
        db.commit()
    password_ok = False
    if user is not None:
        try:
            password_ok = verify_password(data.password, user.password_hash)
        except Exception as exc:
            # Keep the public response generic, but leave a useful server-side
            # diagnostic instead of silently treating a corrupt hash as a typo.
            print(f"auth password verification error for user_id={user.id}: {type(exc).__name__}: {exc}")
    if user is not None and not user.active:
        _record_auth_failure(auth_key)
        raise HTTPException(
            403,
            'Your account is currently disabled. Please contact your administrator.'
        )
    if user is None or not password_ok:
        _record_auth_failure(auth_key)
        print("auth rejected: invalid username or password")
        # If the bootstrap credential is valid but its database hash was changed,
        # restore only this configured superadmin's password hash.
        if configured_admin:
            user.password_hash = hash_password(settings.admin_password)
            user.active = True
            db.commit()
        else:
            raise HTTPException(401, 'Incorrect username or password. Please contact your administrator to reset your password if needed.')
    _clear_auth_failures(auth_key)
    # Login links are role- and identity-scoped. A saved credential for another
    # employee must never authenticate through this page's route.
    expected_role = (data.expected_role or '').strip().lower()
    expected_username = (data.expected_username or '').strip()
    allowed_legacy_roles = {'admin', 'chatting', 'employee'}
    if expected_role == 'legacy':
        if user.role not in allowed_legacy_roles:
            raise HTTPException(403, 'This login link is not assigned to this account type. Open the correct employee login link.')
    elif expected_role and user.role != expected_role:
        raise HTTPException(403, 'This login page is reserved for a different account type. Open your own login link.')
    if expected_username and user.username.strip().lower() != expected_username.lower():
        raise HTTPException(403, 'This login link belongs to a different username. Open your own login link.')
    enforce_employee_ip_policy(db, user, request)
    if user.totp_enabled:
        return {'requires_2fa': True, 'challenge_token': create_2fa_challenge(user.id), 'username': user.username}
    # Lock the account row so two near-simultaneous logins cannot both create
    # active sessions for the same employee.
    user = db.query(User).filter(User.id == user.id).with_for_update().one()
    if not user.active:
        raise HTTPException(403, 'Your account is currently disabled. Please contact your administrator.')
    session_key = secrets.token_urlsafe(32)
    db.query(PresenceSession).filter_by(user_id=user.id, is_active=True).update(
        {'is_active': False, 'logout_at': datetime.now(timezone.utc)},
        synchronize_session=False
    )
    touch_presence(db, user, session_key, login=True)
    audit(db, user, 'auth.login', 'user', user.id, f'role={user.role}')
    return {'token': create_token(user.id,user.role,session_key), 'session_key': session_key, 'user': {'id':user.id,'public_id':user.public_id,'username':user.username,'role':user.role,'team_id':user.team_id,'totp_enabled':user.totp_enabled}}

@app.post('/api/auth/2fa/verify')
def verify_login_2fa(data: TwoFactorVerifyIn, request: Request, db: Session = Depends(get_db)):
    payload = decode_token(data.challenge_token)
    if not payload or payload.get('purpose') != '2fa_login':
        raise HTTPException(401, 'Two-factor login challenge expired. Please sign in again.')
    user = db.get(User, int(payload['sub']))
    if user and _expire_admin_if_due(db, user):
        db.commit()
        raise HTTPException(403, '管理员账号登录有效期已结束，账号已自动锁定。请联系超级管理员恢复账号。')
    if user is not None and not user.active:
        raise HTTPException(403, 'Your account is currently disabled. Please contact your administrator.')
    if not user or not user.totp_enabled or not user.totp_secret:
        raise HTTPException(401, 'Two-factor account is unavailable.')
    enforce_employee_ip_policy(db, user, request)
    auth_key = _auth_bucket(request, user.username)
    _check_auth_limit(auth_key)
    if not pyotp.TOTP(decrypt_session(user.totp_secret)).verify(data.code.strip(), valid_window=1):
        _record_auth_failure(auth_key)
        raise HTTPException(401, 'Invalid 2FA code. Check the code and try again.')
    _clear_auth_failures(auth_key)
    # Apply the same per-user row lock used by password login. Without this,
    # two simultaneous successful 2FA verifications could both create sessions.
    user = db.query(User).filter(User.id == user.id).with_for_update().one()
    if not user.active or not user.totp_enabled or not user.totp_secret:
        raise HTTPException(403, 'Your account is currently disabled. Please contact your administrator.')
    session_key = secrets.token_urlsafe(32)
    db.query(PresenceSession).filter_by(user_id=user.id, is_active=True).update(
        {'is_active': False, 'logout_at': datetime.now(timezone.utc)},
        synchronize_session=False
    )
    touch_presence(db, user, session_key, login=True)
    audit(db, user, 'auth.login_2fa', 'user', user.id, f'role={user.role}')
    return {'token': create_token(user.id,user.role,session_key), 'session_key': session_key, 'user': {'id':user.id,'public_id':user.public_id,'username':user.username,'role':user.role,'team_id':user.team_id,'totp_enabled':True}}

def current_user(request: Request, authorization: str | None = Header(default=None), db: Session = Depends(get_db)):
    if not authorization or not authorization.startswith('Bearer '): raise HTTPException(401,'Login required')
    payload = decode_token(authorization[7:])
    if not payload or payload.get('purpose') is not None: raise HTTPException(401,'Invalid or expired session')
    user = db.get(User, int(payload['sub']))
    if user and _expire_admin_if_due(db, user):
        db.commit()
        raise HTTPException(401, '管理员账号登录有效期已结束，账号已自动退出并锁定。请联系超级管理员恢复账号。')
    if not user or not user.active: raise HTTPException(401,'Account disabled')
    session_key = payload.get('sid')
    if not session_key:
        raise HTTPException(401, 'Please log in again to activate device-bound session security.')
    active_session = db.query(PresenceSession).filter_by(
        user_id=user.id, session_key=session_key, is_active=True
    ).first()
    if not active_session:
        raise HTTPException(401, 'This account was signed in on another device. Please log in again.')
    # Re-check on every authenticated request so adding a block rule immediately
    # stops an existing employee session; Super Admin allow rules restore access.
    enforce_employee_ip_policy(db, user, request)
    return user

def admin(user: User = Depends(current_user)):
    if user.role not in ('superadmin','admin'): raise HTTPException(403,'Administrator only')
    return user

def superadmin(user: User = Depends(current_user)):
    if user.role != 'superadmin': raise HTTPException(403, 'Super administrator only')
    return user

def ensure_can_manage_user(actor: User, target: User):
    if target.role == 'superadmin' or target.id == actor.id:
        raise HTTPException(403, 'You cannot manage this account')
    if actor.role != 'superadmin' and target.role == 'admin' and target.created_by_user_id != actor.id:
        raise HTTPException(403, 'You can only manage administrator accounts you created')

def require_user_target_permission(actor: User, target: User, permission: str):
    # An administrator may fully manage the subordinate administrator account
    # they created; all other targets remain governed by delegated permissions.
    if actor.role != 'superadmin' and target.role == 'admin' and target.created_by_user_id == actor.id:
        return
    require_permission(actor, permission)

def audit(db, actor, action, typ='', target='', detail=''):
    # Auditing must never turn a successfully completed primary operation into
    # a misleading HTTP 500. Failures are logged and the business transaction
    # remains committed.
    try:
        db.add(AuditLog(actor_user_id=actor.id if actor else None, action=action,
                        target_type=typ, target_id=str(target), detail=detail))
        db.commit()
    except Exception as exc:
        db.rollback()
        print('audit write failed:', repr(exc))

def resolve_workspace_owner(db: Session, actor: User, customer_id: int, target_user_id: int | None = None) -> int:
    """Resolve the employee owner for shared admin/employee inbox state."""
    if target_user_id is None or int(target_user_id) == actor.id:
        return actor.id
    if actor.role not in ('superadmin', 'admin'):
        raise HTTPException(403, 'Only administrators can update another employee workspace.')
    target = db.get(User, int(target_user_id))
    if not target or not target.active or target.role not in ('employee', 'chatting', 'finding', 'online_service'):
        raise HTTPException(404, 'Employee account not found.')
    customer = db.get(Customer, customer_id)
    if not customer:
        raise HTTPException(404, 'Customer not found.')
    if customer.is_saved_messages:
        assigned = db.query(TgAccount.id).filter(
            TgAccount.id == customer.account_id, TgAccount.assigned_user_id == target.id, TgAccount.status != 'deleted'
        ).first() is not None
    else:
        assigned = db.query(Assignment.id).filter_by(
            customer_id=customer_id, user_id=target.id, active=True
        ).first() is not None
    if not assigned:
        raise HTTPException(403, 'This customer is not assigned to the selected employee.')
    return target.id


def can_access(db: Session, user: User, customer_id: int):
    customer = db.get(Customer, customer_id)
    if not customer: return False
    if user.role in ('superadmin','admin'): return True
    # Saved Messages belongs to the Telegram account itself. Employees may
    # access only the Saved Messages row for an account explicitly bound to them.
    # Account binding does not grant access to ordinary customer conversations.
    if customer.is_saved_messages:
        return db.query(TgAccount).filter(
            TgAccount.id == customer.account_id,
            TgAccount.assigned_user_id == user.id,
            TgAccount.status != 'deleted'
        ).first() is not None
    return db.query(Assignment).filter_by(
        customer_id=customer_id, user_id=user.id, active=True
    ).first() is not None

def safe_customer(c: Customer, user: User | None = None):
    # Telegram display names are conversation identity, not account credentials.
    # Show the synced display name to Chatting/Finding/Online Service staff while
    # continuing to withhold phone numbers, access hashes and Telegram IDs.
    label = c.real_name or (('@'+c.real_username) if c.real_username else '') or c.alias or f'Customer-{c.id:05d}'
    if label.startswith('Customer-') and (c.real_name or c.real_username):
        label = c.real_name or ('@'+c.real_username)
    return {'id':c.id,'alias':label,'created_at':utc_iso(c.created_at)}

def redact(text: str, *, hide_telegram_usernames: bool = False):
    # Employee privacy filter. Saved Messages may expose Telegram usernames as requested,
    # but phone numbers remain redacted in every employee-visible conversation.
    # Telegram @usernames are required for normal customer identification; do not redact them.
    text = re.sub(r'(?<!\w)\+?\d[\d ()-]{7,}\d', '[PHONE_NUMBER_HIDDEN]', text)
    return text

@app.get('/api/me')
def me(db: Session = Depends(get_db), user: User = Depends(current_user)):
    team = db.get(Team, user.team_id) if user.team_id else None
    return {'id':user.id,'public_id':user.public_id,'username':user.username,'role':user.role,'team_id':user.team_id,'team_name':team.name if team else '', 'totp_enabled':user.totp_enabled,'permissions':user_permissions(user),'plan_tier':user.plan_tier or 'PROFESSIONAL','expires_at':user.expires_at.isoformat() if user.expires_at else None,'expired_locked':bool(user.expired_locked)}


class AISupportChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    history: list[dict] = Field(default_factory=list, max_length=12)


def xwallet_free_support_reply(message: str, history=None) -> str:
    """Local FAQ/intent matcher. Works without API keys or paid model calls."""
    raw = str(message or "").strip()
    q = raw.lower()
    zh = bool(re.search(r"[\u3400-\u9fff]", raw))
    def answer(en, cn):
        return cn if zh else en

    # Resolve short follow-ups using the previous user question.
    previous = ""
    for item in reversed(history or []):
        if isinstance(item, dict) and item.get("role") == "user":
            previous = str(item.get("content") or "").strip()
            if previous:
                break
    intent = q
    if previous and len(raw) <= 18 and re.search(r"(那|然后|怎么|如何|what about|and then|how about|why|then)", q):
        intent = (previous + " " + q).lower()

    if re.search(r"(starter|professional|enterprise|套餐|等级|plan|tier|升级|upgrade|价格|多少钱|monthly|月租)", intent):
        return answer(
            "X-WALLET has three standard plans. The upgrade-center plan cards show: STARTER $100/month (5 Telegram accounts, 5 employee accounts, 1 administrator); PROFESSIONAL $200/month (20 Telegram accounts, 20 employee accounts, 5 administrators); ENTERPRISE $500/month (50 Telegram accounts, 50 employee accounts, unlimited administrators). The Super Admin can customize limits, so the actual quotas shown for your account and in Employee Accounts take priority. To request an upgrade, open the Plan Upgrade Center and contact the Super Admin.",
            "X-WALLET 有三种标准套餐。升级中心套餐卡片显示：STARTER $100/月（Telegram 账号 5 个、员工账号 5 个、管理员账号 1 个）；PROFESSIONAL $200/月（Telegram 账号 20 个、员工账号 20 个、管理员账号 5 个）；ENTERPRISE $500/月（Telegram 账号 50 个、员工账号 50 个、管理员账号不限）。超级管理员可以单独调整额度，因此请以当前账号和员工账号列表显示的实际额度为准。需要升级时，请打开套餐升级中心联系超级管理员。"
        )
    if re.search(r"(创建.*(员工|管理员|账号)|create.*(employee|admin|account)|new user|new employee|new admin|员工.*创建|管理员.*创建)", intent):
        return answer(
            "Open Admin Dashboard → Create Employee / Administrator. Enter a username and an initial password of at least 10 characters, choose the role and team, then create the account. Creating an Administrator may also require permissions, plan tier, account quotas and login expiry. The roles and limits you can assign depend on the permissions granted by the Super Admin.",
            "进入管理后台 → 创建员工 / 管理员。填写用户名和至少 10 位的初始密码，选择角色及团队，然后创建账号。创建管理员时还可能需要设置权限、套餐等级、账号额度和登录有效期。你能创建哪些角色及额度，取决于超级管理员授予你的权限。"
        )
    if re.search(r"(telegram|电报).*(绑定|连接|授权|验证码|手机号)|(绑定|连接|授权).*(telegram|电报)|connect.*telegram|telegram.*(connect|bind|login)", intent):
        return answer(
            "Open Admin Dashboard → Connect Telegram Personal Account. Optionally select an employee to bind, enter the phone number in international format, request the verification code, then enter the Telegram code. If Telegram two-step verification is enabled, enter that password too. Complete authorization and check Telegram Connected Accounts. Never share Telegram login codes or 2FA passwords.",
            "进入管理后台 → 连接 Telegram 个人账号。可以选择要绑定的员工（可选），输入带国际区号的手机号，点击发送验证码，再输入 Telegram 验证码。如果开启了 Telegram 两步验证，还需要输入两步验证密码。完成授权后，在 Telegram 连接账号列表确认状态。不要把验证码或两步验证密码告诉任何人。"
        )
    if re.search(r"(创建.*团队|团队.*创建|create.*team|team.*create|团队管理)", intent):
        return answer(
            "Open Admin Dashboard → Create Team / Team Management. Enter the team name and click Create Team. When creating an employee, select the team in the team selector. You can also use Change Team in Employee Accounts if your permissions allow it.",
            "进入管理后台 → 创建团队 / 团队管理，输入团队名称并点击创建团队。创建员工时，在团队下拉框选择所属团队。也可以在员工账号列表使用 Change Team 调整团队，但需要相应权限。"
        )
    if re.search(r"(离线通知|offline.*(alert|notification)|员工.*离线|通知.*bot)", intent):
        return answer(
            "Open Admin Dashboard → Telegram Employee Offline Notifications. Configure the notification Bot Token and destination group Chat ID, enable offline alerts and save. Fill in the employee Telegram User ID mapping as requested, then use Send Test Notification. This feature may be unavailable on STARTER; check the plan lock on your dashboard. Keep Bot Tokens private.",
            "进入管理后台 → Telegram 员工离线通知。填写通知 Bot Token 和接收群组 Chat ID，开启离线通知并保存。按照页面要求填写员工 Telegram User ID 对照表，然后点击发送测试通知。STARTER 套餐可能不开放此功能，请查看管理后台的套餐限制提示。Bot Token 必须保密。"
        )
    if re.search(r"(打卡|attendance|clock.?in|clock.?out|check.?in)", intent):
        return answer(
            "Open Admin Dashboard → Telegram Employee Attendance Management. Configure the external attendance Bot, attendance group Chat ID and employee Telegram User ID mapping. Enable external attendance event reception and save. The external attendance Bot must send events to X-WALLET. Attendance records are available in statistics when your account has the required permission.",
            "进入管理后台 → Telegram 员工打卡管理。配置外部打卡 Bot、打卡群 Chat ID 和员工 Telegram User ID 对照表，开启外部打卡事件接收并保存。外部打卡 Bot 必须将事件发送到 X-WALLET。拥有相应权限的账号可以在统计区域查看打卡记录。"
        )
    if re.search(r"(权限|permission|role|授权|设置权限|管理员.*功能)", intent):
        return answer(
            "Open Employee Accounts and use Set Permissions on the relevant administrator row, if your account has that action. Select allowed capabilities, plan tier and login validity, then save. Server-side permissions remain authoritative. If the action is missing or denied, your permission scope or creator relationship may not allow it; ask the Super Admin to review.",
            "进入员工账号列表，在对应管理员账号上点击「设置权限」（如果当前账号有此操作权限）。选择允许的功能、套餐等级和登录有效期，然后保存。实际权限由服务器端验证。如果看不到该按钮或操作被拒绝，可能是你的权限范围或创建者关系不允许，请联系超级管理员检查。"
        )
    if re.search(r"(2fa|two.?factor|两步验证|双重验证|验证器|authenticator)", intent):
        return answer(
            "For your own account, use 2FA Security Settings in the top navigation. For an employee or subordinate administrator, use Set up 2FA, Rebind 2FA or Reset 2FA in Employee Accounts if your permission scope allows it. Never share authenticator codes or recovery secrets.",
            "设置自己的 2FA，请点击顶部的「2FA 安全设置」。管理员或员工账号可在员工账号列表使用 Set up 2FA、Rebind 2FA 或 Reset 2FA，但必须拥有相应权限。不要向客服提供动态验证码或恢复密钥。"
        )
    if re.search(r"(员工账号|employee account|user list|账号列表|禁用|恢复登录|reset password|重置密码|change team|删除账号|login link)", intent):
        return answer(
            "Open Admin Dashboard → Employee Accounts. Depending on your permissions and account type, actions can include Disable/Restore Login, Reset Password, Change Team, Set up/Rebind/Reset 2FA, Set Permissions, Delete Account and Login Link. Some actions are unavailable outside your management scope. Check this list for each account's role, status, plan and expiry.",
            "进入管理后台 → 员工账号。根据权限和账号类型，可使用禁用/恢复登录、Reset Password、Change Team、Set up/Rebind/Reset 2FA、设置权限、删除账号和 Login Link 等操作。超出管理范围的账号不会开放相应操作。可以在列表查看账号角色、状态、套餐和有效期。"
        )
    if re.search(r"(客户分配|分配客户|assign.*customer|customer.*assign|转交客户|取消分配)", intent):
        return answer(
            "Manage customer assignments from the Admin Dashboard customer/Telegram workspace area. Select the customer and target employee, then use the assign or unassign action available to your account. Employees see only customers assigned to them. Access after reassignment follows the current assignment and administrator permissions.",
            "客户分配在管理后台的客户 / Telegram 工作区管理区域进行。选择客户和目标员工，然后使用当前账号可见的分配或取消分配操作。员工只能看到分配给自己的客户。重新分配后的访问权限按照当前分配关系和管理员权限执行。"
        )
    if re.search(r"(统计|在线|online|statistics|stats|工作统计|接待人数)", intent):
        return answer(
            "The Admin Dashboard service overview shows daily receptions, conversations in progress, online employees and attendance counts. Employee Personal Work Statistics shows an individual after you select an employee; selecting All Employees shows the aggregate. Visibility depends on stats.view permission and plan access.",
            "管理后台「服务概览」显示今日接待人数、处理中会话数、在线员工数和打卡次数。「员工个人工作统计」选择员工可查看个人数据，选择全部员工可查看汇总。能否查看取决于 stats.view 权限及套餐开放情况。"
        )
    if re.search(r"(有效期|到期|expiry|expire|validity|登录.*期限)", intent):
        return answer(
            "Configure an administrator's login validity in the Set Permissions dialog: choose a validity period or enter a specific expiry date/time, then save. The Employee Accounts list displays the recorded expiry. If the account is expiry-locked or you cannot edit the date, ask the Super Admin.",
            "管理员登录有效期在「设置权限」窗口中配置：选择有效期限，或填写指定到期日期和时间，然后保存。员工账号列表会显示记录的到期时间。如果账号已因到期锁定，或你无法修改日期，请联系超级管理员。"
        )
    if re.search(r"(额度|quota|limit|剩余.*个|还能创建|telegram.*count|employee.*count|admin.*count)", intent):
        return answer(
            "Standard quotas are shown in the Plan Upgrade Center, but the Super Admin can customize each administrator's Telegram, employee and administrator account limits. Check the usage indicators and Employee Accounts list for your effective limits. I cannot read your live remaining quota from this chat, so I will not guess a remaining count.",
            "标准额度可在套餐升级中心查看，但超级管理员可以单独调整每个管理员的 Telegram、员工和管理员账号上限。请查看当前账号的使用量指标及员工账号列表确认实际额度。我无法从这段客服对话读取实时剩余额度，因此不会猜测具体数量。"
        )
    if re.search(r"(hello|hi|你好|您好|在吗|help|帮助|能做什么)", q):
        return answer(
            "Hello! I'm the X-WALLET free support assistant. I can explain plans and quotas, creating employee/admin accounts, Telegram connections, team management, offline notifications, attendance, permissions, 2FA, customer assignment and dashboard statistics. Ask a specific question and I'll guide you through it.",
            "你好！我是 X-WALLET 免费客服助手，可以解答套餐与额度、创建员工/管理员、绑定 Telegram、创建团队、离线通知、员工打卡、权限设置、2FA、客户分配和管理后台统计。你可以直接提出具体问题，我会按步骤说明。"
        )
    return answer(
        "I can help with X-WALLET plans and quotas, creating employee/admin accounts, connecting Telegram accounts, creating teams, offline notifications, attendance, permissions, 2FA, customer assignment and dashboard statistics. Tell me the feature name or describe the screen you're using. For live quota, account status or a specific permission decision, check Employee Accounts or ask the Super Admin.",
        "我可以解答 X-WALLET 套餐与额度、创建员工/管理员、绑定 Telegram、创建团队、离线通知、员工打卡、权限设置、2FA、客户分配及管理后台统计。请告诉我功能名称或描述你当前的页面。实时额度、账号状态和具体权限请在员工账号列表查看，或联系超级管理员确认。"
    )


@app.post('/api/ai-support/chat')
async def ai_support_chat(data: AISupportChatIn, user: User = Depends(current_user)):
    if user.role != 'admin':
        raise HTTPException(403, 'AI Customer Service is available to Administrator accounts only.')
    history = []
    for item in data.history[-10:]:
        if isinstance(item, dict) and item.get('role') in ('user', 'assistant') and isinstance(item.get('content'), str):
            history.append({'role': item['role'], 'content': item['content'][:1000]})
    # Local FAQ/intent engine: no API key, external model, or paid API call.
    return {'answer': xwallet_free_support_reply(data.message, history), 'mode': 'free_knowledge_base'}


@app.get('/api/login-brand/{username}')
def login_brand(username: str, db: Session = Depends(get_db)):
    # The login link already contains the employee username. Only return the
    # public team label needed to brand that employee's login screen.
    user = db.query(User).filter(func.lower(User.username) == username.strip().lower()).first()
    if not user or not user.active:
        raise HTTPException(404, 'Employee not found')
    team = db.get(Team, user.team_id) if user.team_id else None
    return {'team_name': team.name if team else '', 'role': user.role}

@app.post('/api/auth/refresh')
def refresh_auth_token(request: Request, user: User = Depends(current_user)):
    # Renew the same device-bound session; never create a new login during refresh.
    session_key = request.headers.get('x-session-key') or ''
    row = db_session = None
    with SessionLocal() as session:
        row = session.query(PresenceSession).filter_by(user_id=user.id, session_key=session_key, is_active=True).first()
        if not row:
            raise HTTPException(401, 'This login session is no longer active.')
    return {'token': create_token(user.id, user.role, session_key), 'expires_in': 365 * 24 * 60 * 60}

def authenticated_presence_key(request: Request) -> str:
    # The signed token is authoritative. A stale/missing browser header must not
    # cause a valid legacy employee login to heartbeat a different session row.
    authorization = request.headers.get('authorization') or ''
    token_value = authorization[7:] if authorization.startswith('Bearer ') else ''
    payload = decode_token(token_value) if token_value else None
    token_key = str((payload or {}).get('sid') or '').strip()
    header_key = str(request.headers.get('x-session-key') or '').strip()
    return (token_key or header_key or 'default')[:120]

@app.post('/api/presence/heartbeat')
def presence_heartbeat(request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)):
    key = authenticated_presence_key(request)
    touch_presence(db, user, key)
    return {'ok': True, 'server_time': utc_iso(datetime.now(timezone.utc))}

@app.post('/api/presence/channel')
def presence_channel(data: dict, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)):
    channel = str(data.get('channel') or 'Telegram')[:40]
    allowed = {'Telegram', 'WhatsApp', 'Instagram', 'TikTok', 'LINE'}
    if channel not in allowed:
        raise HTTPException(400, 'Unsupported social channel')
    key = authenticated_presence_key(request)
    row = db.query(PresenceSession).filter_by(user_id=user.id, session_key=key).first()
    if not row:
        row = PresenceSession(user_id=user.id, session_key=key, channel=channel)
        db.add(row)
    row.channel = channel
    row.last_seen = datetime.now(timezone.utc)
    row.is_active = True
    db.commit()
    return {'ok': True, 'channel': channel}

@app.post('/api/presence/logout')
def presence_logout(request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)):
    key = authenticated_presence_key(request)
    row = db.query(PresenceSession).filter_by(user_id=user.id, session_key=key, is_active=True).first()
    if row:
        row.logout_at = datetime.now(timezone.utc)
        row.last_seen = row.logout_at
        row.is_active = False
        db.commit()
    audit(db, user, 'auth.logout', 'user', user.id)
    return {'ok': True}

@app.post('/api/security/2fa/setup')
def setup_2fa(db: Session = Depends(get_db), user: User = Depends(admin)):
    if user.totp_enabled:
        raise HTTPException(409, '2FA is already enabled on this account.')
    secret = pyotp.random_base32()
    try:
        user.totp_secret = encrypt_session(secret)
        db.commit()
    except Exception as exc:
        db.rollback()
        print('2FA setup storage error:', repr(exc))
        raise HTTPException(503, '2FA secret could not be stored. Check PostgreSQL users.totp_secret column is VARCHAR(255) and SESSION_ENCRYPTION_KEY is a valid unchanged Fernet key.')
    account_label = f"X-Wallet · {user.username}"
    uri = pyotp.TOTP(secret).provisioning_uri(name=user.username, issuer_name='X-Wallet')
    qr = qrcode.QRCode(box_size=4, border=2)
    qr.add_data(uri); qr.make(fit=True)
    image = qr.make_image(fill_color='black', back_color='white')
    buffer = BytesIO(); image.save(buffer, format='PNG')
    qr_data = 'data:image/png;base64,' + base64.b64encode(buffer.getvalue()).decode('ascii')
    return {'secret':secret, 'otpauth_uri':uri, 'qr_data_uri':qr_data, 'account_label':account_label, 'issuer':'X-Wallet'}

@app.post('/api/security/2fa/confirm')
def confirm_2fa(data: TwoFactorCodeIn, db: Session = Depends(get_db), user: User = Depends(admin)):
    if not user.totp_secret:
        raise HTTPException(400, 'Start 2FA setup first and scan the QR code.')
    if not pyotp.TOTP(decrypt_session(user.totp_secret)).verify(data.code.strip(), valid_window=1):
        raise HTTPException(400, 'The 2FA code is incorrect. Please scan the QR code and try again.')
    user.totp_enabled = True
    db.commit()
    return {'ok':True, 'totp_enabled':True}

@app.post('/api/security/2fa/disable')
def disable_2fa(data: TwoFactorCodeIn, db: Session = Depends(get_db), user: User = Depends(admin)):
    if not user.totp_enabled or not user.totp_secret:
        raise HTTPException(400, '2FA is not enabled.')
    if not pyotp.TOTP(decrypt_session(user.totp_secret)).verify(data.code.strip(), valid_window=1):
        raise HTTPException(400, 'Invalid 2FA code.')
    user.totp_enabled = False
    user.totp_secret = None
    db.commit()
    return {'ok':True, 'totp_enabled':False}

@app.post('/api/admin/users/{uid}/2fa/setup')
def admin_setup_user_2fa(uid: int, db: Session = Depends(get_db), actor: User = Depends(admin)):
    target = db.get(User, uid)
    if not target or not target.active:
        raise HTTPException(404, 'Active user not found')
    ensure_can_manage_user(actor, target)
    require_user_target_permission(actor, target, 'users.manage_2fa')
    secret = pyotp.random_base32()
    try:
        target.totp_secret = encrypt_session(secret)
        target.totp_enabled = False
        db.commit()
    except Exception as exc:
        db.rollback()
        print('Employee 2FA setup storage error:', repr(exc))
        raise HTTPException(503, '2FA secret could not be stored. Check PostgreSQL users.totp_secret column is VARCHAR(255) and SESSION_ENCRYPTION_KEY is a valid unchanged Fernet key.')
    issuer = 'X-Wallet'
    account_name = f'{issuer} ({target.username})'
    uri = pyotp.TOTP(secret).provisioning_uri(name=target.username, issuer_name=issuer)
    qr = qrcode.QRCode(box_size=4, border=2)
    qr.add_data(uri); qr.make(fit=True)
    image = qr.make_image(fill_color='black', back_color='white')
    buffer = BytesIO(); image.save(buffer, format='PNG')
    qr_data = 'data:image/png;base64,' + base64.b64encode(buffer.getvalue()).decode('ascii')
    audit(db, actor, 'user.2fa.setup_started', 'user', uid)
    return {'qr_data_uri': qr_data, 'secret': secret, 'account_label': account_name}

@app.post('/api/admin/users/{uid}/2fa/confirm')
def admin_confirm_user_2fa(uid: int, data: TwoFactorCodeIn, db: Session = Depends(get_db), actor: User = Depends(admin)):
    target = db.get(User, uid)
    if not target or not target.active or not target.totp_secret:
        raise HTTPException(404, '2FA setup was not found for this active account')
    ensure_can_manage_user(actor, target)
    require_user_target_permission(actor, target, 'users.manage_2fa')
    if not pyotp.TOTP(decrypt_session(target.totp_secret)).verify(data.code.strip(), valid_window=1):
        raise HTTPException(400, 'The 2FA code is incorrect. Scan the QR code and try again.')
    target.totp_enabled = True
    db.commit()
    audit(db, actor, 'user.2fa.enabled', 'user', uid)
    return {'ok': True, 'totp_enabled': True}

@app.post('/api/admin/users/{uid}/2fa/reset')
def admin_reset_user_2fa(uid: int, db: Session = Depends(get_db), actor: User = Depends(admin)):
    target = db.get(User, uid)
    if not target:
        raise HTTPException(404, 'User not found')
    ensure_can_manage_user(actor, target)
    require_user_target_permission(actor, target, 'users.manage_2fa')
    target.totp_secret = None
    target.totp_enabled = False
    db.commit()
    audit(db, actor, 'user.2fa.reset', 'user', uid)
    return {'ok': True, 'totp_enabled': False, 'username': target.username}

@app.get('/api/admin/users')
def list_users(db: Session = Depends(get_db), actor: User = Depends(admin)):
    require_any_permission(actor, 'users.create_employee','users.create_admin','users.manage_status','users.delete','users.reset_password','users.manage_team','users.manage_2fa','customers.assign')
    query = db.query(User)
    if actor.role != 'superadmin':
        query = query.filter(User.role != 'superadmin')
    return [{'id':u.id,'public_id':u.public_id,'username':(u.username[len(f'deleted_{u.id}_'):] if u.username.startswith(f'deleted_{u.id}_') else u.username),'deleted':u.username.startswith(f'deleted_{u.id}_'),'role':u.role,'team_id':u.team_id,'active':u.active,'totp_enabled':u.totp_enabled,'created_at':u.created_at.isoformat(),'last_seen':u.last_seen.isoformat() if u.last_seen else None,'created_by_user_id':u.created_by_user_id,'permissions':user_permissions(u),'plan_tier':u.plan_tier or 'PROFESSIONAL','expires_at':u.expires_at.isoformat() if u.expires_at else None,'expired_locked':bool(u.expired_locked),
             **({'telegram_account_limit':u.telegram_account_limit,'employee_account_limit':u.employee_account_limit,
                 'admin_account_limit':u.admin_account_limit,
                 'telegram_accounts_created':db.query(TgAccount).filter_by(created_by_user_id=u.id).count(),
                 'employees_created':db.query(User).filter(User.created_by_user_id==u.id,User.role.in_(['employee','chatting','finding','online_service'])).count(),
                 'admins_created':db.query(User).filter_by(created_by_user_id=u.id,role='admin').count()} if actor.role == 'superadmin' else {})} for u in query.order_by(User.id).all()]

@app.post('/api/admin/users')
def create_user(data: UserIn, request: Request, db: Session = Depends(get_db), actor: User = Depends(admin)):
    username = data.username.strip()
    if data.role == 'admin':
        require_permission(actor, 'users.create_admin')
    else:
        require_permission(actor, 'users.create_employee')
    if data.role == 'admin':
        _enforce_admin_quota(db, actor, 'admin')
    else:
        _enforce_admin_quota(db, actor, 'employee')
    if not username or len(username) > 80:
        raise HTTPException(400, 'Username must contain 1 to 80 characters')
    invalid_permissions=sorted(set(data.permissions)-ADMIN_PERMISSION_KEYS)
    if invalid_permissions:
        raise HTTPException(400, 'Unknown permissions: '+', '.join(invalid_permissions))
    if actor.role != 'superadmin' and data.role == 'admin':
        not_delegable = sorted(set(data.permissions) - set(user_permissions(actor)))
        if not_delegable:
            raise HTTPException(403, 'You cannot grant permissions you do not have: ' + ', '.join(not_delegable))
    if data.role not in ('admin', 'employee', 'chatting', 'finding', 'online_service'):
        raise HTTPException(400, 'Role must be Administrator, Chatting, Finding, or Online Service')
    if data.role == 'admin':
        if actor.role == 'superadmin':
            if data.telegram_account_limit not in (5,10,15,20,30,50):
                raise HTTPException(400, 'Telegram account quota must be 5, 10, 15, 20, 30, or 50.')
            if data.employee_account_limit not in (5,20,50):
                raise HTTPException(400, 'Employee account quota must be 5, 20, or 50.')
            if data.admin_account_limit not in (1,5,0):
                raise HTTPException(400, 'Admin account quota must be 1, 5, or unlimited (0).')
            assigned_telegram_limit = data.telegram_account_limit
            assigned_employee_limit = data.employee_account_limit
            assigned_admin_limit = data.admin_account_limit
        else:
            # Delegated administrators cannot view or configure quota controls.
            # New child administrators inherit the creator's limits.
            assigned_telegram_limit = int(actor.telegram_account_limit or 0)
            assigned_employee_limit = int(actor.employee_account_limit or 0)
            assigned_admin_limit = int(actor.admin_account_limit or 0)
    else:
        assigned_telegram_limit = assigned_employee_limit = assigned_admin_limit = 0
    assigned_plan_tier = 'PROFESSIONAL'
    assigned_expires_at = None
    if data.role == 'admin':
        if actor.role == 'superadmin':
            assigned_plan_tier = (data.admin_plan_tier or '').upper()
            if assigned_plan_tier not in ('STARTER', 'PROFESSIONAL', 'ENTERPRISE'):
                raise HTTPException(400, '请选择管理员套餐等级：基础版、专业版或企业版。')
            assigned_expires_at = _admin_expiry_from_input(data.admin_validity, data.admin_expires_at)
        else:
            assigned_plan_tier = (actor.plan_tier or 'PROFESSIONAL').upper()
            assigned_expires_at = actor.expires_at
    if len(data.password) < 10:
        raise HTTPException(400, 'Password must be at least 10 characters')
    if len(data.password.encode('utf-8')) > 72:
        raise HTTPException(400, 'Password must be no more than 72 UTF-8 bytes for the current password-hash algorithm')
    if db.query(User).filter(func.lower(User.username) == username.lower()).first():
        raise HTTPException(409, 'Username already exists (usernames are case-insensitive)')
    resolved_team_id = data.team_id
    if resolved_team_id is None and getattr(data, 'auto_team', True):
        team_name = {'chatting': 'Chatting', 'finding': 'Finding', 'online_service': 'Online Service', 'admin': 'Admin'}.get(data.role)
        if team_name:
            matched_team = db.query(Team).filter(func.lower(Team.name) == team_name.lower()).first()
            # Older deployments may already have the dedicated team named "Service".
            if not matched_team and data.role == 'online_service':
                matched_team = db.query(Team).filter(func.lower(Team.name) == 'service').first()
            resolved_team_id = matched_team.id if matched_team else None
    if resolved_team_id is not None and not db.get(Team, resolved_team_id):
        raise HTTPException(404, 'Team not found')
    try:
        u = User(username=username, public_id=make_public_user_id(db),
                 password_hash=hash_password(data.password), role=data.role,
                 team_id=resolved_team_id, created_by_user_id=actor.id, active=True,
                 permissions=json.dumps(sorted({p for p in data.permissions if p in ADMIN_PERMISSION_KEYS}) if data.role == 'admin' else []),
                  telegram_account_limit=assigned_telegram_limit,
                  employee_account_limit=assigned_employee_limit,
                  admin_account_limit=assigned_admin_limit,
                 plan_tier=assigned_plan_tier, expires_at=assigned_expires_at, expired_locked=False)
        db.add(u)
        db.flush()
        db.commit()
        db.refresh(u)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, 'Username or public user ID already exists. Please retry.') from exc
    except Exception as exc:
        db.rollback()
        print('employee creation failed:', repr(exc))
        raise HTTPException(500, 'Employee account could not be created. Check Railway application logs and database connectivity.') from exc
    audit(db, actor, 'user.create', 'user', u.id)
    from urllib.parse import quote
    base_url = (settings.app_base_url or 'https://xwalletserver-production.up.railway.app').rstrip('/')
    login_prefix = '/admin-login/' if u.role == 'admin' else ('/finding/' if u.role == 'finding' else ('/online-service/' if u.role == 'online_service' else '/login/'))
    login_path = login_prefix + quote(u.username, safe='')
    login_url = base_url + login_path
    return {'id': u.id, 'public_id': u.public_id, 'username': u.username,
            'role': u.role, 'permissions': user_permissions(u), 'login_url': login_url, 'needs_custom_domain': False,
            'plan_tier': u.plan_tier, 'expires_at': u.expires_at.isoformat() if u.expires_at else None}

@app.patch('/api/admin/users/{uid}')
def update_user(uid:int, active:bool, db:Session=Depends(get_db), actor:User=Depends(admin)):
    u=db.get(User,uid)
    if not u: raise HTTPException(404,'User not found')
    require_user_target_permission(actor, u, 'users.manage_status')
    if u.role == 'superadmin':
        raise HTTPException(403, 'You cannot change the status of this administrator account')
    if u.role == 'admin' and actor.role != 'superadmin':
        ensure_can_manage_user(actor, u)
    if u.id == actor.id and not active:
        raise HTTPException(400, 'You cannot disable your own account')
    if active and u.username.startswith(f'deleted_{u.id}_'):
        restored=u.username[len(f'deleted_{u.id}_'):]
        if db.query(User).filter(func.lower(User.username)==restored.lower(), User.id!=u.id).first():
            raise HTTPException(409, 'Cannot restore original username because it is already in use')
        u.username=restored
    u.active=active
    if active and u.role == 'admin' and u.expires_at and _aware_utc(u.expires_at) <= datetime.now(timezone.utc):
        u.expired_locked = True
    if active and u.role == 'admin' and u.expired_locked:
        if actor.role != 'superadmin':
            raise HTTPException(403, 'Only Super Admin can restore an expired administrator account.')
        u.expired_locked = False
        # Preserve a renewed future expiry date configured in the permissions editor.
        if not u.expires_at or _aware_utc(u.expires_at) <= datetime.now(timezone.utc):
            u.expires_at = None
    if not active:
        for session in db.query(PresenceSession).filter_by(user_id=u.id, is_active=True).all():
            session.is_active=False; session.logout_at=datetime.now(timezone.utc)
    db.commit(); audit(db,actor,'user.active','user',uid,str(active)); return {'ok':True,'active':u.active}

@app.put('/api/admin/users/{uid}/permissions')
def update_user_permissions(uid:int, data:UserPermissionsIn, db:Session=Depends(get_db), actor:User=Depends(admin)):
    target=db.get(User,uid)
    if not target: raise HTTPException(404,'User not found')
    if target.role != 'admin': raise HTTPException(400,'Permissions can only be assigned to administrator accounts')
    if actor.role != 'superadmin':
        require_permission(actor, 'users.create_admin')
        if target.created_by_user_id != actor.id:
            raise HTTPException(403,'You can only manage administrator accounts you created')
        if data.admin_plan_tier is not None or data.admin_validity is not None or data.admin_expires_at is not None:
            raise HTTPException(403,'Only the super administrator can change administrator plan and expiry')
    invalid=sorted(set(data.permissions)-ADMIN_PERMISSION_KEYS)
    if invalid: raise HTTPException(400,'Unknown permissions: '+', '.join(invalid))
    if actor.role != 'superadmin':
        not_delegable=sorted(set(data.permissions)-set(user_permissions(actor)))
        if not_delegable:
            raise HTTPException(403,'You cannot grant permissions you do not have: '+', '.join(not_delegable))
    target.permissions=json.dumps(sorted(set(data.permissions)))
    if data.admin_plan_tier is not None:
        tier = str(data.admin_plan_tier).upper().strip()
        if tier not in ('STARTER', 'PROFESSIONAL', 'ENTERPRISE'):
            raise HTTPException(400, '请选择有效的管理员套餐等级。')
        target.plan_tier = tier
        # Keep the account's enforceable quotas in sync with the selected plan.
        # These limits are read by _enforce_admin_quota when this administrator
        # creates subordinate administrators or employees.
        plan_limits = {
            'STARTER': (5, 5, 1),
            'PROFESSIONAL': (20, 20, 5),
            'ENTERPRISE': (50, 50, 0),
        }
        target.telegram_account_limit, target.employee_account_limit, target.admin_account_limit = plan_limits[tier]
    if data.admin_validity is not None or data.admin_expires_at is not None:
        target.expires_at = _admin_expiry_from_input(data.admin_validity or '1m', data.admin_expires_at)
    # A Super Admin permission save is also the explicit recovery action for
    # this administrator. Restore the login flag in the same transaction so
    # a renewed account cannot remain stuck at HTTP 403 after its expiry lock.
    if actor.role == 'superadmin':
        if target.expires_at and _aware_utc(target.expires_at) <= datetime.now(timezone.utc):
            # If the Super Admin only changed permissions on an already-expired
            # account, renew it for one month rather than reactivating an account
            # that would immediately lock itself again.
            target.expires_at = _admin_expiry_from_input('1m', None)
        target.active = True
        target.expired_locked = False
    db.commit(); audit(db,actor,'user.permissions_update','user',uid,','.join(sorted(set(data.permissions))))
    return {'ok':True,'permissions':user_permissions(target),'plan_tier':target.plan_tier or 'PROFESSIONAL','expires_at':target.expires_at.isoformat() if target.expires_at else None,'active':bool(target.active)}

@app.post('/api/admin/users/{uid}/password')
def reset_user_password(uid:int, data:dict, db:Session=Depends(get_db), actor:User=Depends(admin)):
    u=db.get(User,uid)
    password=data.get('password','')
    if not u: raise HTTPException(404,'User not found')
    require_user_target_permission(actor, u, 'users.reset_password')
    if u.role in ('admin','superadmin'):
        ensure_can_manage_user(actor, u)
    if len(password)<10: raise HTTPException(400,'Password must be at least 10 characters')
    u.password_hash=hash_password(password); db.commit(); audit(db,actor,'user.password_reset','user',uid)
    return {'ok':True}

@app.delete('/api/admin/users/{uid}')
def delete_user(uid:int, db:Session=Depends(get_db), actor:User=Depends(admin)):
    u=db.get(User,uid)
    if not u: raise HTTPException(404,'User not found')
    require_user_target_permission(actor, u, 'users.delete')
    if u.id==actor.id: raise HTTPException(400,'Cannot delete yourself')
    if u.role == 'superadmin':
        raise HTTPException(403, 'You cannot delete this administrator account')
    if u.role == 'admin' and actor.role != 'superadmin':
        ensure_can_manage_user(actor, u)
    if not u.username.startswith(f'deleted_{u.id}_'):
        u.username=f'deleted_{u.id}_{u.username}'
    u.active=False
    for session in db.query(PresenceSession).filter_by(user_id=u.id, is_active=True).all():
        session.is_active=False; session.logout_at=datetime.now(timezone.utc)
    db.commit(); audit(db,actor,'user.soft_delete','user',uid); return {'ok':True,'note':'Soft deleted; historical records retained'}

@app.post('/api/admin/teams')
def create_team(data:TeamIn, db:Session=Depends(get_db), actor:User=Depends(admin)):
    require_permission(actor, 'teams.manage')
    if db.query(Team).filter_by(name=data.name).first(): raise HTTPException(409,'Team exists')
    t=Team(name=data.name); db.add(t); db.commit(); db.refresh(t); audit(db,actor,'team.create','team',t.id); return {'id':t.id,'name':t.name}

@app.get('/api/admin/teams')
def list_teams(db:Session=Depends(get_db), actor:User=Depends(admin)):
    require_any_permission(actor, 'teams.manage','users.manage_team','users.create_employee','users.create_admin')
    return [{'id':t.id,'name':t.name} for t in db.query(Team).all()]

@app.patch('/api/admin/users/{uid}/team')
def set_user_team(uid: int, data: dict, db: Session = Depends(get_db), actor: User = Depends(admin)):
    user = db.get(User, uid)
    if not user:
        raise HTTPException(404, 'User not found')
    require_user_target_permission(actor, user, 'users.manage_team')
    if user.role == 'superadmin':
        raise HTTPException(403, 'You cannot change this administrator team')
    if user.role == 'admin' and actor.role != 'superadmin':
        ensure_can_manage_user(actor, user)
    team_id = data.get('team_id')
    if team_id is not None and not db.get(Team, int(team_id)):
        raise HTTPException(404, 'Team not found')
    user.team_id = int(team_id) if team_id is not None else None
    db.commit()
    audit(db, actor, 'user.team_update', 'user', uid, f'team_id={user.team_id}')
    return {'ok': True, 'team_id': user.team_id}

@app.post('/api/admin/telegram/begin')
async def telegram_begin(data:PhoneIn, db:Session=Depends(get_db), actor:User=Depends(admin)):
    require_permission(actor, 'telegram.connect')
    _enforce_admin_quota(db, actor, 'telegram')
    endpoint_trace = uuid.uuid4().hex[:12]
    # Never log the full phone number, code, phone_code_hash, API hash or session.
    print(f'telegram begin endpoint reached [{endpoint_trace}] actor_id={actor.id}')
    try:
        result = await tg.begin_login(data.phone)
        challenge = db.query(TelegramLoginChallenge).filter_by(phone_code_hash=result.get('phone_code_hash')).first()
        if challenge:
            challenge.created_by_user_id = actor.id
            db.commit()
        result['endpoint_trace_id'] = endpoint_trace
        print(
            f"telegram begin endpoint completed [{endpoint_trace}] "
            f"rpc_accepted={bool(result.get('telegram_request_accepted'))} "
            f"response={result.get('telegram_response_type', 'unknown')} "
            f"route={result.get('delivery_type', 'unknown')}"
        )
        return result
    except Exception as e:
        print(f'telegram begin endpoint failed [{endpoint_trace}] {type(e).__name__}: {str(e)[:220]}')
        raise HTTPException(400, str(e))

@app.post('/api/admin/telegram/complete')
async def telegram_complete(data:CodeIn, db:Session=Depends(get_db), actor:User=Depends(admin)):
    require_permission(actor, 'telegram.connect')
    actor_id = actor.id
    challenge = db.query(TelegramLoginChallenge).filter_by(phone_code_hash=data.phone_code_hash).first()
    creator_id = challenge.created_by_user_id if challenge else actor.id
    if actor.role != 'superadmin' and creator_id != actor.id:
        raise HTTPException(403, 'This Telegram login challenge belongs to another administrator.')
    db.close()  # Telegram code/2FA RPCs must not hold a PostgreSQL connection.
    try:
        result=await tg.finish_login(data.phone_code_hash,data.code,data.password,created_by_user_id=creator_id)
        if result.get('account_id'):
            with SessionLocal() as audit_db:
                audit_actor = audit_db.get(User, actor_id)
                if audit_actor:
                    audit(audit_db,audit_actor,'telegram.account.connect','telegram_account',result['account_id'])
        return result
    except Exception as e: raise HTTPException(400,str(e))

@app.get('/api/admin/app-url')
def admin_app_url(actor: User = Depends(admin)):
    require_permission(actor, 'users.create_employee')
    return {'base_url': (settings.app_base_url or 'https://xwalletserver-production.up.railway.app').rstrip('/')}

@app.get('/api/admin/telegram/accounts')
def telegram_accounts(db:Session=Depends(get_db), actor:User=Depends(admin)):
    require_customer_assignment_access(actor)
    rows = db.query(TgAccount).order_by(TgAccount.id).all()
    owner_ids = {a.assigned_user_id for a in rows if a.assigned_user_id}
    owners = {u.id: u for u in db.query(User).filter(User.id.in_(owner_ids)).all()} if owner_ids else {}
    counts = dict(db.query(Customer.account_id, func.count(Customer.id)).group_by(Customer.account_id).all())
    allocation_totals = dict(
        db.query(Customer.account_id, func.count(Customer.id))
        .filter(Customer.is_saved_messages.is_(False))
        .group_by(Customer.account_id).all()
    )
    assigned_counts = dict(
        db.query(Customer.account_id, func.count(func.distinct(Assignment.customer_id)))
        .join(Assignment, Assignment.customer_id == Customer.id)
        .filter(Assignment.active.is_(True), Customer.is_saved_messages.is_(False))
        .group_by(Customer.account_id).all()
    )
    return [{'id':a.id,'label':a.label,'phone_masked':a.phone_masked,'status':a.status,
             'created_at':utc_iso(a.created_at),'customer_count':counts.get(a.id,0),
             'assigned_customer_count':assigned_counts.get(a.id,0),
             'unassigned_customer_count':max(0, allocation_totals.get(a.id,0)-assigned_counts.get(a.id,0)),
             'assigned_user_id':a.assigned_user_id,
             'assigned_username':owners[a.assigned_user_id].username if a.assigned_user_id in owners else None,
             'deleted': a.status == 'deleted'}
            for a in rows]

@app.put('/api/admin/telegram/accounts/{account_id}/owner')
def set_telegram_account_owner(account_id: int, data: dict, db: Session = Depends(get_db), actor: User = Depends(admin)):
    require_permission(actor, 'telegram.connect')
    account = db.get(TgAccount, account_id)
    if not account or account.status == 'deleted':
        raise HTTPException(404, 'Telegram account not found')
    raw_owner = data.get('user_id')
    owner = db.get(User, int(raw_owner)) if raw_owner not in (None, '', 0, '0') else None
    if raw_owner not in (None, '', 0, '0'):
        if not owner or not owner.active or owner.role not in ('employee','chatting','finding','online_service'):
            raise HTTPException(400, 'Choose an active employee account (Chatting or Finding)')
        if actor.role != 'superadmin' and owner.role == 'admin':
            raise HTTPException(403, 'Administrators cannot assign Telegram accounts to administrator accounts')
    account.assigned_user_id = owner.id if owner else None
    db.commit()
    audit(db, actor, 'telegram.account.owner_update', 'telegram_account', account_id,
          f'assigned_user_id={account.assigned_user_id}')
    return {'ok': True, 'assigned_user_id': account.assigned_user_id,
            'assigned_username': owner.username if owner else None}

@app.post('/api/admin/telegram/accounts/{account_id}/reconnect')
async def reconnect_telegram_account(account_id: int, db: Session = Depends(get_db), actor: User = Depends(admin)):
    require_permission(actor, 'telegram.connect')
    account = db.get(TgAccount, account_id)
    if not account or account.status == 'deleted':
        raise HTTPException(404, 'Telegram account not found.')
    if not account.session_ciphertext:
        raise HTTPException(409, 'No saved Telegram session. Use the normal Telegram login flow to authorize this account again.')
    db.close()
    try:
        client = await tg._ensure_saved_messages_client(account_id)
        if not client or not client.is_connected():
            raise RuntimeError('Telegram session could not be reconnected.')
        return {'ok': True, 'status': 'connected', 'account_id': account_id}
    except Exception as exc:
        raise HTTPException(502, 'Telegram reconnect failed: ' + str(exc)[:220])

@app.post('/api/admin/telegram/accounts/{account_id}/disconnect')
async def disconnect_telegram_account(account_id: int, db: Session = Depends(get_db), actor: User = Depends(admin)):
    """Disconnect Telegram without holding a DB connection during network teardown."""
    require_permission(actor, 'telegram.connect')
    account = db.get(TgAccount, account_id)
    if not account or account.status == 'deleted':
        raise HTTPException(404, 'Telegram account not found.')
    actor_id = actor.id
    db.close()
    client = tg._clients.pop(account_id, None)
    if client:
        try:
            if client.is_connected():
                await asyncio.wait_for(client.disconnect(), timeout=10)
        except Exception as exc:
            print('telegram account disconnect:', account_id, type(exc).__name__)
    _TELEGRAM_PROFILE_CACHE.pop(account_id, None)
    _TELEGRAM_DIALOG_CACHE.pop(account_id, None)
    with SessionLocal() as write_db:
        row = write_db.get(TgAccount, account_id)
        if row and row.status != 'deleted':
            row.status = 'disconnected'
            audit_actor = write_db.get(User, actor_id)
            if audit_actor:
                audit(write_db, audit_actor, 'telegram.account.disconnect', 'telegram_account', account_id,
                      'session retained; customer and message history preserved')
            else:
                write_db.commit()
    return {'ok': True, 'status': 'disconnected', 'history_preserved': True}

@app.delete('/api/admin/telegram/accounts/{account_id}')
async def delete_telegram_account(account_id: int, db: Session = Depends(get_db), actor: User = Depends(superadmin)):
    """Revoke account credentials while preserving customer and message history."""
    account = db.get(TgAccount, account_id)
    if not account or account.status == 'deleted':
        raise HTTPException(404, 'Telegram account not found or already deleted.')
    actor_id = actor.id
    db.close()
    client = tg._clients.pop(account_id, None)
    if client:
        try:
            if client.is_connected():
                await asyncio.wait_for(client.disconnect(), timeout=10)
        except Exception as exc:
            print('telegram account delete disconnect:', account_id, type(exc).__name__)
    _TELEGRAM_ACCOUNT_AVATAR_CACHE.pop(account_id, None)
    _TELEGRAM_PROFILE_CACHE.pop(account_id, None)
    _TELEGRAM_DIALOG_CACHE.pop(account_id, None)
    with SessionLocal() as write_db:
        row = write_db.get(TgAccount, account_id)
        if not row or row.status == 'deleted':
            raise HTTPException(404, 'Telegram account not found or already deleted.')
        row.session_ciphertext = ''
        row.status = 'deleted'
        row.assigned_user_id = None
        audit_actor = write_db.get(User, actor_id)
        if audit_actor:
            audit(write_db, audit_actor, 'telegram.account.delete', 'telegram_account', account_id,
                  'credentials erased; customer/message/history rows retained')
        else:
            write_db.commit()
    return {'ok': True, 'deleted': True, 'history_preserved': True}

@app.post('/api/admin/telegram/accounts/{account_id}/sync')
async def admin_sync_telegram_account(account_id: int, db: Session = Depends(get_db), actor: User = Depends(admin)):
    require_permission(actor, 'telegram.sync')
    account = db.get(TgAccount, account_id)
    if not account or account.status == 'deleted':
        raise HTTPException(404, 'Telegram account not found')
    client = tg._clients.get(account_id)
    if not client or not client.is_connected():
        raise HTTPException(409, 'Telegram account is still restoring or disconnected. Wait for restore to finish, then retry.')
    actor_id = actor.id
    db.close()
    queued = tg.queue_account_sync(account_id, sync_messages=True)
    with SessionLocal() as write_db:
        audit_actor = write_db.get(User, actor_id)
        if audit_actor:
            audit(write_db, audit_actor, 'telegram.account.sync.queued', 'telegram_account', account_id,
                  'sync_messages=True')
    with SessionLocal() as count_db:
        count = count_db.query(Customer).filter_by(account_id=account_id).count()
    return {'ok': True, **queued, 'customer_count': count,
            'message': 'Telegram sync queued. Dialog/customer indexing runs before history import.'}

@app.get('/api/admin/telegram/accounts/{account_id}/sync-status')
def admin_telegram_sync_status(account_id: int, actor: User = Depends(admin)):
    if actor.role != 'superadmin' and not ({'telegram.connect','telegram.sync'} & set(user_permissions(actor))):
        raise HTTPException(403, 'Missing Telegram account permission')
    return tg.account_sync_status(account_id)

@app.get('/api/admin/telegram/sync-status')
def admin_telegram_sync_status_all(db: Session = Depends(get_db), actor: User = Depends(admin)):
    if actor.role != 'superadmin' and not ({'telegram.connect','telegram.sync'} & set(user_permissions(actor))):
        raise HTTPException(403, 'Missing Telegram account permission')
    rows = db.query(TgAccount).filter(TgAccount.status != 'deleted').order_by(TgAccount.id).all()
    return {
        'restore_running': bool(getattr(app.state, 'telegram_restore_task', None) and not app.state.telegram_restore_task.done()),
        'clients_restored': len(tg._clients),
        'accounts': [
            {'account_id': row.id, 'status': row.status,
             'client_connected': bool(tg._clients.get(row.id) and tg._clients[row.id].is_connected()),
             **tg.account_sync_status(row.id)}
            for row in rows
        ]
    }

@app.get('/api/admin/telegram/accounts/{account_id}/profile')
async def admin_telegram_account_profile(account_id: int, actor: User = Depends(admin), refresh: bool = False):
    """Return a cached Telegram profile; never fan out unbounded Telegram requests."""
    if actor.role != 'superadmin' and not ({'telegram.connect','telegram.sync'} & set(user_permissions(actor))):
        raise HTTPException(403, 'Missing Telegram account permission')

    now_ts = time.time()
    cached = _TELEGRAM_PROFILE_CACHE.get(account_id)
    if not refresh and cached and now_ts - cached[0] < _TELEGRAM_PROFILE_CACHE_TTL:
        return dict(cached[1])

    # Read the account label in a short-lived DB session, then release the
    # connection before any Telegram network call.
    try:
        with SessionLocal() as db:
            account = db.get(TgAccount, account_id)
            if not account or account.status == 'deleted':
                raise HTTPException(404, 'Telegram account not found.')
            saved_label = account.label or ''
    except HTTPException:
        raise
    except Exception as exc:
        print(f'telegram account profile database lookup failed account_id={account_id}: {type(exc).__name__}: {str(exc)[:240]}')
        raise HTTPException(503, '无法读取 Telegram 账号数据库记录。请检查 Railway 数据库迁移日志后重试。')

    client = tg._clients.get(account_id)
    if not client or not client.is_connected():
        raise HTTPException(409, 'Telegram account is not connected.')

    lock = _TELEGRAM_PROFILE_LOCKS.setdefault(account_id, asyncio.Lock())
    async with lock:
      async with _TELEGRAM_PROFILE_SEMAPHORE:
        # Recheck after waiting for a slot; another request may have populated it.
        now_ts = time.time()
        cached = _TELEGRAM_PROFILE_CACHE.get(account_id)
        if not refresh and cached and now_ts - cached[0] < _TELEGRAM_PROFILE_CACHE_TTL:
            return dict(cached[1])

        try:
            me = await asyncio.wait_for(client.get_me(), timeout=15)
        except asyncio.TimeoutError:
            raise HTTPException(504, 'Telegram profile request timed out. Try Refresh profile again.')
        except Exception as exc:
            print('telegram profile get_me failed:', account_id, repr(exc))
            raise HTTPException(502, 'Telegram profile is temporarily unavailable. Try again shortly.')

        name = ' '.join(filter(None, [getattr(me, 'first_name', ''), getattr(me, 'last_name', '')])).strip()
        if name and saved_label != name[:120]:
            try:
                with SessionLocal() as db:
                    account = db.get(TgAccount, account_id)
                    if account and account.status != 'deleted':
                        account.label = name[:120]
                        db.commit()
            except Exception as exc:
                print('telegram profile label update failed:', account_id, repr(exc))

        # Persist the photo on the Railway volume so it survives process restarts.
        avatar_path = os.path.join(UPLOAD_ROOT, f'tg_account_{account_id}_avatar.jpg')
        avatar_available = os.path.isfile(avatar_path) or account_id in _TELEGRAM_ACCOUNT_AVATAR_CACHE
        if not avatar_available:
            try:
                saved_photo = await asyncio.wait_for(
                    client.download_profile_photo(me, file=avatar_path), timeout=12
                )
                avatar_available = bool(saved_photo and os.path.isfile(avatar_path))
            except Exception as exc:
                # Keep a memory fallback for deployments whose volume is full/read-only.
                print('telegram account avatar sync:', account_id, repr(exc))
                try:
                    photo_bytes = await asyncio.wait_for(
                        client.download_profile_photo(me, file=bytes), timeout=8
                    )
                    if photo_bytes:
                        _TELEGRAM_ACCOUNT_AVATAR_CACHE[account_id] = photo_bytes
                        avatar_available = True
                except Exception as fallback_exc:
                    print('telegram account avatar memory fallback:', account_id, repr(fallback_exc))

        profile = {
            'id': getattr(me, 'id', None),
            'name': name or saved_label or str(account_id),
            'username': getattr(me, 'username', '') or '',
            'phone': getattr(me, 'phone', '') or '',
            'avatar_available': avatar_available,
            'avatar_url': f'/api/admin/telegram/accounts/{account_id}/avatar' if avatar_available else None
        }
        _TELEGRAM_PROFILE_CACHE[account_id] = (time.time(), profile)
        return dict(profile)

@app.get('/api/admin/telegram/accounts/{account_id}/avatar')
def admin_telegram_account_avatar(account_id: int, actor: User = Depends(admin)):
    if actor.role != 'superadmin' and not ({'telegram.connect','telegram.sync'} & set(user_permissions(actor))): raise HTTPException(403, 'Missing Telegram account permission')
    photo = _TELEGRAM_ACCOUNT_AVATAR_CACHE.get(account_id)
    if photo:
        return Response(content=photo, media_type='image/jpeg',
                        headers={'Cache-Control': 'no-store, max-age=0'})
    path = os.path.join(UPLOAD_ROOT, f'tg_account_{account_id}_avatar.jpg')
    if os.path.isfile(path):
        return FileResponse(path, media_type='image/jpeg',
                            headers={'Cache-Control': 'no-store, max-age=0'})
    raise HTTPException(404, 'Telegram avatar is not cached. Refresh the connected account profile.')

@app.get('/api/admin/customers')
def admin_customers(account_id:int|None=None, db:Session=Depends(get_db), actor:User=Depends(admin)):
    require_customer_assignment_access(actor)
    q = db.query(Customer)
    if account_id is not None:
        q = q.filter(Customer.account_id == account_id)
    rows = q.order_by(Customer.account_id, Customer.real_name, Customer.real_username).all()
    customer_ids = [c.id for c in rows]
    assignments_by_customer = {}
    users_by_id = {}
    if customer_ids:
        active_assignments = db.query(Assignment).filter(
            Assignment.customer_id.in_(customer_ids), Assignment.active.is_(True)
        ).all()
        user_ids = {a.user_id for a in active_assignments}
        if user_ids:
            users_by_id = {u.id: u for u in db.query(User).filter(User.id.in_(user_ids)).all()}
        for assignment in active_assignments:
            user = users_by_id.get(assignment.user_id)
            if user:
                assignments_by_customer.setdefault(assignment.customer_id, []).append(
                    {'user_id': user.public_id, 'username': user.username}
                )
    return [{
        'id': c.id,
        'alias': c.alias or c.real_name or ('@' + c.real_username if c.real_username else 'Telegram User'),
        'telegram_username': c.real_username,
        'telegram_user_id': c.telegram_peer_id,
        'name': c.real_name,
        'phone': c.phone,
        'account_id': c.account_id,
        'avatar_available': bool(c.avatar_path and os.path.isfile(os.path.join(UPLOAD_ROOT, c.avatar_path))),
        'dialog_folder': c.dialog_folder,
        'is_archived': c.dialog_folder == 1,
        'is_saved_messages': bool(c.is_saved_messages),
        'assigned_to': assignments_by_customer.get(c.id, [])
    } for c in rows]

async def _customer_avatar_response(cid: int, customer: Customer):
    """Return a shared customer avatar, recovering it from its owning Telegram account."""
    placeholder_svg = """<svg xmlns="http://www.w3.org/2000/svg" width="160" height="160" viewBox="0 0 160 160"><rect width="160" height="160" rx="80" fill="#26364d"/><circle cx="80" cy="61" r="29" fill="#91a4bd"/><path d="M25 145c5-30 26-46 55-46s50 16 55 46" fill="#91a4bd"/></svg>"""
    placeholder_headers = {
        'Cache-Control': 'no-store, max-age=0',
        'X-Avatar-Placeholder': '1'
    }

    # The same persistent file is served to administrators and assigned employees.
    # Do not serve stale, empty, or non-image files left by interrupted downloads.
    if customer.avatar_path:
        try:
            cached_path = safe_upload_path(customer.avatar_path)
            valid_cached_avatar = False
            if os.path.isfile(cached_path) and os.path.getsize(cached_path) > 16:
                with open(cached_path, 'rb') as avatar_file:
                    signature = avatar_file.read(16)
                valid_cached_avatar = (
                    signature.startswith(b'\xff\xd8\xff') or
                    signature.startswith(b'\x89PNG\r\n\x1a\n') or
                    signature.startswith((b'GIF87a', b'GIF89a')) or
                    (signature.startswith(b'RIFF') and signature[8:12] == b'WEBP')
                )
            if valid_cached_avatar:
                return FileResponse(
                    cached_path,
                    media_type=mimetypes.guess_type(cached_path)[0] or 'image/jpeg',
                    headers={'Cache-Control': 'private, max-age=300'}
                )
            # Clear only the broken avatar pointer; customer/chat data is untouched.
            try:
                if os.path.isfile(cached_path):
                    os.remove(cached_path)
            except OSError:
                pass
            with SessionLocal() as write_db:
                row = write_db.get(Customer, cid)
                if row and row.avatar_path == customer.avatar_path:
                    row.avatar_path = ''
                    write_db.commit()
        except (HTTPException, OSError, ValueError):
            pass

    account_id = int(customer.account_id)
    client = tg._clients.get(account_id)
    peer_id = str(customer.telegram_peer_id or '')
    entity = None

    if client and client.is_connected() and peer_id and re.fullmatch(r'-?\d+', peer_id):
        # A bare PeerUser(id) is insufficient when the user is not in Telethon's
        # in-memory entity cache. Use the access_hash stored for this account.
        access_hash = str(getattr(customer, 'telegram_access_hash', '') or '')
        if int(peer_id) > 0 and re.fullmatch(r'-?\d+', access_hash):
            try:
                entity = tg.types.InputPeerUser(
                    user_id=int(peer_id),
                    access_hash=int(access_hash)
                )
            except (TypeError, ValueError):
                entity = None

        # Resolve non-user peers and older records through this account's dialogs.
        if entity is None:
            try:
                dialogs = await _cached_telegram_dialogs(account_id, client)
                target_id = int(peer_id)
                match = next((item for item in dialogs if int(getattr(item, 'id', 0)) == target_id), None)
                if match is not None:
                    entity = match.entity
            except Exception as exc:
                print('customer avatar dialog lookup:', cid, account_id, type(exc).__name__)

        if entity is not None:
            try:
                avatar_stub = SimpleNamespace(telegram_peer_id=peer_id, avatar_path='')
                saved = await asyncio.wait_for(
                    tg.save_avatar(account_id, avatar_stub, entity), timeout=20
                )
                if saved and avatar_stub.avatar_path:
                    with SessionLocal() as write_db:
                        row = write_db.get(Customer, cid)
                        if row:
                            row.avatar_path = avatar_stub.avatar_path
                            write_db.commit()
                    recovered_path = safe_upload_path(avatar_stub.avatar_path)
                    return FileResponse(
                        recovered_path,
                        media_type=mimetypes.guess_type(recovered_path)[0] or 'image/jpeg',
                        headers={'Cache-Control': 'private, max-age=300'}
                    )
            except Exception as exc:
                print('customer avatar recovery:', cid, account_id, type(exc).__name__)

    # No photo/offline/unavailable photo is a normal state, not an HTTP 404.
    return Response(content=placeholder_svg, media_type='image/svg+xml', headers=placeholder_headers)

@app.get('/api/admin/customers/{cid}/avatar')
async def admin_customer_avatar(cid:int, db:Session=Depends(get_db), actor:User=Depends(admin)):
    require_customer_assignment_access(actor)
    c=db.get(Customer,cid)
    if not c: raise HTTPException(404,'Customer not found')
    snapshot = SimpleNamespace(id=c.id, account_id=c.account_id, telegram_peer_id=c.telegram_peer_id, telegram_access_hash=c.telegram_access_hash, avatar_path=c.avatar_path)
    db.close()
    try:
        return await _customer_avatar_response(cid, snapshot)
    except Exception as exc:
        print('admin customer avatar endpoint failed:', cid, type(exc).__name__, str(exc)[:180])
        fallback = b'<svg xmlns="http://www.w3.org/2000/svg" width="160" height="160" viewBox="0 0 160 160"><rect width="160" height="160" rx="80" fill="#26364d"/><circle cx="80" cy="61" r="29" fill="#91a4bd"/><path d="M25 145c5-30 26-46 55-46s50 16 55 46" fill="#91a4bd"/></svg>'
        return Response(content=fallback, media_type='image/svg+xml', headers={'Cache-Control':'no-store','X-Avatar-Placeholder':'1'})

def clear_employee_archive_on_assignment(db: Session, customer_id: int, employee_id: int):
    """A newly assigned conversation must return to the employee's Chatting inbox."""
    state = db.query(CustomerUserState).filter_by(
        customer_id=customer_id, user_id=employee_id
    ).first()
    if state and state.is_archived:
        state.is_archived = False
        state.updated_at = datetime.now(timezone.utc)


@app.get('/api/admin/assignment-users')
def assignment_users(db: Session = Depends(get_db), actor: User = Depends(admin)):
    require_customer_assignment_access(actor)
    rows=db.query(User).filter(
        User.active.is_(True),
        User.role.in_(['employee','chatting','finding','online_service'])
    ).order_by(User.username).all()
    return [{'id':u.id,'public_id':u.public_id,'username':u.username,'role':u.role,'active':u.active} for u in rows]


def require_customer_assignment_access(actor: User):
    # Customer assignment/recovery is an administrator responsibility, not a
    # quota-limited resource. Both administrator roles have the same access.
    if actor.role not in ('superadmin', 'admin'):
        raise HTTPException(403, 'Administrator only')


def validate_customer_assignment_target(actor: User, target: User):
    # Both administrator roles can assign to any active employee destination.
    # Team membership is intentionally not checked and no assignment quota is
    # applied. Administrator accounts themselves cannot receive customers.
    if target.role not in ('employee', 'chatting', 'finding', 'online_service'):
        raise HTTPException(400, 'Customers can only be assigned to active employee accounts, not administrator accounts.')

@app.post('/api/admin/assign')
def assign(data:AssignIn, db:Session=Depends(get_db), actor:User=Depends(admin)):
    require_customer_assignment_access(actor)
    # Lock the customer row so concurrent Super Admin/Admin requests cannot
    # create two active owners for the same conversation.
    c=db.query(Customer).filter(Customer.id == data.customer_id).with_for_update().first()
    u=db.get(User,data.user_id)
    if c and c.is_saved_messages: raise HTTPException(403, 'Saved Messages is private to administrators and cannot be assigned to employees.')
    if not c or not u or not u.active: raise HTTPException(404,'Customer or active user not found')
    validate_customer_assignment_target(actor, u)
    active=db.query(Assignment).filter_by(customer_id=c.id,active=True).all()
    if active:
        if len(active) == 1 and active[0].user_id == u.id:
            return {'ok':True,'already_assigned':True,'history_preserved':True,'customer_id':c.id,'user_id':u.id,'public_user_id':u.public_id,'username':u.username,'assignment_id':active[0].id}
        owner_ids={a.user_id for a in active}
        owners=db.query(User).filter(User.id.in_(owner_ids)).all()
        owner_names=', '.join(x.username for x in owners) or 'another employee'
        raise HTTPException(409, f'This customer is already assigned to {owner_names}. Unassign it before assigning to another employee.')
    assignment=Assignment(customer_id=c.id,user_id=u.id,assigned_by=actor.id,active=True); db.add(assignment); db.flush()
    clear_employee_archive_on_assignment(db, c.id, u.id)
    db.add(InboxNotification(user_id=u.id, kind='customer_assigned', title='New customer assigned', body=f'A customer conversation has been assigned to you: {c.alias or ("Customer #"+str(c.id))}. Please open Chat Workspace.', customer_id=c.id))
    db.commit(); audit(db,actor,'customer.assign','customer',c.id,f'to_user={u.id}'); return {'ok':True,'already_assigned':False,'history_preserved':True,'customer_id':c.id,'user_id':u.id,'public_user_id':u.public_id,'username':u.username,'assignment_id':assignment.id}

@app.post('/api/admin/assign/bulk')
def bulk_assign(data:BulkAssignIn, db:Session=Depends(get_db), actor:User=Depends(admin)):
    require_customer_assignment_access(actor)
    u=db.get(User,data.user_id)
    if not u or not u.active: raise HTTPException(404,'Active user not found')
    validate_customer_assignment_target(actor, u)
    ids=list(dict.fromkeys(int(cid) for cid in data.customer_ids))
    if not ids: raise HTTPException(400, 'Select at least one customer')
    # No arbitrary assignment quota. Lock all selected customer rows in a
    # stable order to serialize concurrent bulk/single assignment requests.
    selected=db.query(Customer).filter(Customer.id.in_(ids)).order_by(Customer.id).with_for_update().all()
    if any(c.is_saved_messages for c in selected): raise HTTPException(403, 'Saved Messages cannot be assigned to employees.')
    if len(selected) != len(ids) or any(c.account_id != data.account_id for c in selected):
        raise HTTPException(400, 'Every selected customer must belong to the currently selected Telegram account')
    active_rows=db.query(Assignment).filter(Assignment.customer_id.in_(ids),Assignment.active.is_(True)).all()
    by_customer={}
    for row in active_rows: by_customer.setdefault(row.customer_id,[]).append(row)
    conflicts=[]
    for cid, rows in by_customer.items():
        if len(rows)>1 or any(row.user_id != u.id for row in rows): conflicts.append(cid)
    if conflicts:
        raise HTTPException(409, f'{len(conflicts)} selected customer(s) are already assigned to another employee. Unassign them first.')
    created=0
    for c in selected:
        if by_customer.get(c.id):
            continue  # Already assigned to this employee; do not duplicate it.
        db.add(Assignment(customer_id=c.id,user_id=u.id,assigned_by=actor.id,active=True))
        clear_employee_archive_on_assignment(db, c.id, u.id)
        db.add(InboxNotification(user_id=u.id, kind='customer_assigned', title='New customer assigned', body=f'A customer conversation has been assigned to you: {c.alias or ("Customer #"+str(c.id))}. Please open Chat Workspace.', customer_id=c.id))
        created+=1
    db.commit(); audit(db,actor,'customer.bulk_assign','user',u.id,f'count={created}'); return {'ok':True,'count':created,'already_assigned':len(ids)-created}

@app.post('/api/admin/revoke/{customer_id}')
def revoke(customer_id:int, db:Session=Depends(get_db), actor:User=Depends(admin)):
    require_customer_assignment_access(actor)
    rows=db.query(Assignment).filter_by(customer_id=customer_id,active=True).all()
    for a in rows: a.active=False; a.revoked_at=datetime.now(timezone.utc)
    db.commit(); audit(db,actor,'customer.revoke','customer',customer_id); return {'ok':True,'revoked':len(rows),'history_preserved':True}

@app.get('/api/notifications')
def get_notifications(db: Session = Depends(get_db), user: User = Depends(current_user)):
    rows = db.query(InboxNotification).filter_by(user_id=user.id, is_read=False).order_by(desc(InboxNotification.id)).limit(30).all()
    return [{'id':n.id,'kind':n.kind,'title':n.title,'body':n.body,'customer_id':n.customer_id,'created_at':utc_iso(n.created_at)} for n in rows]

@app.post('/api/notifications/read')
def mark_notifications_read(data: dict, db: Session = Depends(get_db), user: User = Depends(current_user)):
    ids = [int(v) for v in (data.get('ids') or []) if str(v).isdigit()][:100]
    if ids:
        db.query(InboxNotification).filter(InboxNotification.user_id==user.id, InboxNotification.id.in_(ids)).update({InboxNotification.is_read: True}, synchronize_session=False)
        db.commit()
    return {'ok': True, 'count': len(ids)}

@app.get('/api/my/telegram-accounts')
def my_telegram_accounts(db: Session = Depends(get_db), user: User = Depends(current_user)):
    # Employees can only see account records explicitly bound to their own user.
    if user.role in ('superadmin', 'admin'):
        raise HTTPException(403, 'This endpoint is for employee workspaces only')
    rows = db.query(TgAccount).filter(
        TgAccount.assigned_user_id == user.id,
        TgAccount.status != 'deleted'
    ).order_by(TgAccount.id).all()
    return [{'id': a.id, 'label': a.label, 'phone_masked': a.phone_masked, 'status': a.status}
            for a in rows]

@app.get('/api/inbox')
def inbox(filter:str='all', employee_id:int|None=None, account_id:int|None=None,
          db:Session=Depends(get_db), user:User=Depends(current_user)):
    q = db.query(Customer)
    # When an administrator selects an employee, show only customers with
    # an active customer-level assignment to that employee. Telegram account
    # binding alone must never expose every customer under the account.
    if user.role == 'superadmin' and employee_id is None:
        # Keep the super-admin workspace empty until an employee is selected;
        # never mix every employee's Telegram conversations into one inbox.
        return []
    if employee_id is not None:
        if user.role not in ('superadmin', 'admin'):
            raise HTTPException(403, 'Only administrators can inspect another employee inbox')
        target = db.query(User).filter(User.id == employee_id).first()
        if not target or target.role not in ('employee', 'chatting', 'finding', 'online_service'):
            raise HTTPException(404, 'Employee account not found')
        assigned_ids = [row[0] for row in db.query(Assignment.customer_id).filter(
            Assignment.user_id == target.id,
            Assignment.active.is_(True)
        ).all()]
        account_ids = [row[0] for row in db.query(TgAccount.id).filter(
            TgAccount.assigned_user_id == target.id,
            TgAccount.status != 'deleted'
        ).all()]
        employee_terms = []
        if assigned_ids:
            employee_terms.append(Customer.id.in_(assigned_ids))
        # Preserve the employee's existing Saved Messages row while keeping
        # all ordinary customer conversations assignment-scoped.
        if account_ids:
            employee_terms.append(and_(
                Customer.is_saved_messages.is_(True),
                Customer.account_id.in_(account_ids)
            ))
        q = q.filter(or_(*employee_terms) if employee_terms else False)
        if account_id is not None:
            if account_id not in account_ids:
                raise HTTPException(403, 'This Telegram account is not assigned to the selected employee')
            q = q.filter(Customer.account_id == account_id)
    elif user.role in ('superadmin', 'admin') and account_id is not None:
        account = db.query(TgAccount).filter(TgAccount.id == account_id, TgAccount.status != 'deleted').first()
        if not account:
            raise HTTPException(404, 'Telegram account not found')
        q = q.filter(Customer.account_id == account_id)
    elif user.role not in ('superadmin', 'admin'):
        # Employee inbox visibility must match can_access(): ordinary customers
        # require an active customer-level assignment. A bound Telegram account
        # only controls the selector and must not expose every customer in it.
        account_rows = db.query(TgAccount.id).filter(
            TgAccount.assigned_user_id == user.id, TgAccount.status != 'deleted'
        ).all()
        account_ids = [row[0] for row in account_rows]
        if account_id is not None and account_id not in account_ids:
            raise HTTPException(403, 'This Telegram account is not assigned to your employee account')

        assigned_ids = [row[0] for row in db.query(Assignment.customer_id).filter(
            Assignment.user_id == user.id,
            Assignment.active.is_(True)
        ).all()]
        access_terms = []
        if assigned_ids:
            access_terms.append(Customer.id.in_(assigned_ids))
        saved_messages_scope = account_ids
        if account_id is not None:
            saved_messages_scope = [account_id]
        if saved_messages_scope:
            access_terms.append(and_(
                Customer.is_saved_messages.is_(True),
                Customer.account_id.in_(saved_messages_scope)
            ))
        q = q.filter(or_(*access_terms) if access_terms else False)
        if account_id is not None:
            # The selector narrows the employee's assigned customers to one
            # bound account; it never grants access to unassigned conversations.
            q = q.filter(
                or_(
                    and_(Customer.id.in_(assigned_ids), Customer.account_id == account_id)
                    if assigned_ids else False,
                    and_(Customer.is_saved_messages.is_(True), Customer.account_id == account_id)
                )
            )

    customers = q.all()
    if not customers:
        return []

    customer_ids = [c.id for c in customers]
    # Batch fetch latest messages, shared Business Labels and employee read states.
    latest_times = db.query(
        Message.customer_id.label('customer_id'),
        func.max(Message.sent_at).label('last_sent_at')
    ).filter(Message.customer_id.in_(customer_ids)).group_by(Message.customer_id).subquery()
    latest_rows = db.query(Message).join(
        latest_times,
        and_(Message.customer_id == latest_times.c.customer_id,
             Message.sent_at == latest_times.c.last_sent_at)
    ).order_by(Message.sent_at.desc(), Message.id.desc()).all()
    latest_by_customer = {}
    for message in latest_rows:
        latest_by_customer.setdefault(message.customer_id, message)

    business_tags = db.query(Tag).filter(
        Tag.customer_id.in_(customer_ids), Tag.key == 'Business Label', Tag.scope == 'shared'
    ).all()
    business_label_by_customer = {tag.customer_id: tag.value for tag in business_tags}

    # When an administrator is viewing a selected employee, use that employee's
    # read cursor and workspace flags so admin changes are reflected in the employee inbox.
    workspace_owner_id = employee_id if employee_id is not None and user.role in ('superadmin', 'admin') else user.id
    unread_rows = db.query(
        Message.customer_id, func.count(Message.id)
    ).outerjoin(
        ReadState,
        and_(ReadState.customer_id == Message.customer_id, ReadState.user_id == workspace_owner_id)
    ).filter(
        Message.customer_id.in_(customer_ids),
        Message.direction == 'in',
        Message.id > func.coalesce(ReadState.last_read_message_id, 0)
    ).group_by(Message.customer_id).all()
    unread_by_customer = {cid: count for cid, count in unread_rows}
    read_cursor_rows = db.query(
        ReadState.customer_id, ReadState.last_read_message_id
    ).filter(
        ReadState.user_id == workspace_owner_id,
        ReadState.customer_id.in_(customer_ids)
    ).all()
    read_cursor_by_customer = {cid: int(cursor or 0) for cid, cursor in read_cursor_rows}

    state_rows = db.query(CustomerUserState).filter(
        CustomerUserState.user_id == workspace_owner_id, CustomerUserState.customer_id.in_(customer_ids)
    ).all()
    workspace_state = {row.customer_id: row for row in state_rows}
    nickname_tags = db.query(Tag).filter(
        Tag.customer_id.in_(customer_ids), Tag.key == 'Nickname', Tag.scope == 'shared'
    ).all()
    nickname_by_customer = {tag.customer_id: tag.value for tag in nickname_tags}

    result = []
    for customer in customers:
        state = workspace_state.get(customer.id)
        archived = bool(state and state.is_archived)
        if filter == 'archived':
            if not archived:
                continue
        elif archived:
            continue
        last = latest_by_customer.get(customer.id)
        unread = unread_by_customer.get(customer.id, 0)
        if state and state.manual_unread:
            unread = max(1, unread)
        if filter == 'unread' and unread == 0:
            continue
        # Unreplied means the customer sent the latest message AND this
        # signed-in user has already opened/read it. Unread incoming messages
        # belong only in the Unread filter until the employee views them.
        if filter == 'unreplied' and (not last or last.direction != 'in' or unread > 0):
            continue
        result.append({
            **safe_customer(customer, user),
            'alias': nickname_by_customer.get(customer.id) or safe_customer(customer, user)['alias'],
            'profile_marked': bool(nickname_by_customer.get(customer.id)),
            'business_label': business_label_by_customer.get(customer.id, ''),
            'last_message': redact(last.body)[:180] if last else '',
            'last_message_id': last.id if last else 0,
            'last_message_at': last.sent_at.isoformat() if last else None,
            'last_message_direction': last.direction if last else '',
            'last_message_sender': (last.sender_label or ('Customer' if last.direction == 'in' else 'Agent')) if last else '',
            'unread': unread,
            'last_read_message_id': read_cursor_by_customer.get(customer.id, 0),
            'account_id': customer.account_id,
            'is_saved_messages': bool(customer.is_saved_messages),
            'dialog_folder': customer.dialog_folder,
            'is_archived': archived,
            'is_pinned': bool(state and state.is_pinned),
            'manual_unread': bool(state and state.manual_unread)
        })
    return sorted(sorted(result, key=lambda item: item['last_message_at'] or '', reverse=True), key=lambda item: not item['is_pinned'])


@app.post('/api/telegram/open-user')
async def open_telegram_user(data: OpenTelegramUserIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Resolve a Saved Messages username using its source Telegram account and open it as a CRM chat."""
    account = db.get(TgAccount, data.account_id)
    if not account:
        raise HTTPException(404, 'Telegram account not found')
    if user.role not in ('superadmin', 'admin') and account.assigned_user_id != user.id:
        raise HTTPException(403, 'This Telegram account is not assigned to your employee account')
    username = data.username.strip()
    if username.startswith('@'):
        username = username[1:]
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{3,31}', username):
        raise HTTPException(422, 'Invalid Telegram username')
    client = tg._clients.get(account.id)
    if not client or not client.is_connected():
        raise HTTPException(503, 'The linked Telegram account is offline. Ask an administrator to reconnect it.')
    try:
        entity = await client.get_entity(username)
    except Exception as exc:
        raise HTTPException(404, 'Telegram username could not be resolved: ' + str(exc)[:180])
    if not getattr(entity, 'id', None) or not hasattr(entity, 'access_hash'):
        raise HTTPException(422, 'This Telegram link does not resolve to a personal user account')
    peer_id = str(entity.id)
    customer = db.query(Customer).filter_by(account_id=account.id, telegram_peer_id=peer_id).first()
    display_name = ' '.join(filter(None, [getattr(entity, 'first_name', ''), getattr(entity, 'last_name', '')])).strip()
    real_username = getattr(entity, 'username', '') or username
    if not customer:
        customer = Customer(
            account_id=account.id, telegram_peer_id=peer_id,
            telegram_access_hash=str(entity.access_hash), real_username=real_username,
            real_name=display_name, alias=display_name or ('@' + real_username),
            history_sync_state='pending'
        )
        db.add(customer)
        db.flush()
    else:
        customer.telegram_access_hash = str(entity.access_hash)
        customer.real_username = real_username
        if display_name:
            customer.real_name = display_name
            if not customer.alias or customer.alias.startswith('Customer-'):
                customer.alias = display_name
    if user.role not in ('superadmin', 'admin', 'online_service'):
        assignment = db.query(Assignment).filter_by(customer_id=customer.id, user_id=user.id, active=True).first()
        if not assignment:
            db.add(Assignment(customer_id=customer.id, user_id=user.id, assigned_by=user.id, active=True))
    db.commit()
    db.refresh(customer)
    tg.queue_customer_history_sync(account.id, customer.id)
    return {'ok': True, 'customer_id': customer.id, 'alias': customer.real_name or ('@' + real_username), 'username': '@' + real_username, 'account_id': account.id}

@app.get('/api/customers/{cid}/read-receipts')
def customer_read_receipts(cid:int, db:Session=Depends(get_db), user:User=Depends(current_user)):
    customer = db.get(Customer, cid)
    if not customer or not can_access(db, user, cid):
        raise HTTPException(404, 'Customer not found')
    rows = db.query(Message.id, Message.read_by_recipient).filter(
        Message.customer_id == cid, Message.direction == 'out'
    ).all()
    return [{'id': int(mid), 'read': bool(read)} for mid, read in rows]

@app.get('/api/customers/{cid}/avatar')
async def customer_avatar(cid:int, db:Session=Depends(get_db), user:User=Depends(current_user)):
    customer = db.get(Customer, cid)
    if not customer or not can_access(db, user, cid):
        raise HTTPException(404, 'Customer not found')
    snapshot = SimpleNamespace(id=customer.id, account_id=customer.account_id,
                               telegram_peer_id=customer.telegram_peer_id, telegram_access_hash=customer.telegram_access_hash,
                               avatar_path=customer.avatar_path)
    db.close()
    try:
        return await _customer_avatar_response(cid, snapshot)
    except Exception as exc:
        print('customer avatar endpoint failed:', cid, type(exc).__name__, str(exc)[:180])
        fallback = b'<svg xmlns="http://www.w3.org/2000/svg" width="160" height="160" viewBox="0 0 160 160"><rect width="160" height="160" rx="80" fill="#26364d"/><circle cx="80" cy="61" r="29" fill="#91a4bd"/><path d="M25 145c5-30 26-46 55-46s50 16 55 46" fill="#91a4bd"/></svg>'
        return Response(content=fallback, media_type='image/svg+xml', headers={'Cache-Control':'no-store','X-Avatar-Placeholder':'1'})

@app.get('/api/customers/{cid}/messages')
async def messages(cid:int, limit:int=200, before:int|None=None, after:int|None=None, retry:bool=False, db:Session=Depends(get_db), user:User=Depends(current_user)):
    c=db.get(Customer,cid)
    if not c or not can_access(db,user,cid): raise HTTPException(404,'Customer not found')
    account_id = c.account_id
    history_state = c.history_sync_state or 'pending'
    db.close()  # Do not hold a PostgreSQL connection while requesting Telegram history.
    # Any read may start a still-pending first import. The durable state/task guard
    # makes this idempotent; after-cursor reads still return only incremental rows.
    if history_state in ('pending', 'offline'):
        tg.queue_customer_history_sync(account_id, cid)
    with SessionLocal() as read_db:
        q=read_db.query(Message).filter_by(customer_id=cid)
        hidden_ids = read_db.query(MessageUserHide.message_id).filter_by(user_id=user.id).subquery()
        q=q.filter(~Message.id.in_(hidden_ids))
        if after is not None:
            q=q.filter(Message.id>after)
            rows=q.order_by(Message.id.asc()).limit(min(max(limit,1),500)).all()
        elif before is not None:
            q=q.filter(Message.id<before)
            rows=q.order_by(desc(Message.id)).limit(min(max(limit,1),500)).all()[::-1]
        else:
            rows=q.order_by(desc(Message.id)).limit(min(max(limit,1),500)).all()[::-1]
    # Never serialize Telegram IDs, peer IDs, usernames, phone numbers or access hashes to employees.
    return [{
        'id':m.id,
        'can_delete':m.direction == 'out',
        'source_account_id': c.account_id,
        'direction':m.direction,
        'read_by_recipient':bool(getattr(m, 'read_by_recipient', False)),
        'is_pinned':bool(getattr(m, 'is_pinned', False)),
        'pin_order':int(getattr(m, 'pin_order', 0) or 0),
        'text':redact(m.body, hide_telegram_usernames=not c.is_saved_messages) if user.role not in ('admin','superadmin') else m.body,
        'sent_at':utc_iso(m.sent_at),
        'sender':m.sender_label,
        'media_available':bool((m.media_path and os.path.isfile(os.path.join(UPLOAD_ROOT,m.media_path))) or m.media_pending),
        'media_kind':m.media_type or (media_kind(m.media_path) if m.media_path else None),
        'media_url':f'/api/messages/{m.id}/media' if ((m.media_path and os.path.isfile(os.path.join(UPLOAD_ROOT,m.media_path))) or m.media_pending) else None,
        'transcript':m.transcript or ''
    } for m in rows]

@app.get('/api/customers/{cid}/media')
def customer_media_gallery(cid:int, limit:int=2000, offset:int=0, db:Session=Depends(get_db), user:User=Depends(current_user)):
    """List all historical photo/video messages for a customer visible to this employee."""
    customer=db.get(Customer,cid)
    if not customer or not can_access(db,user,cid):
        raise HTTPException(404,'Customer not found')
    hidden_ids=db.query(MessageUserHide.message_id).filter_by(user_id=user.id).subquery()
    rows=(db.query(Message)
          .filter(Message.customer_id==cid, ~Message.id.in_(hidden_ids),
                  or_(Message.media_path != '', Message.media_pending.is_(True),
                      Message.media_type.in_(('image','video'))))
          .order_by(desc(Message.sent_at), desc(Message.id))
          .offset(max(0,int(offset))).limit(min(max(int(limit),1),2000)).all())
    items=[]
    for message in rows:
        kind=(message.media_type or '').lower()
        if not kind and message.media_path:
            kind=media_kind(message.media_path)
        if kind not in ('image','video') and not message.media_pending:
            continue
        # Unknown pending media is not assumed to be a photo/video. It will be
        # classified by the normal Telegram history sync before appearing here.
        if kind not in ('image','video'):
            continue
        items.append({
            'id':int(message.id),
            'kind':kind,
            'sent_at':utc_iso(message.sent_at),
            'sender':message.sender_label or ('Agent' if message.direction=='out' else 'Customer'),
            'media_available':bool((message.media_path and os.path.isfile(os.path.join(UPLOAD_ROOT,message.media_path))) or message.media_pending),
            'media_url':f'/api/messages/{message.id}/media'
        })
    return {'items':items,'count':len(items),'offset':max(0,int(offset)),'next_offset':max(0,int(offset))+len(rows),'has_more':len(rows)>=min(max(int(limit),1),2000)}


@app.get('/api/customers/{cid}/shared-items')
def customer_shared_items(cid:int, category:str='photos', limit:int=60, offset:int=0, db:Session=Depends(get_db), user:User=Depends(current_user)):
    """Read Telegram-synced media, files, links, voice notes and account Saved Messages."""
    customer=db.get(Customer,cid)
    if not customer or not can_access(db,user,cid):
        raise HTTPException(404,'Customer not found')

    history_state=customer.history_sync_state or 'pending'
    if history_state in ('pending','offline'):
        tg.queue_customer_history_sync(customer.account_id,cid)
        history_state=tg.customer_history_status(cid).get('status',history_state)

    hidden_ids=db.query(MessageUserHide.message_id).filter_by(user_id=user.id).subquery()
    saved_customer=(db.query(Customer)
        .filter(Customer.account_id==customer.account_id,Customer.is_saved_messages.is_(True))
        .first())
    saved_access=bool(saved_customer and can_access(db,user,saved_customer.id))
    saved_history_state=(saved_customer.history_sync_state or 'pending') if saved_customer else 'missing'
    if saved_access and saved_customer and saved_history_state in ('pending','offline'):
        tg.queue_customer_history_sync(saved_customer.account_id,saved_customer.id)

    def count_for(target_id, kind):
        q=db.query(func.count(Message.id)).filter(Message.customer_id==target_id,~Message.id.in_(hidden_ids))
        if kind=='photos': q=q.filter(Message.media_type=='image')
        elif kind=='videos': q=q.filter(Message.media_type=='video')
        elif kind=='files': q=q.filter(Message.media_type=='file')
        elif kind=='voice': q=q.filter(Message.media_type.in_(('voice','audio')))
        elif kind=='links':
            q=q.filter(or_(Message.body.ilike('%http://%'),Message.body.ilike('%https://%'),
                           Message.body.ilike('%t.me/%'),Message.body.ilike('%www.%')))
        return int(q.scalar() or 0)

    counts={
        'photos':count_for(cid,'photos'),
        'videos':count_for(cid,'videos'),
        'files':count_for(cid,'files'),
        'links':count_for(cid,'links'),
        'voice':count_for(cid,'voice'),
        'saved_messages':count_for(saved_customer.id,'all') if saved_access else 0
    }
    category=(category or 'photos').lower()
    target_customer=customer
    if category=='saved_messages':
        if not saved_access:
            raise HTTPException(403,'Saved Messages is available only to the Telegram account owner and authorized administrators.')
        target_customer=saved_customer
        history_state=tg.customer_history_status(saved_customer.id).get('status',saved_history_state)
    q=db.query(Message).filter(Message.customer_id==target_customer.id,~Message.id.in_(hidden_ids))
    if category=='photos': q=q.filter(Message.media_type=='image')
    elif category=='videos': q=q.filter(Message.media_type=='video')
    elif category=='files': q=q.filter(Message.media_type=='file')
    elif category=='voice': q=q.filter(Message.media_type.in_(('voice','audio')))
    elif category=='links':
        q=q.filter(or_(Message.body.ilike('%http://%'),Message.body.ilike('%https://%'),
                       Message.body.ilike('%t.me/%'),Message.body.ilike('%www.%')))
    elif category!='saved_messages':
        raise HTTPException(400,'Unsupported shared item category.')

    total=counts.get(category,0)
    rows=q.order_by(desc(Message.sent_at),desc(Message.id)).offset(max(0,int(offset))).limit(min(max(int(limit),1),100)).all()
    items=[]
    for m in rows:
        media_available=bool((m.media_path and os.path.isfile(os.path.join(UPLOAD_ROOT,m.media_path))) or m.media_pending)
        items.append({
            'id':int(m.id),'customer_id':int(target_customer.id),'kind':m.media_type or '',
            'sent_at':utc_iso(m.sent_at),
            'sender':m.sender_label or ('Agent' if m.direction=='out' else 'Customer'),
            'text':redact(m.body,hide_telegram_usernames=not target_customer.is_saved_messages) if user.role not in ('admin','superadmin') else m.body,
            'media_available':media_available,
            'media_url':f'/api/messages/{m.id}/media' if media_available else None
        })
    return {
        'counts':counts,'category':category,'items':items,'total':total,
        'offset':max(0,int(offset)),'next_offset':max(0,int(offset))+len(rows),
        'has_more':max(0,int(offset))+len(rows)<total,
        'history_status':history_state,
        'history_error':customer.history_sync_error or ''
    }


@app.get('/api/customers/{cid}/pinned-messages')
def list_pinned_chat_messages(cid: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    customer = db.get(Customer, cid)
    if not customer or not can_access(db, user, cid):
        raise HTTPException(404, 'Customer not found')
    rows = (db.query(Message).filter_by(customer_id=cid, is_pinned=True)
            .order_by(Message.pin_order.asc(), Message.id.asc()).all())
    return {'items': [{'id': int(row.id), 'text': redact(row.body, hide_telegram_usernames=not customer.is_saved_messages) if user.role not in ('admin','superadmin') else row.body,
                       'sent_at': utc_iso(row.sent_at), 'sender': row.sender_label or ('Agent' if row.direction == 'out' else 'Customer'),
                       'pin_order': int(row.pin_order or 0)} for row in rows]}


@app.post('/api/messages/{mid}/pin')
async def pin_chat_message(mid: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    msg = db.get(Message, mid)
    if not msg or not can_access(db, user, msg.customer_id):
        raise HTTPException(404, 'Message not found')
    customer = db.get(Customer, msg.customer_id)
    if not customer:
        raise HTTPException(404, 'Customer not found')
    if msg.is_pinned:
        return {'ok': True, 'is_pinned': True, 'pin_order': int(msg.pin_order or 0)}
    account_id, peer_id, telegram_id = customer.account_id, customer.telegram_peer_id, msg.telegram_message_id
    db.close()
    try:
        if not str(telegram_id or '').isdigit():
            raise RuntimeError('Telegram message ID is unavailable; this message cannot be pinned.')
        await tg.pin_message(account_id, peer_id, int(telegram_id))
    except Exception as exc:
        raise HTTPException(502, 'Telegram pin failed: ' + str(exc)[:200])
    with SessionLocal() as write_db:
        row = write_db.get(Message, mid)
        if not row:
            raise HTTPException(404, 'Message not found')
        max_order = write_db.query(func.max(Message.pin_order)).filter_by(customer_id=row.customer_id, is_pinned=True).scalar() or 0
        row.is_pinned = True
        row.pin_order = int(max_order) + 1
        write_db.commit()
        return {'ok': True, 'is_pinned': True, 'pin_order': row.pin_order, 'telegram_synced': True}


@app.delete('/api/messages/{mid}/pin')
async def unpin_chat_message(mid: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    msg = db.get(Message, mid)
    if not msg or not can_access(db, user, msg.customer_id):
        raise HTTPException(404, 'Message not found')
    if not msg.is_pinned:
        return {'ok': True, 'is_pinned': False}
    customer = db.get(Customer, msg.customer_id)
    if not customer:
        raise HTTPException(404, 'Customer not found')
    account_id, peer_id, telegram_id = customer.account_id, customer.telegram_peer_id, msg.telegram_message_id
    db.close()
    try:
        if not str(telegram_id or '').isdigit():
            raise RuntimeError('Telegram message ID is unavailable; this message cannot be unpinned.')
        await tg.unpin_message(account_id, peer_id, int(telegram_id))
    except Exception as exc:
        raise HTTPException(502, 'Telegram unpin failed: ' + str(exc)[:200])
    with SessionLocal() as write_db:
        row = write_db.get(Message, mid)
        if row:
            row.is_pinned = False
            row.pin_order = 0
            remaining = write_db.query(Message).filter_by(customer_id=row.customer_id, is_pinned=True).order_by(Message.pin_order.asc(), Message.id.asc()).all()
            for index, item in enumerate(remaining, 1): item.pin_order = index
            write_db.commit()
    return {'ok': True, 'is_pinned': False, 'telegram_synced': True}


class PinnedMessageOrderIn(BaseModel):
    message_ids: list[int] = Field(min_length=1, max_length=200)


@app.put('/api/customers/{cid}/pinned-messages/order')
def reorder_pinned_chat_messages(cid: int, data: PinnedMessageOrderIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if not can_access(db, user, cid):
        raise HTTPException(404, 'Customer not found')
    ids = [int(value) for value in data.message_ids]
    if len(ids) != len(set(ids)):
        raise HTTPException(400, 'Duplicate message IDs are not allowed.')
    rows = db.query(Message).filter(Message.customer_id == cid, Message.id.in_(ids), Message.is_pinned.is_(True)).all()
    if len(rows) != len(ids):
        raise HTTPException(400, 'The pinned message list changed. Refresh and try again.')
    by_id = {int(row.id): row for row in rows}
    # Reorder only the workspace's pinned-message list. Telegram exposes pin/unpin
    # operations, but does not expose an API for assigning an arbitrary pin rank.
    for position, message_id in enumerate(ids, 1):
        by_id[message_id].pin_order = position
    db.commit()
    return {'ok': True, 'message_ids': ids, 'telegram_pin_state_synced': True, 'order_scope': 'workspace'}


@app.get('/api/customers/{cid}/messages/sync-status')
def customer_messages_sync_status(cid:int, db:Session=Depends(get_db), user:User=Depends(current_user)):
    customer = db.get(Customer, cid)
    if not customer or not can_access(db, user, cid):
        raise HTTPException(404, 'Customer not found')
    return tg.customer_history_status(cid)

@app.post('/api/messages/{mid}/delete-for-me')
async def delete_message_for_me(mid:int, db:Session=Depends(get_db), user:User=Depends(current_user)):
    msg=db.get(Message,mid)
    if not msg or not can_access(db,user,msg.customer_id):
        raise HTTPException(404,'Message not found')
    customer=db.get(Customer,msg.customer_id)
    if not customer:
        raise HTTPException(404,'Customer not found')
    telegram_message_id=msg.telegram_message_id
    account_id=customer.account_id
    peer_id=customer.telegram_peer_id
    media_path=msg.media_path
    if not telegram_message_id or not str(telegram_message_id).isdigit():
        raise HTTPException(409,'Telegram message ID is unavailable; message cannot be deleted from this account.')
    db.close()
    try:
        # Telegram-side delete for the connected account only (not revoke for everyone).
        await tg.delete_message(account_id, peer_id, int(telegram_message_id), revoke=False)
    except Exception as exc:
        raise HTTPException(502,'Telegram delete-for-me failed: '+str(exc)[:220])
    # Remove the local mirror for this Telegram account so every authorized CRM
    # view reflects the same account-side deletion after the next refresh.
    with SessionLocal() as write_db:
        stored=write_db.get(Message,mid)
        if stored:
            write_db.query(MessageUserHide).filter_by(message_id=mid).delete(synchronize_session=False)
            write_db.delete(stored)
            write_db.commit()
    if media_path:
        try:
            path=safe_upload_path(media_path)
            if os.path.isfile(path): os.remove(path)
        except Exception:
            pass
    return {'ok':True,'scope':'me','telegram_synced':True}

@app.delete('/api/messages/{mid}/delete-for-everyone')
async def delete_message_for_everyone(mid:int, db:Session=Depends(get_db), user:User=Depends(current_user)):
    msg=db.get(Message,mid)
    if not msg or not can_access(db,user,msg.customer_id):
        raise HTTPException(404,'Message not found')
    # Let Telegram enforce the current account's actual delete permissions.
    # In private chats Telegram may allow deleting either side's message; in
    # groups/channels the connected account's Telegram rights remain decisive.
    customer=db.get(Customer,msg.customer_id)
    if not customer:
        raise HTTPException(404,'Customer not found')
    account_id=customer.account_id
    peer_id=customer.telegram_peer_id
    telegram_message_id=msg.telegram_message_id
    media_path=msg.media_path
    if not telegram_message_id or not str(telegram_message_id).isdigit():
        raise HTTPException(409,'Telegram message ID is unavailable; message cannot be deleted for everyone.')
    db.close()
    try:
        await tg.delete_message(account_id, peer_id, int(telegram_message_id), revoke=True)
    except Exception as exc:
        raise HTTPException(502,'Telegram delete failed: '+str(exc)[:220])
    with SessionLocal() as write_db:
        stored=write_db.get(Message,mid)
        if stored:
            write_db.query(MessageUserHide).filter_by(message_id=mid).delete(synchronize_session=False)
            write_db.delete(stored)
            write_db.commit()
    if media_path:
        try:
            path=safe_upload_path(media_path)
            if os.path.isfile(path): os.remove(path)
        except Exception:
            pass
    return {'ok':True,'scope':'everyone'}

@app.get('/api/messages/{mid}/media')
async def message_media(mid:int, db:Session=Depends(get_db), user:User=Depends(current_user)):
    msg=db.get(Message,mid)
    if not msg or not can_access(db,user,msg.customer_id):
        raise HTTPException(404,'Media not found')
    customer=db.get(Customer,msg.customer_id)
    snapshot = {
        'customer_id': msg.customer_id,
        'account_id': customer.account_id if customer else None,
        'peer_id': customer.telegram_peer_id if customer else None,
        'telegram_message_id': msg.telegram_message_id,
        'media_path': msg.media_path,
        'media_pending': msg.media_pending,
    }
    db.close()  # Telegram downloads must not hold a PostgreSQL connection.
    path=''
    if snapshot['media_path']:
        try:
            path=safe_upload_path(snapshot['media_path'])
        except HTTPException:
            path=''
    if not path:
        account_id=snapshot['account_id']
        client=tg._clients.get(account_id) if account_id else None
        if client and client.is_connected() and snapshot['telegram_message_id'] and snapshot['peer_id']:
            try:
                peer=await client.get_input_entity(int(snapshot['peer_id']))
                original=await client.get_messages(peer,ids=int(snapshot['telegram_message_id']))
                if original and getattr(original,'media',None):
                    recovered=await tg.save_message_media(account_id,original,snapshot['customer_id'])
                    if recovered and os.path.isfile(recovered) and os.path.getsize(recovered)>0:
                        rel=os.path.relpath(recovered,UPLOAD_ROOT)
                        with SessionLocal() as write_db:
                            row=write_db.get(Message,mid)
                            if row:
                                row.media_path=rel
                                row.media_type=tg.message_media_kind(original)
                                row.media_pending=False
                                write_db.commit()
                        path=safe_upload_path(rel)
            except Exception as exc:
                print('telegram lazy media recovery:',repr(exc))
    if not path:
        raise HTTPException(404,'Media is not available locally and could not be recovered from Telegram. Check the Telegram connection and Railway volume.')
    guessed=mimetypes.guess_type(path)[0] or 'application/octet-stream'
    ext=os.path.splitext(path)[1].lower()
    if ext in ('.ogg','.oga','.opus','.mp3','.m4a','.wav','.aac','.flac','.3gp') and not guessed.startswith('audio/'):
        guessed='audio/ogg' if ext in ('.ogg','.oga','.opus') else 'audio/mpeg'
    if ext in ('.mp4','.mov','.m4v','.webm','.mkv','.avi','.3gp') and not guessed.startswith('video/'):
        guessed='video/mp4' if ext!='.webm' else 'video/webm'
    return FileResponse(path,media_type=guessed,headers={'Content-Disposition':'inline; filename="'+os.path.basename(path).replace('"','')+'"'})

_LOCAL_WHISPER_MODEL = None
_LOCAL_WHISPER_LOCK = threading.Lock()
_LOCAL_M2M100_TRANSLATOR = None
_LOCAL_M2M100_TOKENIZER = None
_LOCAL_M2M100_LOCK = threading.Lock()

def _local_whisper_transcribe(path: str):
    """Run multilingual speech recognition locally; model files are cached on disk."""
    global _LOCAL_WHISPER_MODEL
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise RuntimeError('Local voice engine is not installed. Deploy the updated requirements.txt first.') from exc
    cache_dir = os.environ.get('XWALLET_MODEL_CACHE', '/data/xwallet-models')
    os.makedirs(cache_dir, exist_ok=True)
    model_name = os.environ.get('XWALLET_WHISPER_MODEL', 'tiny')
    with _LOCAL_WHISPER_LOCK:
        if _LOCAL_WHISPER_MODEL is None:
            _LOCAL_WHISPER_MODEL = WhisperModel(
                model_name, device='cpu', compute_type='int8', download_root=cache_dir
            )
        model = _LOCAL_WHISPER_MODEL
    segments, info = model.transcribe(path, beam_size=1, vad_filter=True)
    transcript = ' '.join((segment.text or '').strip() for segment in segments).strip()
    return transcript, (getattr(info, 'language', None) or '').lower()


def _m2m100_translate_local(text_value: str, source_code: str, target_code: str) -> str:
    """Translate English/Chinese/Burmese locally using a quantized M2M-100 model."""
    global _LOCAL_M2M100_TRANSLATOR, _LOCAL_M2M100_TOKENIZER
    if source_code == target_code:
        return text_value
    try:
        import ctranslate2
        import sentencepiece
        from huggingface_hub import snapshot_download
    except ImportError as exc:
        raise RuntimeError('Local translation engine is not installed. Deploy the updated requirements.txt first.') from exc
    cache_dir = os.environ.get('XWALLET_MODEL_CACHE', '/data/xwallet-models')
    model_dir = os.path.join(cache_dir, 'm2m100-418m-ct2-int8')
    os.makedirs(cache_dir, exist_ok=True)
    with _LOCAL_M2M100_LOCK:
        if _LOCAL_M2M100_TRANSLATOR is None or _LOCAL_M2M100_TOKENIZER is None:
            snapshot_download(
                repo_id=os.environ.get('XWALLET_TRANSLATION_MODEL', 'mydubber-org/m2m100-418M-ct2-int8'),
                local_dir=model_dir
            )
            tokenizer_path = os.path.join(model_dir, 'sentencepiece.bpe.model')
            if not os.path.isfile(tokenizer_path):
                raise RuntimeError('The downloaded local translation model is missing its SentencePiece tokenizer.')
            _LOCAL_M2M100_TOKENIZER = sentencepiece.SentencePieceProcessor(model_file=tokenizer_path)
            _LOCAL_M2M100_TRANSLATOR = ctranslate2.Translator(
                model_dir, device='cpu', compute_type='int8'
            )
        translator = _LOCAL_M2M100_TRANSLATOR
        tokenizer = _LOCAL_M2M100_TOKENIZER
    tokens = [f'__{source_code}__', *tokenizer.encode(text_value, out_type=str), '</s>']
    results = translator.translate_batch(
        [tokens], target_prefix=[[f'__{target_code}__']], beam_size=2
    )
    hypothesis = results[0].hypotheses[0]
    output_tokens = [token for token in hypothesis[1:] if token != '</s>']
    translated = tokenizer.decode(output_tokens).strip()
    if not translated:
        raise RuntimeError('The local translation model returned an empty result.')
    return translated


@app.post('/api/messages/{mid}/transcribe')
async def transcribe_message(mid:int, target_language:str='en',
                             db:Session=Depends(get_db), user:User=Depends(current_user)):
    msg=db.get(Message,mid)
    if not msg or not can_access(db,user,msg.customer_id) or not msg.media_path:
        raise HTTPException(404,'Voice message not found')
    path=safe_upload_path(msg.media_path)
    if media_kind(msg.media_path)!='audio':
        raise HTTPException(415,'Only voice/audio messages can be transcribed.')
    if not os.path.isfile(path):
        raise HTTPException(404,'Voice file is not available locally. Open the conversation again to sync it from Telegram.')
    target_language=(target_language or 'en').lower()
    if target_language not in ('en','zh','my'):
        raise HTTPException(400,'Target language must be English, Chinese, or Burmese.')
    cached=bool(msg.transcript)
    transcript=msg.transcript or ''
    db.close()  # Local model loading/inference can take time; do not hold a PostgreSQL connection.
    source_language=''
    if not transcript:
        if os.path.getsize(path)>50*1024*1024:
            raise HTTPException(413,'This audio file is larger than the 50 MB local processing limit.')
        try:
            transcript, source_language = await asyncio.to_thread(_local_whisper_transcribe, path)
        except RuntimeError as exc:
            raise HTTPException(503, str(exc))
        except Exception as exc:
            raise HTTPException(502,'Local voice recognition failed: '+str(exc)[:220])
        if not transcript:
            raise HTTPException(422,'No speech was detected in this audio.')
        with SessionLocal() as write_db:
            row=write_db.get(Message,mid)
            if row:
                row.transcript=transcript
                write_db.commit()
    try:
        if source_language:
            source_code = source_language
        elif re.search(r'[\u1000-\u109f]', transcript):
            source_code='my'
        elif re.search(r'[\u4e00-\u9fff]', transcript):
            source_code='zh'
        else:
            source_code='en'
        if source_code not in ('en','zh','my'):
            raise RuntimeError(f'The detected language ({source_code}) is not enabled. Supported languages: English, Chinese, Burmese.')
        translated = await asyncio.to_thread(_m2m100_translate_local, transcript, source_code, target_language)
        return {'ok':True,'transcript':transcript,'translated':translated,
                'source_language':source_code,'target_language':target_language,
                'cached':cached,'engine':'local'}
    except RuntimeError as exc:
        raise HTTPException(503,'Local translation unavailable: '+str(exc)[:220])
    except Exception as exc:
        raise HTTPException(502,'Local translation failed: '+str(exc)[:220])

@app.post('/api/customers/{cid}/send')
async def send(cid:int,data:SendIn, db:Session=Depends(get_db), user:User=Depends(current_user)):
    customer = db.get(Customer, cid)
    if not customer or not can_access(db, user, cid):
        raise HTTPException(404, 'Customer not found')
    account_id = customer.account_id
    peer_id = customer.telegram_peer_id
    sender_name = user.username
    db.close()  # Do not hold a PostgreSQL connection while Telegram responds.
    customer_snapshot = type('CustomerSnapshot', (), {'telegram_peer_id': peer_id, 'is_saved_messages': bool(customer.is_saved_messages)})()
    try:
        sent = await tg.send_message(account_id, customer_snapshot, data.text)
    except Exception as exc:
        detail = str(exc)
        lowered = detail.lower()
        if 'specified user was deleted' in lowered or 'user was deleted' in lowered or 'inputuserdeactivated' in lowered:
            raise HTTPException(409, 'Telegram 无法发送：该客户的 Telegram 账号已注销或被删除。该账号无法接收新消息，请核实客户是否更换了 Telegram 账号。')
        if 'userisblocked' in lowered or 'user is blocked' in lowered:
            raise HTTPException(409, 'Telegram 无法发送：对方已屏蔽当前 Telegram 账号。')
        raise HTTPException(502, 'Telegram send failed: ' + detail[:240])
    with SessionLocal() as write_db:
        message = write_db.query(Message).filter_by(customer_id=cid, telegram_message_id=str(sent.id)).first()
        if not message:
            message = Message(customer_id=cid, telegram_message_id=str(sent.id), direction='out', body=data.text,
                              sent_at=sent.date or datetime.now(timezone.utc), sender_label=sender_name)
            write_db.add(message)
            write_db.commit()
            write_db.refresh(message)
        result = {'id': message.id, 'direction': 'out', 'text': message.body,
                  'sent_at': utc_iso(message.sent_at), 'sender': message.sender_label}
    return {'ok': True, 'message': result}

@app.post('/api/customers/{cid}/upload')
async def upload_customer_media(cid:int, file:UploadFile=File(...), caption:str=Form(''),
                                db:Session=Depends(get_db), user:User=Depends(current_user)):
    customer = db.get(Customer, cid)
    if not customer or not can_access(db, user, cid):
        raise HTTPException(404, 'Customer not found')
    account_id, peer_id, sender_name = customer.account_id, customer.telegram_peer_id, user.username
    db.close()
    ext=os.path.splitext(file.filename or '')[1].lower()
    if ext not in ALLOWED_MEDIA_EXTENSIONS:
        raise HTTPException(415,'Only photos, videos, and audio/voice files are supported.')
    content=await file.read(MAX_UPLOAD_BYTES+1)
    if not content: raise HTTPException(400,'The selected file is empty.')
    if len(content)>MAX_UPLOAD_BYTES: raise HTTPException(413,'File is larger than the 50 MB limit.')
    filename=f"upload_{uuid.uuid4().hex}{ext}"
    full=os.path.join(UPLOAD_ROOT,filename)
    with open(full,'wb') as target: target.write(content)
    customer_snapshot = type('CustomerSnapshot', (), {'telegram_peer_id': peer_id, 'is_saved_messages': bool(customer.is_saved_messages)})()
    try:
        sent=await tg.send_media(account_id,customer_snapshot,full,caption.strip())
        rel=os.path.relpath(full,UPLOAD_ROOT)
        with SessionLocal() as write_db:
            msg=Message(customer_id=cid,telegram_message_id=str(sent.id),direction='out',body=caption.strip(),
                        media_path=rel,sent_at=sent.date or datetime.now(timezone.utc),sender_label=sender_name)
            write_db.add(msg); write_db.commit(); write_db.refresh(msg)
            message_id = msg.id
        return {'ok':True,'message_id':message_id}
    except Exception as exc:
        try: os.remove(full)
        except OSError: pass
        raise HTTPException(502,'Telegram media send failed: '+str(exc)[:240])


@app.post('/api/messages/{mid}/forward')
async def forward_chat_message(mid:int, data:ForwardIn, db:Session=Depends(get_db), user:User=Depends(current_user)):
    source_msg=db.get(Message,mid)
    if not source_msg or not can_access(db,user,source_msg.customer_id):
        raise HTTPException(404,'Source message not found')
    source=db.get(Customer,source_msg.customer_id)
    target=db.get(Customer,data.target_customer_id)
    if not target or not can_access(db,user,target.id):
        raise HTTPException(404,'Target customer not found')
    if source.account_id != target.account_id:
        raise HTTPException(400,'Messages can only be forwarded between customers connected to the same Telegram account.')
    account_id, source_peer, target_peer = source.account_id, source.telegram_peer_id, target.telegram_peer_id
    source_tg_message_id, source_body, source_media = source_msg.telegram_message_id, source_msg.body, source_msg.media_path
    if not str(source_tg_message_id or '').strip().isdigit():
        raise HTTPException(400, 'This message is not linked to a Telegram message and cannot be forwarded.')
    target_id, sender_name = target.id, user.username
    db.close()
    source_snapshot = type('CustomerSnapshot', (), {'telegram_peer_id': source_peer})()
    target_snapshot = type('CustomerSnapshot', (), {'telegram_peer_id': target_peer})()
    try:
        sent=await tg.forward_message(account_id,source_snapshot,target_snapshot,source_tg_message_id)
        with SessionLocal() as write_db:
            if not write_db.query(Message).filter_by(customer_id=target_id,telegram_message_id=str(sent.id)).first():
                row=Message(customer_id=target_id,telegram_message_id=str(sent.id),direction='out',
                            body=source_body,media_path=source_media,
                            sent_at=sent.date or datetime.now(timezone.utc),sender_label=sender_name)
                write_db.add(row);write_db.commit()
        return {'ok':True,'target_customer_id':target_id}
    except Exception as exc:
        detail = str(exc).strip()
        if '<html' in detail.lower() or '<!doctype' in detail.lower():
            detail = 'Telegram forwarding service temporarily unavailable. Please retry shortly.'
        raise HTTPException(502,'Telegram forward failed: '+detail[:180])

@app.get('/api/customers/{cid}/workspace-state')
def get_customer_workspace_state(cid: int, target_user_id: int | None = None, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if not can_access(db, user, cid):
        raise HTTPException(404, 'Customer not found')
    owner_id = resolve_workspace_owner(db, user, cid, target_user_id)
    row = db.query(CustomerUserState).filter_by(customer_id=cid, user_id=owner_id).first()
    return {'archived': bool(row and row.is_archived), 'pinned': bool(row and row.is_pinned),
            'manual_unread': bool(row and row.manual_unread)}

@app.post('/api/customers/{cid}/workspace-state')
def update_customer_workspace_state(cid: int, data: dict, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if not can_access(db, user, cid):
        raise HTTPException(404, 'Customer not found')
    target_user_id = data.get('target_user_id')
    owner_id = resolve_workspace_owner(db, user, cid, target_user_id)
    allowed = {'archived', 'pinned', 'manual_unread'}
    state_data = {key: value for key, value in data.items() if key != 'target_user_id'}
    if not state_data or any(key not in allowed for key in state_data):
        raise HTTPException(400, 'Unsupported workspace state')
    row = db.query(CustomerUserState).filter_by(customer_id=cid, user_id=owner_id).first()
    if row is None:
        try:
            with db.begin_nested():
                row = CustomerUserState(customer_id=cid, user_id=owner_id)
                db.add(row)
                db.flush()
        except IntegrityError:
            row = db.query(CustomerUserState).filter_by(customer_id=cid, user_id=owner_id).first()
    if row is None:
        raise HTTPException(409, 'Unable to initialize this employee customer state. Please retry.')
    for key, value in state_data.items():
        if not isinstance(value, bool):
            raise HTTPException(400, f'{key} must be a boolean')
        setattr(row, {'archived':'is_archived','pinned':'is_pinned','manual_unread':'manual_unread'}[key], value)
    row.updated_at = datetime.now(timezone.utc)
    db.commit()
    return {'ok': True, 'target_user_id': owner_id, 'archived': row.is_archived, 'pinned': row.is_pinned, 'manual_unread': row.manual_unread}

@app.post('/api/customers/{cid}/read')
async def mark_read(cid:int, target_user_id:int|None=None, db:Session=Depends(get_db), user:User=Depends(current_user)):
    if not can_access(db,user,cid):
        raise HTTPException(404,'Customer not found')
    owner_id = resolve_workspace_owner(db, user, cid, target_user_id)
    latest_id = db.query(func.max(Message.id)).filter(Message.customer_id == cid).scalar() or 0
    values = {'customer_id': cid, 'user_id': owner_id, 'last_read_message_id': int(latest_id)}
    dialect = db.get_bind().dialect.name
    if dialect == 'postgresql':
        stmt = pg_insert(ReadState).values(**values).on_conflict_do_update(
            index_elements=[ReadState.customer_id, ReadState.user_id],
            set_={'last_read_message_id': int(latest_id)}
        )
        db.execute(stmt)
    elif dialect == 'sqlite':
        stmt = sqlite_insert(ReadState).values(**values).on_conflict_do_update(
            index_elements=[ReadState.customer_id, ReadState.user_id],
            set_={'last_read_message_id': int(latest_id)}
        )
        db.execute(stmt)
    else:
        state_row = db.query(ReadState).filter_by(customer_id=cid, user_id=owner_id).first()
        if state_row is None:
            db.add(ReadState(**values))
        else:
            state_row.last_read_message_id = int(latest_id)
    customer_state = db.query(CustomerUserState).filter_by(customer_id=cid, user_id=owner_id).first()
    if customer_state and customer_state.manual_unread:
        customer_state.manual_unread = False
    # Capture the exact Telegram dialog and maximum incoming Telegram message ID
    # before releasing the SQL connection for the network acknowledgement.
    customer = db.get(Customer, cid)
    account_id = customer.account_id if customer else None
    peer_id = customer.telegram_peer_id if customer else None
    incoming_rows = db.query(Message.telegram_message_id).filter(
        Message.customer_id == cid, Message.direction == 'in'
    ).all()
    telegram_max_id = 0
    for (message_id,) in incoming_rows:
        try:
            telegram_max_id = max(telegram_max_id, int(message_id))
        except (TypeError, ValueError):
            continue
    db.commit()
    db.close()
    telegram_read_synced = False
    if account_id and peer_id and telegram_max_id > 0:
        try:
            telegram_read_synced = await tg.acknowledge_customer_read(account_id, peer_id, telegram_max_id)
        except Exception as exc:
            print('Telegram incoming read acknowledgement failed:', cid, type(exc).__name__, str(exc)[:180])
    return {'ok': True, 'last_read_message_id': int(latest_id), 'telegram_read_synced': telegram_read_synced}

@app.get('/api/customers/{cid}/tags')
def get_tags(cid:int, db:Session=Depends(get_db), user:User=Depends(current_user)):
    c=db.get(Customer,cid)
    if not c or not can_access(db,user,cid): raise HTTPException(404,'Customer not found')
    q=db.query(Tag).filter(Tag.customer_id==cid)
    if user.role not in ('admin','superadmin'):
        q=q.filter(((Tag.scope=='private') & (Tag.owner_user_id==user.id)) | ((Tag.scope=='team') & (Tag.team_id==user.team_id)) | (Tag.scope=='shared'))
    return [{'id':t.id,'key':t.key,'value':t.value,'scope':t.scope,'updated_at':t.updated_at.isoformat()} for t in q.all()]

@app.post('/api/customers/{cid}/tags')
def upsert_tag(cid:int,data:TagIn, db:Session=Depends(get_db), user:User=Depends(current_user)):
    c=db.get(Customer,cid)
    if not c or not can_access(db,user,cid): raise HTTPException(404,'Customer not found')
    if data.scope not in ('private','team','shared'): raise HTTPException(400,'scope must be private, team, or shared')
    if data.key.strip() == 'Business Label' and user.role not in ('admin', 'superadmin'):
        raise HTTPException(403, 'Only an administrator can change the Business Label.')
    if data.key.strip() == 'Business Label' and len(data.value.strip()) > 80:
        raise HTTPException(400, 'Business Label must be 80 characters or fewer.')
    if data.scope=='team' and not user.team_id and user.role not in ('admin','superadmin'): raise HTTPException(400,'Join a team before creating team tags')
    if data.scope=='shared' and user.role not in ('admin','superadmin'): owner=None
    elif user.role in ('admin','superadmin') and data.scope=='private': owner=None
    else: owner=user.id if data.scope=='private' else None
    team_id=user.team_id if data.scope=='team' else None
    tag=db.query(Tag).filter_by(customer_id=cid,scope=data.scope,owner_user_id=owner,team_id=team_id,key=data.key).first()
    if tag: tag.value=data.value
    else: tag=Tag(customer_id=cid,scope=data.scope,owner_user_id=owner,team_id=team_id,key=data.key,value=data.value); db.add(tag)
    db.commit(); db.refresh(tag); audit(db,user,'tag.upsert','tag',tag.id,data.scope); return {'id':tag.id,'key':tag.key,'value':tag.value,'scope':tag.scope}

@app.delete('/api/tags/{tag_id}')
def delete_tag(tag_id:int, db:Session=Depends(get_db), user:User=Depends(current_user)):
    tag=db.get(Tag,tag_id)
    if not tag: raise HTTPException(404,'Tag not found')
    allowed=user.role in ('admin','superadmin') or (tag.scope=='private' and tag.owner_user_id==user.id) or (tag.scope=='team' and tag.team_id==user.team_id)
    if not allowed: raise HTTPException(403,'Cannot delete another employee private tag')
    db.delete(tag); db.commit(); audit(db,user,'tag.delete','tag',tag_id); return {'ok':True}

def _is_telegram_group_chat_id(value: str) -> bool:
    """Telegram numeric group/supergroup IDs are negative; positive IDs are private users."""
    return bool(re.fullmatch(r'-\d{5,20}', str(value or '').strip()))

@app.get('/api/admin/upgrade-contact')
def get_upgrade_contact(db: Session = Depends(get_db), actor: User = Depends(admin)):
    row = db.get(UpgradeContactConfig, 1)
    username = (row.telegram_username or '').strip().lstrip('@') if row else ''
    return {'telegram_username': username, 'telegram_url': f'https://t.me/{username}' if username else ''}

@app.put('/api/admin/upgrade-contact')
def save_upgrade_contact(data: dict, db: Session = Depends(get_db), actor: User = Depends(superadmin)):
    username = str(data.get('telegram_username') or '').strip().lstrip('@')
    if username and not re.fullmatch(r'[A-Za-z0-9_]{5,32}', username):
        raise HTTPException(400, 'Telegram username must be 5–32 letters, numbers, or underscores.')
    row = db.get(UpgradeContactConfig, 1)
    if row is None:
        row = UpgradeContactConfig(id=1, telegram_username='')
        db.add(row)
    row.telegram_username = username
    db.commit()
    audit(db, actor, 'upgrade_contact.update', 'settings', 'upgrade_contact', username)
    return {'telegram_username': username, 'telegram_url': f'https://t.me/{username}' if username else ''}

@app.get('/api/admin/alerts/offline-config')
def get_employee_offline_alert_config(db: Session = Depends(get_db), actor: User = Depends(admin)):
    require_plan_feature(actor, 'offline_alerts')
    row = db.get(EmployeeAlertConfig, 1)
    configured_ids = []
    if row:
        try: configured_ids = json.loads(row.chat_ids or '[]')
        except Exception: configured_ids = []
    # Never expose or attempt to use legacy positive/private user IDs as alert recipients.
    group_ids = [str(value).strip() for value in configured_ids if _is_telegram_group_chat_id(str(value))]
    ignored_private_ids = max(0, len(configured_ids) - len(group_ids))
    return {'enabled': bool(row.enabled) if row else False, 'chat_ids': group_ids,
            'ignored_private_recipient_count': ignored_private_ids,
            'bot_token_configured': bool(row and row.bot_token_ciphertext)}

@app.put('/api/admin/alerts/offline-config')
def save_employee_offline_alert_config(data: EmployeeAlertConfigIn, db: Session = Depends(get_db), actor: User = Depends(admin)):
    require_plan_feature(actor, 'offline_alerts')
    chat_ids = list(dict.fromkeys(str(v).strip() for v in data.chat_ids if str(v).strip()))
    if any(not _is_telegram_group_chat_id(value) for value in chat_ids):
        raise HTTPException(400, '离线通知只接受 Telegram 群组 Chat ID（负数）；员工个人 Telegram ID 请配置在右侧“员工 Telegram User ID 对照表”。')
    if len(chat_ids) > 30:
        raise HTTPException(400, 'You can configure up to 30 Telegram group chat IDs.')
    row = db.get(EmployeeAlertConfig, 1)
    if row is None:
        row = EmployeeAlertConfig(id=1, bot_token_ciphertext='', chat_ids='[]', enabled=False)
        db.add(row)
    token = (data.bot_token or '').strip()
    if token:
        if not re.fullmatch(r'\d{5,15}:[A-Za-z0-9_-]{20,}', token):
            raise HTTPException(400, 'Telegram Bot Token format is invalid.')
        try: row.bot_token_ciphertext = encrypt_session(token)
        except Exception as exc: raise HTTPException(500, f'Cannot encrypt bot token: {exc}')
    row.chat_ids = json.dumps(chat_ids)
    row.enabled = bool(data.enabled)
    db.commit()
    audit(db, actor, 'employee.offline_alert_config.update', 'settings', 'employee_offline_alert', f'enabled={row.enabled}; group_recipients={len(chat_ids)}')
    return {'ok': True, 'enabled': row.enabled, 'chat_ids': chat_ids, 'bot_token_configured': bool(row.bot_token_ciphertext)}

@app.post('/api/admin/alerts/offline-test')
async def test_employee_offline_alert(db: Session = Depends(get_db), actor: User = Depends(admin)):
    """Send one diagnostic message to configured group chats only."""
    require_plan_feature(actor, 'offline_alerts')
    import httpx
    row = db.get(EmployeeAlertConfig, 1)
    if not row or not row.enabled or not row.bot_token_ciphertext:
        raise HTTPException(400, '请先启用离线通知并配置 Bot Token。')
    try:
        bot_token = decrypt_session(row.bot_token_ciphertext)
        configured = json.loads(row.chat_ids or '[]')
    except Exception:
        raise HTTPException(500, '无法读取离线通知配置。')
    groups = [str(value).strip() for value in configured if _is_telegram_group_chat_id(str(value))]
    if not groups:
        raise HTTPException(400, '请在离线通知中配置至少一个负数格式的 Telegram 群组 Chat ID。员工私人 ID 应放在打卡管理的对照表中。')
    actor_id = actor.id
    message = f'X-WALLET test notification\nStatus: Group delivery is working\nTime: {datetime.now(ZoneInfo("Asia/Yangon")).strftime("%Y-%m-%d %H:%M:%S")} (MMT)'
    db.close()
    results = []
    async with httpx.AsyncClient(timeout=10.0) as client:
        for chat_id in groups:
            try:
                response = await client.post(f'https://api.telegram.org/bot{bot_token}/sendMessage', json={'chat_id': chat_id, 'text': message})
                payload = response.json()
                if response.is_success and payload.get('ok'):
                    results.append({'chat_id': chat_id, 'ok': True})
                else:
                    results.append({'chat_id': chat_id, 'ok': False, 'error': str(payload.get('description') or f'HTTP {response.status_code}')[:240]})
            except Exception as exc:
                results.append({'chat_id': chat_id, 'ok': False, 'error': type(exc).__name__})
    with SessionLocal() as audit_db:
        audit_actor = audit_db.get(User, actor_id)
        if audit_actor:
            audit(audit_db, audit_actor, 'employee.offline_alert_test', 'settings', 'employee_offline_alert', f'groups={len(groups)}; delivered={sum(1 for item in results if item["ok"])}')
    return {'ok': all(item['ok'] for item in results), 'results': results}

@app.get('/api/admin/attendance/config')
def get_attendance_config(db: Session = Depends(get_db), actor: User = Depends(admin)):
    require_plan_feature(actor, 'attendance')
    cfg = db.get(AttendanceBotConfig, 1)
    identities = db.query(EmployeeTelegramIdentity, User).join(User, User.id==EmployeeTelegramIdentity.user_id).order_by(User.username).all()
    return {'enabled': bool(cfg.enabled) if cfg else False, 'bot_id': cfg.bot_id if cfg else '', 'group_chat_id': cfg.group_chat_id if cfg else '', 'bot_token_configured': bool(cfg and cfg.bot_token_ciphertext), 'employees': [{'user_id':u.id,'username':u.username,'role':u.role,'telegram_user_id':ident.telegram_user_id} for ident,u in identities]}

@app.put('/api/admin/attendance/config')
def save_attendance_config(data: AttendanceBotConfigIn, db: Session = Depends(get_db), actor: User = Depends(admin)):
    require_plan_feature(actor, 'attendance')
    bot_id = (data.bot_id or '').strip()
    group_id = (data.group_chat_id or '').strip()
    token = (data.bot_token or '').strip()
    if bot_id and not re.fullmatch(r'\d{5,15}', bot_id):
        raise HTTPException(400, 'Bot ID must be numeric.')
    if group_id and not re.fullmatch(r'-?\d{5,20}', group_id):
        raise HTTPException(400, 'Group Chat ID must be a numeric Telegram chat ID.')
    if token and not re.fullmatch(r'\d{5,15}:[A-Za-z0-9_-]{20,}', token):
        raise HTTPException(400, 'Attendance Bot Token format is invalid.')
    token_bot_id = token.split(':',1)[0] if token else ''
    if token and bot_id and bot_id != token_bot_id:
        raise HTTPException(400, 'Bot ID does not match the numeric ID at the beginning of the Bot Token.')
    if token and not bot_id: bot_id = token_bot_id
    cfg = db.get(AttendanceBotConfig, 1)
    if cfg is None:
        cfg = AttendanceBotConfig(id=1, bot_token_ciphertext='', bot_id='', group_chat_id='', enabled=False, last_update_id=0); db.add(cfg)
    if token:
        cfg.bot_token_ciphertext = encrypt_session(token)
        if not bot_id: bot_id = token.split(':',1)[0]
    if not bot_id and cfg.bot_id: bot_id = cfg.bot_id
    cfg.bot_id, cfg.group_chat_id, cfg.enabled = bot_id, group_id, bool(data.enabled)
    if not cfg.enabled:
        db.query(EmployeeBreakState).update({EmployeeBreakState.break_started_at: None, EmployeeBreakState.last_return_at: datetime.now(timezone.utc)}, synchronize_session=False)
    # Keep track of removed mappings so a deleted Telegram ID cannot retain
    # an old offline-alert deduplication state. The live monitor also joins
    # against this mapping table on every cycle (no cached employee list).
    previous_user_ids = {row[0] for row in db.query(EmployeeTelegramIdentity.user_id).all()}
    seen_ids, seen_users = set(), set()
    for item in data.employees:
        telegram_id = str(item.telegram_user_id).strip()
        target = db.get(User, item.user_id)
        if not target or target.role not in ('employee','chatting','finding','online_service','admin') or not target.active:
            raise HTTPException(400, f'Invalid active employee account ID: {item.user_id}')
        if not re.fullmatch(r'\d{3,20}', telegram_id):
            raise HTTPException(400, f'Telegram user ID for {target.username} must be numeric.')
        if telegram_id in seen_ids or item.user_id in seen_users:
            raise HTTPException(400, 'Each employee and Telegram user ID can only appear once.')
        seen_ids.add(telegram_id); seen_users.add(item.user_id)
    db.query(EmployeeTelegramIdentity).delete(synchronize_session=False)
    for item in data.employees:
        db.add(EmployeeTelegramIdentity(user_id=item.user_id, telegram_user_id=str(item.telegram_user_id).strip()))
    removed_user_ids = previous_user_ids - seen_users
    if removed_user_ids:
        db.query(EmployeeAlertState).filter(EmployeeAlertState.user_id.in_(removed_user_ids)).update(
            {EmployeeAlertState.offline_key: '', EmployeeAlertState.notified_at: None},
            synchronize_session=False,
        )
    db.commit()
    audit(db, actor, 'employee.attendance_bot_config.update', 'settings', 'attendance_bot', f'enabled={cfg.enabled}; employees={len(data.employees)}')
    return {'ok': True, 'enabled': cfg.enabled, 'bot_id': cfg.bot_id, 'group_chat_id': cfg.group_chat_id, 'bot_token_configured': bool(cfg.bot_token_ciphertext), 'employees': len(data.employees)}

@app.get('/api/admin/attendance/records')
def get_attendance_records(user_id: int | None = None, db: Session = Depends(get_db), actor: User = Depends(admin)):
    require_plan_feature(actor, 'attendance')
    require_permission(actor, 'stats.view')
    tz = ZoneInfo('Asia/Yangon')
    now_local = datetime.now(tz)
    day_start = now_local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    query = db.query(EmployeeAttendanceEvent, User).join(User, User.id == EmployeeAttendanceEvent.user_id).filter(EmployeeAttendanceEvent.started_at >= day_start)
    if user_id is not None: query = query.filter(EmployeeAttendanceEvent.user_id == user_id)
    rows = query.order_by(desc(EmployeeAttendanceEvent.started_at)).limit(500).all()
    users = [u for u in db.query(User).filter(User.role.in_(('employee','chatting','finding','online_service','admin'))).order_by(User.username).all()
             if not u.username.startswith(f'deleted_{u.id}_')]
    now_utc = datetime.now(timezone.utc)
    total_count = db.query(func.count(EmployeeAttendanceEvent.id)).filter(EmployeeAttendanceEvent.started_at >= day_start).scalar() or 0
    count_query = db.query(func.count(EmployeeAttendanceEvent.id)).filter(EmployeeAttendanceEvent.started_at >= day_start)
    if user_id is not None: count_query = count_query.filter(EmployeeAttendanceEvent.user_id == user_id)
    category_query = db.query(EmployeeAttendanceEvent.break_type, func.count(EmployeeAttendanceEvent.id)).filter(EmployeeAttendanceEvent.started_at >= day_start)
    if user_id is not None: category_query = category_query.filter(EmployeeAttendanceEvent.user_id == user_id)
    raw_counts = dict(category_query.group_by(EmployeeAttendanceEvent.break_type).all())
    type_counts = {name: int(raw_counts.get(name, 0)) for name in ('Eat','Smoking','Pee','Tolied','Other')}
    return {'today_count': total_count, 'filtered_count': count_query.scalar() or 0, 'type_counts': type_counts, 'employees': [{'id':u.id,'username':u.username} for u in users], 'records': [{'id':e.id,'user_id':u.id,'username':u.username,'break_type':e.break_type,'started_at':utc_iso(e.started_at),'returned_at':utc_iso(e.returned_at),'duration_seconds':(e.duration_seconds if e.duration_seconds is not None else max(0, int((now_utc - (e.started_at if e.started_at.tzinfo else e.started_at.replace(tzinfo=timezone.utc))).total_seconds())))} for e,u in rows]}

class AttendanceIngestIn(BaseModel):
    action: str = Field(min_length=1, max_length=16)
    telegram_user_id: str = Field(min_length=3, max_length=20)
    group_chat_id: str = Field(min_length=3, max_length=20)
    break_type: str = Field(default='Other', max_length=20)
    event_at: str = Field(default='', max_length=64)
    event_id: str = Field(default='', max_length=80)

def _parse_attendance_event_time(value: str, now_utc: datetime | None = None) -> datetime:
    now_utc = now_utc or datetime.now(timezone.utc)
    if not value:
        return now_utc
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        raise HTTPException(400, 'event_at must be an ISO-8601 timestamp.')
    event_time = parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)
    age_seconds = (now_utc - event_time).total_seconds()
    if age_seconds < -300 or age_seconds > 7 * 24 * 60 * 60:
        raise HTTPException(400, 'event_at is outside the accepted time window.')
    return event_time

def _validate_attendance_group_id(expected: str, supplied: str):
    expected = (expected or '').strip()
    supplied = (supplied or '').strip()
    if not expected:
        raise HTTPException(503, 'Attendance group ID is not configured in the admin dashboard.')
    if not supplied or not hmac.compare_digest(expected, supplied):
        raise HTTPException(403, 'Unexpected or missing attendance group ID.')


def _normalize_break_type(value: str) -> str:
    aliases = {
        'eat':'Eat', 'eating':'Eat', 'smoking':'Smoking', 'pee':'Pee',
        'toilet':'Tolied', 'toliet':'Tolied', 'tolied':'Tolied', 'other':'Other'
    }
    normalized = aliases.get((value or 'Other').strip().lower())
    if not normalized:
        raise HTTPException(400, 'break_type must be Eat, Smoking, Pee, Tolied, or Other.')
    return normalized

@app.post('/api/integrations/attendance/events')
def ingest_attendance_event(data: AttendanceIngestIn, x_attendance_secret: str = Header(default=''), db: Session = Depends(get_db)):
    """Receive authenticated, idempotent events from the separate Bot A service.

    This service never polls Telegram and never calls getUpdates.
    """
    secret = settings.attendance_ingest_secret
    if not secret or len(secret) < 32:
        raise HTTPException(503, 'Attendance event integration is not securely configured.')
    if not hmac.compare_digest(x_attendance_secret or '', secret):
        raise HTTPException(401, 'Invalid attendance integration secret.')

    cfg = db.get(AttendanceBotConfig, 1)
    if not cfg or not cfg.enabled:
        raise HTTPException(409, 'Attendance integration is disabled in the admin dashboard.')
    _validate_attendance_group_id(cfg.group_chat_id, data.group_chat_id)

    action = data.action.strip().lower()
    if action not in ('break', 'start', 'out', 'return', 'back', 'in', 'checkin', 'checkout'):
        raise HTTPException(400, 'action must be break or return.')
    telegram_user_id = data.telegram_user_id.strip()
    if not re.fullmatch(r'\d{3,20}', telegram_user_id):
        raise HTTPException(400, 'telegram_user_id must be numeric.')
    event_id = data.event_id.strip()
    if event_id and not re.fullmatch(r'[A-Za-z0-9._:-]{8,80}', event_id):
        raise HTTPException(400, 'event_id has an invalid format.')

    # Resolve the live mapping before duplicate-event acknowledgement. A Bot A
    # instance may still retry an event for an ID that was deleted in the admin
    # table; such an ID must be rejected even if its event_id was seen before.
    identity = db.query(EmployeeTelegramIdentity).filter_by(telegram_user_id=telegram_user_id).first()
    if not identity:
        raise HTTPException(404, 'Telegram user ID is not mapped to an employee.')
    employee = db.get(User, identity.user_id)
    if not employee or not employee.active or employee.role not in ('employee', 'chatting', 'finding', 'online_service', 'admin'):
        raise HTTPException(404, 'Mapped employee is not active.')

    if event_id:
        previous = db.query(AttendanceIngestReceipt).filter_by(event_id=event_id).first()
        if previous:
            return {'ok': True, 'duplicate': True, 'employee_id': previous.user_id}

    now_utc = datetime.now(timezone.utc)
    event_time = _parse_attendance_event_time(data.event_at, now_utc)
    state = db.get(EmployeeBreakState, employee.id)
    if state is None:
        state = EmployeeBreakState(user_id=employee.id)
        db.add(state)

    if action == 'checkout':
        # A completed shift is an intentional off-duty state, not an unexpected
        # browser disconnect. Keep it until the next check-in event.
        state.break_started_at = None
        state.last_action = 'checkout'
    elif action == 'checkin':
        state.break_started_at = None
        state.last_action = 'checkin'
        state.last_return_at = event_time
    elif action in ('break', 'start', 'out'):
        if state.break_started_at is None:
            reason = _normalize_break_type(data.break_type)
            state.break_started_at = event_time
            state.last_action = 'break'
            db.add(EmployeeAttendanceEvent(user_id=employee.id, break_type=reason, started_at=event_time))
        else:
            return {'ok': True, 'duplicate': True, 'employee': employee.username, 'action': 'break'}
    else:
        if state.break_started_at is not None:
            started = state.break_started_at
            if started.tzinfo is None:
                started = started.replace(tzinfo=timezone.utc)
            event = (db.query(EmployeeAttendanceEvent)
                     .filter(EmployeeAttendanceEvent.user_id == employee.id,
                             EmployeeAttendanceEvent.returned_at.is_(None))
                     .order_by(desc(EmployeeAttendanceEvent.started_at)).first())
            if event:
                event.returned_at = event_time
                event.duration_seconds = max(0, int((event_time - started).total_seconds()))
        state.break_started_at = None
        state.last_return_at = event_time
        state.last_action = 'back'

    if event_id:
        db.add(AttendanceIngestReceipt(event_id=event_id, user_id=employee.id, action=action))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        if event_id and db.query(AttendanceIngestReceipt).filter_by(event_id=event_id).first():
            return {'ok': True, 'duplicate': True, 'employee_id': employee.id}
        raise
    return {'ok': True, 'duplicate': False, 'employee': employee.username, 'action': action, 'recorded_at': utc_iso(event_time)}

def _employee_offline_alert_window(now_local: datetime) -> bool:
    """Myanmar-time monitoring window: 20:45 inclusive through 09:30 exclusive."""
    return (now_local.hour > 20 or (now_local.hour == 20 and now_local.minute >= 45)
            or now_local.hour < 9 or (now_local.hour == 9 and now_local.minute < 30))


def _offline_alert_due(offline_since: datetime, now_utc: datetime | None = None, threshold_seconds: int = 900) -> bool:
    now_utc = now_utc or datetime.now(timezone.utc)
    if offline_since.tzinfo is None:
        offline_since = offline_since.replace(tzinfo=timezone.utc)
    return (now_utc - offline_since).total_seconds() >= threshold_seconds


async def employee_offline_alert_loop():
    """Poll presence without holding database connections during Telegram HTTP calls."""
    import httpx
    tz = ZoneInfo('Asia/Yangon')
    while True:
        try:
            now_local = datetime.now(tz)
            in_window = _employee_offline_alert_window(now_local)
            if in_window:
                jobs = []
                bot_token = ''
                recipients = []
                with SessionLocal() as db:
                    cfg = db.get(EmployeeAlertConfig, 1)
                    if cfg and cfg.enabled and cfg.bot_token_ciphertext:
                        try:
                            bot_token = decrypt_session(cfg.bot_token_ciphertext)
                            configured_recipients = json.loads(cfg.chat_ids or '[]')
                            if not isinstance(configured_recipients, list):
                                configured_recipients = []
                            recipients = [str(value).strip() for value in configured_recipients
                                          if _is_telegram_group_chat_id(str(value))]
                            ignored_private_count = len(configured_recipients) - len(recipients)
                            if ignored_private_count:
                                print(f'offline alert: ignored {ignored_private_count} private/non-group recipient IDs; configure employee identities under attendance settings')
                        except Exception:
                            bot_token, recipients = '', []

                    if bot_token and recipients:
                        # Only employees with a currently saved Telegram User ID
                        # mapping are eligible for offline monitoring. This query is
                        # re-evaluated every cycle, so deleting an ID takes effect
                        # immediately without relying on a stale in-memory list.
                        mapped_users = db.query(User, EmployeeTelegramIdentity.telegram_user_id).join(
                            EmployeeTelegramIdentity, EmployeeTelegramIdentity.user_id == User.id
                        ).filter(
                            User.active.is_(True),
                            User.role.in_(('employee', 'chatting', 'finding', 'admin')),
                        ).all()
                        users = [user for user, telegram_id in mapped_users
                                 if re.fullmatch(r'\d{3,20}', str(telegram_id or '').strip())]
                        for user in users:
                            latest = db.query(PresenceSession).filter(
                                PresenceSession.user_id == user.id
                            ).order_by(desc(PresenceSession.last_seen)).first()
                            if not latest:
                                continue
                            last_seen = latest.last_seen
                            if last_seen.tzinfo is None:
                                last_seen = last_seen.replace(tzinfo=timezone.utc)
                            online = latest.is_active and (datetime.now(timezone.utc) - last_seen).total_seconds() <= 300
                            break_state = db.get(EmployeeBreakState, user.id)
                            if break_state and (break_state.break_started_at or break_state.last_action == 'checkout'):
                                continue
                            state = db.query(EmployeeAlertState).filter_by(user_id=user.id).first()
                            if online:
                                if state and state.offline_key:
                                    state.offline_key = ''
                                    state.notified_at = None
                                continue

                            offline_since = latest.logout_at or last_seen
                            if offline_since.tzinfo is None:
                                offline_since = offline_since.replace(tzinfo=timezone.utc)
                            if break_state and break_state.last_return_at:
                                returned = break_state.last_return_at
                                if returned.tzinfo is None:
                                    returned = returned.replace(tzinfo=timezone.utc)
                                offline_since = max(offline_since, returned)
                            check_now_utc = datetime.now(timezone.utc)
                            elapsed = (check_now_utc - offline_since).total_seconds()
                            if not _offline_alert_due(offline_since, check_now_utc, 900):
                                continue
                            event_key = offline_since.astimezone(timezone.utc).isoformat(timespec='seconds')
                            if state and state.offline_key == event_key and state.notified_at:
                                continue
                            since_local = offline_since.astimezone(tz)
                            duration_minutes = int(elapsed // 60)
                            duration_text = (f'{duration_minutes // 60}h {duration_minutes % 60}m'
                                             if duration_minutes >= 60 else f'{duration_minutes} minutes')
                            message = (f'Employee: {user.username}\nStatus: Offline\n'
                                       f'Offline since: {since_local.strftime("%Y-%m-%d %H:%M:%S")} (MMT)\n'
                                       f'Offline duration: {duration_text}\n'
                                       f'Alert time: {now_local.strftime("%Y-%m-%d %H:%M:%S")} (MMT)')
                            jobs.append((user.id, event_key, message))
                    db.commit()

                # Telegram API requests run after the SQL session has been closed.
                if bot_token and recipients and jobs:
                    async with httpx.AsyncClient(timeout=4.0) as client:
                        for user_id, event_key, message in jobs:
                            delivered = True
                            for chat_id in recipients:
                                try:
                                    resp = await client.post(
                                        f'https://api.telegram.org/bot{bot_token}/sendMessage',
                                        json={'chat_id': chat_id, 'text': message}
                                    )
                                    resp.raise_for_status()
                                    if not resp.json().get('ok'):
                                        delivered = False
                                except Exception as exc:
                                    delivered = False
                                    print('employee offline alert group delivery failed:', type(exc).__name__, str(exc)[:240])
                            if delivered:
                                with SessionLocal() as db:
                                    state = db.query(EmployeeAlertState).filter_by(user_id=user_id).first()
                                    if state is None:
                                        db.add(EmployeeAlertState(
                                            user_id=user_id, offline_key=event_key,
                                            notified_at=datetime.now(timezone.utc)
                                        ))
                                    else:
                                        state.offline_key = event_key
                                        state.notified_at = datetime.now(timezone.utc)
                                    db.commit()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            print('employee offline alert monitor error:', repr(exc))
        await asyncio.sleep(120)

@app.get('/api/admin/employee-ip-rules')
def list_employee_ip_rules(db: Session = Depends(get_db), actor: User = Depends(admin)):
    if actor.role != 'superadmin':
        raise HTTPException(403, 'Only Super Admin can manage employee IP rules')
    rows = db.query(EmployeeIPRule).order_by(EmployeeIPRule.user_id, EmployeeIPRule.rule_type, EmployeeIPRule.ip_address).all()
    users = {u.id: u for u in db.query(User).filter(User.id.in_({r.user_id for r in rows})).all()} if rows else {}
    return [{'id': r.id, 'user_id': r.user_id, 'username': users[r.user_id].username if r.user_id in users else '',
             'ip_address': r.ip_address, 'rule_type': r.rule_type, 'note': r.note} for r in rows]

@app.post('/api/admin/employee-ip-rules')
def add_employee_ip_rule(data: dict, db: Session = Depends(get_db), actor: User = Depends(admin)):
    if actor.role != 'superadmin':
        raise HTTPException(403, 'Only Super Admin can manage employee IP rules')
    try:
        user_id = int(data.get('user_id'))
        ip = str(ipaddress.ip_address(str(data.get('ip_address', '')).strip()))
    except (TypeError, ValueError):
        raise HTTPException(400, 'Enter a valid IPv4 or IPv6 address and employee.')
    rule_type = str(data.get('rule_type', 'allow')).lower()
    if rule_type not in ('allow', 'block'):
        raise HTTPException(400, 'Rule type must be allow or block.')
    user = db.get(User, user_id)
    if not user or not user.active or user.role not in ('employee', 'chatting', 'finding', 'online_service'):
        raise HTTPException(400, 'Choose an active employee account.')
    existing = db.query(EmployeeIPRule).filter_by(user_id=user_id, ip_address=ip, rule_type=rule_type).first()
    if existing:
        return {'ok': True, 'id': existing.id, 'existing': True}
    row = EmployeeIPRule(user_id=user_id, ip_address=ip, rule_type=rule_type, note=str(data.get('note', '') or '')[:255])
    db.add(row); db.commit(); db.refresh(row)
    _invalidate_global_ip_block_cache(ip)
    audit(db, actor, 'employee.ip_rule.add', 'user', user_id, f'{rule_type}:{ip}')
    return {'ok': True, 'id': row.id}

@app.delete('/api/admin/employee-ip-rules/{rule_id}')
def delete_employee_ip_rule(rule_id: int, db: Session = Depends(get_db), actor: User = Depends(admin)):
    if actor.role != 'superadmin':
        raise HTTPException(403, 'Only Super Admin can manage employee IP rules')
    row = db.get(EmployeeIPRule, rule_id)
    if not row: raise HTTPException(404, 'IP rule not found')
    audit(db, actor, 'employee.ip_rule.delete', 'user', row.user_id, f'{row.rule_type}:{row.ip_address}')
    ip = row.ip_address
    db.delete(row); db.commit()
    _invalidate_global_ip_block_cache(ip)
    return {'ok': True}

@app.get('/api/admin/stats')
def stats(db:Session=Depends(get_db), actor:User=Depends(admin)):
    require_permission(actor, 'stats.view')
    now_utc = datetime.now(timezone.utc)
    local_now = datetime.now(ZoneInfo('Asia/Yangon'))
    today_start = local_now.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    employee_roles = ('employee', 'chatting', 'finding', 'online_service')
    visible_roles = employee_roles + ('admin',)
    users = [u for u in db.query(User).filter(User.role.in_(visible_roles)).order_by(User.role, User.username).all()
             if not u.username.startswith(f'deleted_{u.id}_')]
    user_ids = [u.id for u in users]
    usernames = [u.username for u in users]

    # Batch-load presence, assignments, message counts and audit activity to avoid
    # the previous per-user query pattern that became slow as staff grew.
    presence_rows = (db.query(PresenceSession)
                     .filter(PresenceSession.user_id.in_(user_ids))
                     .all()) if user_ids else []
    latest_by_user = {}
    # Prefer any currently active session with a fresh heartbeat. If none exists,
    # retain the newest historical row for accurate last-login/last-logout display.
    for row in presence_rows:
        last = row.last_seen if row.last_seen.tzinfo else row.last_seen.replace(tzinfo=timezone.utc)
        current = latest_by_user.get(row.user_id)
        fresh_active = bool(row.is_active and (now_utc - last).total_seconds() <= 300)
        current_fresh_active = bool(current and current[1].is_active and
                                    (now_utc - current[0]).total_seconds() <= 300)
        if current is None or (fresh_active and not current_fresh_active) or (
            fresh_active == current_fresh_active and last > current[0]
        ):
            latest_by_user[row.user_id] = (last, row)

    assignment_rows = (db.query(Assignment.user_id, Assignment.customer_id, Assignment.assigned_at)
                       .filter(Assignment.user_id.in_(user_ids), Assignment.active.is_(True)).all()) if user_ids else []
    assigned_by_user = {}
    today_received_by_user = {}
    customer_to_users = {}
    for uid, cid, assigned_at in assignment_rows:
        assigned_by_user.setdefault(uid, set()).add(cid)
        customer_to_users.setdefault(cid, set()).add(uid)
        stamp = assigned_at if assigned_at and assigned_at.tzinfo else (assigned_at.replace(tzinfo=timezone.utc) if assigned_at else None)
        if stamp and stamp >= today_start:
            today_received_by_user[uid] = today_received_by_user.get(uid, 0) + 1

    attendance_by_user = {}
    attendance_rows = (db.query(EmployeeAttendanceEvent.user_id, EmployeeAttendanceEvent.break_type,
                                func.count(EmployeeAttendanceEvent.id))
                      .filter(EmployeeAttendanceEvent.user_id.in_(user_ids),
                              EmployeeAttendanceEvent.started_at >= today_start)
                      .group_by(EmployeeAttendanceEvent.user_id, EmployeeAttendanceEvent.break_type).all()) if user_ids else []
    for attendance_user_id, break_type, count in attendance_rows:
        attendance_by_user.setdefault(attendance_user_id, {})[break_type] = int(count)

    sent_by_user = dict(db.query(Message.sender_label, func.count(Message.id))
                        .filter(Message.sender_label.in_(usernames), Message.direction == 'out',
                                 Message.sent_at >= today_start)
                        .group_by(Message.sender_label).all()) if usernames else {}
    inbound_by_customer = dict(db.query(Message.customer_id, func.count(Message.id))
                               .filter(Message.customer_id.in_(list(customer_to_users) or [-1]),
                                       Message.direction == 'in', Message.sent_at >= today_start)
                               .group_by(Message.customer_id).all()) if customer_to_users else {}

    creator_ids = {u.created_by_user_id for u in users if u.created_by_user_id}
    audit_rows = (db.query(AuditLog).filter(AuditLog.target_type == 'user',
                                            AuditLog.target_id.in_([str(uid) for uid in user_ids]))
                  .order_by(desc(AuditLog.created_at)).limit(500).all()) if user_ids else []
    last_op_by_user = {}
    for row in audit_rows:
        try:
            target_id = int(row.target_id)
        except (TypeError, ValueError):
            continue
        if target_id not in last_op_by_user and row.actor_user_id != target_id:
            last_op_by_user[target_id] = row
    related_user_ids = creator_ids | {r.actor_user_id for r in last_op_by_user.values() if r.actor_user_id}
    related_users = {u.id: u for u in db.query(User).filter(User.id.in_(related_user_ids)).all()} if related_user_ids else {}

    break_state_by_user = {
        row.user_id: row
        for row in (db.query(EmployeeBreakState)
                    .filter(EmployeeBreakState.user_id.in_(user_ids)).all() if user_ids else [])
    }
    active_break_by_user = {}
    if user_ids:
        active_break_rows = (db.query(EmployeeAttendanceEvent)
                             .filter(EmployeeAttendanceEvent.user_id.in_(user_ids),
                                     EmployeeAttendanceEvent.returned_at.is_(None))
                             .order_by(desc(EmployeeAttendanceEvent.started_at)).all())
        for event in active_break_rows:
            active_break_by_user.setdefault(event.user_id, event)

    staff = []
    for u in users:
        presence = latest_by_user.get(u.id)
        last_seen, session = presence if presence else (None, None)
        online = bool(session and session.is_active and last_seen and (now_utc - last_seen).total_seconds() <= 300 and u.active)
        assigned_customer_ids = assigned_by_user.get(u.id, set())
        today_inbound = sum(inbound_by_customer.get(cid, 0) for cid in assigned_customer_ids)
        login_at = session.login_at if session else None
        logout_at = session.logout_at if session else None
        if login_at and login_at.tzinfo is None: login_at = login_at.replace(tzinfo=timezone.utc)
        if logout_at and logout_at.tzinfo is None: logout_at = logout_at.replace(tzinfo=timezone.utc)
        online_seconds = int(max(0, ((now_utc if online else (logout_at or last_seen)) - login_at).total_seconds())) if login_at and (online or logout_at or last_seen) else 0
        offline_base = (session.logout_at if session and session.logout_at else last_seen)
        offline_base = offline_base if not offline_base or offline_base.tzinfo else offline_base.replace(tzinfo=timezone.utc)
        break_state = break_state_by_user.get(u.id)
        on_break = bool(break_state and break_state.break_started_at)
        active_break = active_break_by_user.get(u.id) if on_break else None
        if on_break:
            offline_seconds = 0
        else:
            if break_state and break_state.last_return_at and offline_base:
                returned = break_state.last_return_at
                if returned.tzinfo is None: returned = returned.replace(tzinfo=timezone.utc)
                offline_base = max(offline_base, returned)
            offline_seconds = int(max(0, (now_utc - offline_base).total_seconds())) if (not online and offline_base) else None
        creator = related_users.get(u.created_by_user_id) if u.created_by_user_id else None
        last_op = last_op_by_user.get(u.id)
        operator = related_users.get(last_op.actor_user_id) if last_op and last_op.actor_user_id else None
        staff.append({
            'id': u.id, 'public_id': u.public_id, 'username': u.username, 'role': u.role,
            'active': u.active, 'online': online, 'channel': session.channel if session else 'Telegram',
            'login_at': utc_iso(login_at), 'logout_at': utc_iso(logout_at), 'last_seen': utc_iso(last_seen),
            'online_seconds': online_seconds, 'offline_seconds': offline_seconds, 'on_break': on_break, 'break_type': active_break.break_type if active_break else '',
            'today_received_members': today_received_by_user.get(u.id, 0), 'today_member_messages': today_inbound,
            'today_sent_messages': sent_by_user.get(u.username, 0), 'assigned_members': len(assigned_customer_ids),
            'active_conversations': len(assigned_customer_ids), 'online_members': int(online),
            'today_attendance_count': sum(attendance_by_user.get(u.id, {}).values()),
            'today_attendance_types': {name: attendance_by_user.get(u.id, {}).get(name, 0)
                                       for name in ('Eat', 'Smoking', 'Pee', 'Tolied', 'Other')},
            'created_at': utc_iso(u.created_at), 'created_by': creator.username if creator else 'System',
            'last_operator': operator.username if operator else (creator.username if creator else 'System'),
            'last_operation': last_op.action if last_op else 'user.create'
        })
    active_assignments = db.query(func.count(func.distinct(Assignment.customer_id))).filter(Assignment.active.is_(True), Assignment.user_id.in_(user_ids)).scalar() or 0
    online_count = sum(1 for item in staff if item['online'])
    today_new = db.query(func.count(Assignment.id)).filter(Assignment.assigned_at >= today_start, Assignment.user_id.in_(user_ids)).scalar() or 0
    today_messages = db.query(func.count(Message.id)).filter(Message.sent_at >= today_start).scalar() or 0
    return {
        'employees': len(users), 'online_last_5m': online_count, 'online_members': online_count,
        'active_conversations': active_assignments, 'today_received': today_new,
        'today_messages': today_messages, 'telegram_accounts': db.query(func.count(TgAccount.id)).filter(TgAccount.status != 'deleted').scalar() or 0,
        'telegram_accounts_connected': db.query(func.count(TgAccount.id)).filter(TgAccount.status == 'connected').scalar() or 0,
        'today_attendance_count': db.query(func.count(EmployeeAttendanceEvent.id)).filter(EmployeeAttendanceEvent.started_at >= today_start).scalar() or 0,
        'staff': staff
    }

@app.get('/api/admin/audit')
def audit_logs(limit:int=100,db:Session=Depends(get_db),actor:User=Depends(admin)):
    require_permission(actor, 'stats.view')
    rows=db.query(AuditLog).order_by(desc(AuditLog.created_at)).limit(min(limit,500)).all()
    return [{'actor_user_id':r.actor_user_id,'actor_username':(db.get(User, r.actor_user_id).username if r.actor_user_id and db.get(User, r.actor_user_id) else 'System'),'action':r.action,'target_type':r.target_type,'target_id':r.target_id,'detail':r.detail,'created_at':r.created_at.isoformat()} for r in rows]

@app.get('/api/health')
def health(): return {'ok':True,'service':'telegram-crm','version':'7.9.8'}

@app.get('/api/health/ready')
def readiness(db: Session = Depends(get_db)):
    try:
        db.execute(text('SELECT 1'))
    except Exception as exc:
        raise HTTPException(503, f'Database is not ready: {type(exc).__name__}')
    return {'ok': True, 'database': 'connected', 'database_dialect': engine.dialect.name, 'telegram_restore': 'running' if getattr(app.state, 'telegram_restore_task', None) and not app.state.telegram_restore_task.done() else 'finished'}

@app.get('/api/admin/diagnostics')
def diagnostics(db: Session = Depends(get_db), actor: User = Depends(admin)):
    require_permission(actor, 'stats.view')
    try:
        db.execute(text('SELECT 1'))
        database_status = 'connected'
    except Exception as exc:
        database_status = f'error: {type(exc).__name__}'
    accounts = db.query(TgAccount).all() if database_status == 'connected' else []
    active_superadmins = db.query(User).filter(User.role == 'superadmin', User.active.is_(True)).all() if database_status == 'connected' else []
    return {
        'database': database_status,
        'database_dialect': engine.dialect.name,
        'database_url_configured': bool(os.getenv('DATABASE_URL')),
        'telegram_api_configured': bool(settings.telegram_api_id and settings.telegram_api_hash),
        'session_encryption_configured': bool(settings.session_encryption_key),
        'jwt_secret_configured': bool(os.getenv('JWT_SECRET') and len(settings.jwt_secret) >= 32),
        'attendance_ingest_configured': bool(settings.attendance_ingest_secret and len(settings.attendance_ingest_secret) >= 32),
        'cors_origins_configured': bool(_configured_origins),
        'active_superadmins_2fa_enabled': bool(active_superadmins) and all(u.totp_enabled for u in active_superadmins),
        'active_superadmins_total': len(active_superadmins),
        'telegram_accounts_total': len([a for a in accounts if a.status != 'deleted']),
        'telegram_accounts_connected': len([a for a in accounts if a.status == 'connected']),
        'telegram_clients_restored': len(tg._clients),
        'telegram_restore_running': bool(getattr(app.state, 'telegram_restore_task', None) and not app.state.telegram_restore_task.done()),
        'database_pool_size': engine.pool.size() if hasattr(engine.pool, 'size') else None,
        'database_pool_checked_out': engine.pool.checkedout() if hasattr(engine.pool, 'checkedout') else None,
    }
