import asyncio, re, os, mimetypes, time, uuid
from types import SimpleNamespace
from datetime import datetime, timezone, timedelta
from telethon import TelegramClient, events, functions, types, utils
from telethon.sessions import StringSession
from telethon.errors import (
    SessionPasswordNeededError, PhoneCodeInvalidError, PhoneCodeExpiredError,
    PhoneNumberBannedError, FloodWaitError, AuthRestartError,
)
from sqlalchemy.exc import IntegrityError
from .config import settings
from .db import SessionLocal
from .models import TgAccount, Customer, Message, TelegramLoginChallenge, Assignment, ReadState
from .security import encrypt_session, decrypt_session

_clients: dict[int, TelegramClient] = {}
_pending: dict[str, dict] = {}

# Telegram work is isolated from HTTP request lifetimes. Each account is synced
# at most once at a time, with a small global concurrency cap for Hobby resources.
_ACCOUNT_RESTORE_SEMAPHORE = asyncio.Semaphore(2)
_ACCOUNT_SYNC_SEMAPHORE = asyncio.Semaphore(1)
_ACCOUNT_SYNC_TASKS: dict[int, asyncio.Task] = {}
_ACCOUNT_SYNC_STATUS: dict[int, dict] = {}
_BACKGROUND_TASKS: set[asyncio.Task] = set()
_AVATAR_SYNC_TASKS: dict[int, asyncio.Task] = {}
_ACCOUNT_SYNC_WANTS_HISTORY: set[int] = set()
_CUSTOMER_HISTORY_TASKS: dict[int, asyncio.Task] = {}
_CUSTOMER_HISTORY_STATUS: dict[int, dict] = {}
_AVATAR_SYNC_SEMAPHORE = asyncio.Semaphore(1)
_ACCOUNT_SEND_SEMAPHORES: dict[int, asyncio.Semaphore] = {}
_ACCOUNT_CLIENT_LOCKS: dict[int, asyncio.Lock] = {}
_ACCOUNT_INCOMING_SEMAPHORES: dict[int, asyncio.Semaphore] = {}
_LOG_THROTTLE_LAST: dict[str, float] = {}

def _log_throttled(key: str, *parts, interval: float = 60.0):
    now_mono = time.monotonic()
    last = _LOG_THROTTLE_LAST.get(key, 0.0)
    if now_mono - last >= interval:
        _LOG_THROTTLE_LAST[key] = now_mono
        print(*parts)


def _track_task(task: asyncio.Task):
    _BACKGROUND_TASKS.add(task)
    task.add_done_callback(_BACKGROUND_TASKS.discard)
    return task


def queue_account_sync(account_id: int, *, sync_messages: bool = False) -> dict:
    """Queue a deduplicated Telegram account sync and return without blocking HTTP."""
    current = _ACCOUNT_SYNC_TASKS.get(account_id)
    if current and not current.done():
        if sync_messages:
            _ACCOUNT_SYNC_WANTS_HISTORY.add(account_id)
        return {"queued": True, "already_running": True, "status": _ACCOUNT_SYNC_STATUS.get(account_id, {}).get("status", "queued")}

    async def runner():
        _ACCOUNT_SYNC_STATUS[account_id] = {"status": "queued", "started_at": None, "finished_at": None, "error": None}
        async with _ACCOUNT_SYNC_SEMAPHORE:
            client = _clients.get(account_id)
            if not client or not client.is_connected():
                _ACCOUNT_SYNC_STATUS[account_id] = {"status": "offline", "started_at": None, "finished_at": None, "error": "Telegram client is not connected"}
                return
            _ACCOUNT_SYNC_STATUS[account_id]["status"] = "running"
            _ACCOUNT_SYNC_STATUS[account_id]["started_at"] = datetime.now(timezone.utc).isoformat()
            try:
                result = await sync_dialogs(account_id, client, sync_messages=False)
                history_done = False
                if sync_messages or account_id in _ACCOUNT_SYNC_WANTS_HISTORY:
                    _ACCOUNT_SYNC_WANTS_HISTORY.discard(account_id)
                    history = await sync_dialog_messages(account_id, client)
                    result.update(history)
                    history_done = not bool(history.get('history_errors'))
                _ACCOUNT_SYNC_STATUS[account_id] = {
                    "status": "completed", "started_at": _ACCOUNT_SYNC_STATUS[account_id]["started_at"],
                    "finished_at": datetime.now(timezone.utc).isoformat(), "error": None,
                    "customer_count": result.get("customer_count", 0),
                    "messages_synced": result.get("messages_synced", 0),
                    "history_synced": history_done,
                    "history_errors": result.get('history_errors', [])[:10]
                }
            except asyncio.CancelledError:
                _ACCOUNT_SYNC_STATUS[account_id] = {"status": "cancelled", "started_at": None, "finished_at": datetime.now(timezone.utc).isoformat(), "error": "cancelled"}
                raise
            except Exception as exc:
                _ACCOUNT_SYNC_STATUS[account_id] = {"status": "error", "started_at": _ACCOUNT_SYNC_STATUS[account_id].get("started_at"), "finished_at": datetime.now(timezone.utc).isoformat(), "error": str(exc)[:300]}
                _log_throttled(f"account-sync-{account_id}", "background Telegram account sync failed:", account_id, type(exc).__name__, str(exc)[:180])

    task = _track_task(asyncio.create_task(runner()))
    _ACCOUNT_SYNC_TASKS[account_id] = task
    return {"queued": True, "already_running": False, "status": "queued"}


def account_sync_status(account_id: int) -> dict:
    return dict(_ACCOUNT_SYNC_STATUS.get(account_id, {"status": "idle"}))


def upload_root():
    path = os.path.abspath(settings.upload_dir)
    os.makedirs(path, exist_ok=True)
    return path

def message_media_kind(message):
    if not getattr(message, 'media', None):
        return ''
    if getattr(message, 'photo', None):
        return 'image'
    if getattr(message, 'video', None) or getattr(message, 'video_note', None):
        return 'video'
    if getattr(message, 'voice', None) or getattr(message, 'audio', None):
        return 'audio'
    file_info = getattr(message, 'file', None)
    mime = (getattr(file_info, 'mime_type', None) or '').lower()
    if mime.startswith('image/'):
        return 'image'
    if mime.startswith('video/'):
        return 'video'
    if mime.startswith('audio/'):
        return 'audio'
    return 'file'


def customer_label(entity):
    name = ' '.join(filter(None, [getattr(entity, 'first_name', ''), getattr(entity, 'last_name', '')])).strip()
    username = getattr(entity, 'username', '') or ''
    phone = getattr(entity, 'phone', '') or ''
    return name or (('@' + username) if username else '') or phone or getattr(entity, 'title', '') or 'Telegram User'

async def save_avatar(account_id: int, customer: Customer, entity):
    root = upload_root()
    path = os.path.join(root, f"avatar_{account_id}_{customer.telegram_peer_id}.jpg")
    saved = await _clients[account_id].download_profile_photo(entity, file=path)
    if saved and os.path.isfile(saved):
        customer.avatar_path = os.path.relpath(saved, root)
        return True
    if os.path.isfile(path):
        customer.avatar_path = os.path.relpath(path, root)
        return True
    return False

async def save_message_media(account_id: int, message, customer_id: int):
    """Persist Telegram photos, videos, documents and voice notes on the Railway volume."""
    try:
        if not getattr(message, 'media', None):
            return ''
        tg_file = getattr(message, 'file', None)
        size = getattr(tg_file, 'size', None)
        if size and size > 200 * 1024 * 1024:
            print(f'telegram media skipped (over 200 MB): message={getattr(message, "id", "?")} size={size}')
            return ''
        mime = getattr(tg_file, 'mime_type', None) or ''
        ext = getattr(tg_file, 'ext', None) or ''
        if not ext and mime:
            ext = mimetypes.guess_extension(mime) or ''
        if not ext:
            if getattr(message, 'photo', None):
                ext = '.jpg'
            elif getattr(message, 'voice', None) or getattr(message, 'audio', None):
                ext = '.ogg' if getattr(message, 'voice', None) else '.mp3'
            elif getattr(message, 'video', None) or getattr(message, 'video_note', None):
                ext = '.mp4'
            elif mime.lower().startswith('image/'):
                ext = mimetypes.guess_extension(mime) or '.jpg'
            elif mime.lower().startswith('video/'):
                ext = mimetypes.guess_extension(mime) or '.mp4'
            elif mime.lower().startswith('audio/'):
                ext = mimetypes.guess_extension(mime) or '.ogg'
            else:
                ext = '.bin'
        ext = re.sub(r'[^.A-Za-z0-9]', '', ext)[:12] or '.bin'
        root = upload_root()
        path = os.path.join(root, f"tg_{account_id}_{customer_id}_{message.id}{ext}")
        if os.path.isfile(path) and os.path.getsize(path) > 0:
            return path
        saved = await message.download_media(file=path)
        if saved and os.path.isfile(saved) and os.path.getsize(saved) > 0:
            return saved
        if os.path.isfile(path) and os.path.getsize(path) > 0:
            return path
        return ''
    except OSError as exc:
        print('telegram media storage error (check Railway Volume free space):', repr(exc))
        return ''
    except Exception as exc:
        print('telegram media download:', repr(exc))
        return ''



def normalize_telegram_phone(phone: str) -> str:
    """Normalize a user-entered international number to E.164-like +digits.

    Accepts spaces, parentheses, and hyphens, but never assumes a country.
    Telegram remains authoritative for whether the number is registered/valid.
    """
    raw = (phone or '').strip()
    if not raw:
        raise ValueError('请输入包含国家区号的 Telegram 手机号。')
    # Only formatting characters are discarded. Alphabetic input and extension
    # suffixes are rejected instead of silently turning into a different number.
    if re.search(r'[^+0-9()\s.-]', raw):
        raise ValueError('手机号只能包含 +、数字、空格、括号或连字符。')
    if raw.count('+') > 1 or ('+' in raw and not raw.lstrip().startswith('+')):
        raise ValueError('国家区号 + 只能出现在手机号最前面。')
    digits = re.sub(r'\D', '', raw)
    if not 8 <= len(digits) <= 15:
        raise ValueError('国际手机号必须包含 8–15 位数字（含国家区号）。')
    return '+' + digits


def mask_phone(phone: str) -> str:
    digits = re.sub(r'\D', '', phone)
    return ('+' + digits[:2] + '***' + digits[-3:]) if len(digits) > 5 else '***'


def _telegram_code_delivery(sent) -> dict:
    """Describe Telegram's actual SentCode response without claiming delivery."""
    sent_type_obj = getattr(sent, 'type', None)
    type_name = type(sent_type_obj).__name__ if sent_type_obj is not None else 'Unknown'
    labels = {
        'SentCodeTypeApp': ('app', 'Telegram 已登录设备的服务通知'),
        'SentCodeTypeSms': ('sms', 'Telegram 选择了短信渠道'),
        'SentCodeTypeCall': ('call', 'Telegram 选择了语音电话渠道'),
        'SentCodeTypeFlashCall': ('flash_call', 'Telegram 选择了闪呼验证'),
        'SentCodeTypeMissedCall': ('missed_call', 'Telegram 选择了未接来电验证'),
        'SentCodeTypeEmailCode': ('email', 'Telegram 选择了邮箱验证'),
        'SentCodeTypeFragmentSms': ('fragment_sms', 'Telegram 选择了 Fragment 短信渠道'),
        'SentCodeTypeFirebaseSms': ('firebase_sms', 'Telegram 选择了 Firebase 短信渠道'),
    }
    delivery, label = labels.get(type_name, ('unknown', f'Telegram 返回验证类型：{type_name}'))
    next_obj = getattr(sent, 'next_type', None)
    next_type = type(next_obj).__name__ if next_obj is not None else None
    return {
        'delivery_type': delivery,
        'delivery_label': label,
        'telegram_response_type': type_name,
        'next_delivery_type': next_type,
        'next_delivery_timeout': getattr(sent, 'timeout', None),
    }


def _telegram_code_route(sent) -> dict:
    sent_type = getattr(sent, 'type', None)
    type_name = type(sent_type).__name__ if sent_type is not None else 'Unknown'
    routes = {
        'SentCodeTypeApp': ('app', 'Telegram 已登录设备的服务通知'),
        'SentCodeTypeSms': ('sms', 'Telegram 选择了短信渠道'),
        'SentCodeTypeCall': ('call', 'Telegram 选择了语音电话'),
        'SentCodeTypeFlashCall': ('flash_call', 'Telegram 选择了闪呼验证'),
        'SentCodeTypeMissedCall': ('missed_call', 'Telegram 选择了未接来电验证'),
        'SentCodeTypeEmailCode': ('email', 'Telegram 选择了邮箱验证'),
        'SentCodeTypeFragmentSms': ('fragment_sms', 'Telegram 选择了 Fragment 短信渠道'),
        'SentCodeTypeFirebaseSms': ('firebase_sms', 'Telegram 选择了 Firebase 短信渠道'),
    }
    route, label = routes.get(type_name, ('unknown', f'Telegram 返回验证类型：{type_name}'))
    next_type = getattr(sent, 'next_type', None)
    return {
        'telegram_response_type': type_name,
        'delivery_type': route,
        'delivery_label': label,
        'next_delivery_type': type(next_type).__name__ if next_type is not None else None,
        'next_delivery_timeout': getattr(sent, 'timeout', None),
    }


async def begin_login(phone: str):
    """Start a real Telegram MTProto login and retain the exact client for sign_in.

    Telegram's sendCode RPC is authoritative. Once it returns a phone_code_hash,
    keep the connected client in memory immediately. Persisting a restart-recovery
    copy is best-effort: a database migration/pool issue must not throw away a
    challenge Telegram has already issued.
    """
    request_id = uuid.uuid4().hex[:12]
    if not settings.telegram_api_id or not settings.telegram_api_hash:
        raise RuntimeError('Railway 缺少 TELEGRAM_API_ID 或 TELEGRAM_API_HASH。')

    phone = normalize_telegram_phone(phone)

    client = TelegramClient(StringSession(), int(settings.telegram_api_id), settings.telegram_api_hash)
    stage = 'connect'
    keep_connected = False
    try:
        print(f'telegram auth [{request_id}] start phone={mask_phone(phone)}')
        await client.connect()
        if not client.is_connected():
            raise RuntimeError('Telegram MTProto 连接未建立，尚未请求验证码。')

        stage = 'auth.sendCode'
        # Keep the original v7.7.4/v7.8.4 Telethon RPC call sequence.
        sent = await client.send_code_request(phone)
        route = _telegram_code_route(sent)
        code_hash = getattr(sent, 'phone_code_hash', None)
        if not code_hash:
            raise RuntimeError(
                f"Telegram 返回 {route['telegram_response_type']}，但没有 phone_code_hash；无法继续授权。"
            )

        # Keep the challenge for every valid SentCode type Telegram returns.
        # The delivery channel is selected by Telegram; the user enters the code
        # received through that channel. The CRM does not request an SMS fallback.
        # Retain the exact connected client before touching PostgreSQL. If the
        # DB is temporarily unavailable, /complete can still use this challenge.
        _pending[code_hash] = {
            'client': client, 'phone': phone, 'phone_code_hash': code_hash,
            'stage': 'code', 'request_id': request_id,
            'created_at': datetime.now(timezone.utc), 'delivery_type': route['delivery_type'],
        }
        keep_connected = True

        challenge_persisted = False
        persist_error = None
        try:
            session_value = client.session.save()
            if not session_value:
                raise RuntimeError('Telethon did not produce a StringSession')
            db = SessionLocal()
            try:
                now = datetime.now(timezone.utc)
                db.query(TelegramLoginChallenge).filter(
                    TelegramLoginChallenge.expires_at < now
                ).delete(synchronize_session=False)
                old = db.query(TelegramLoginChallenge).filter_by(phone_code_hash=code_hash).first()
                if old:
                    db.delete(old)
                challenge = TelegramLoginChallenge(
                    phone_code_hash=code_hash,
                    phone_ciphertext=encrypt_session(phone),
                    session_ciphertext=encrypt_session(session_value),
                    stage='code',
                    request_id=request_id,
                    delivery_type=route['delivery_type'],
                    delivery_label=route['delivery_label'],
                    next_delivery_type=route.get('next_delivery_type') or '',
                    next_delivery_timeout=route.get('next_delivery_timeout'),
                    expires_at=now + timedelta(minutes=10),
                )
                db.add(challenge)
                db.commit()
                challenge_persisted = True
            finally:
                db.close()
        except Exception as exc:
            persist_error = f'{type(exc).__name__}: {str(exc)[:160]}'
            print(f'telegram auth [{request_id}] challenge persistence failed; in-memory login retained: {persist_error}')

        print(
            f"telegram auth [{request_id}] sendCode rpc_accepted=true "
            f"response={route['telegram_response_type']} route={route['delivery_type']} "
            f"next={route.get('next_delivery_type') or 'none'} timeout={route.get('next_delivery_timeout')} "
            f"delivery_receipt=unavailable hash_present=true "
            f"challenge_persisted={str(challenge_persisted).lower()} client_retained=true"
        )
        return {
            'request_id': request_id,
            # Echo only a masked destination so the admin can verify which
            # account Telegram was actually asked to authenticate.
            'phone_masked': mask_phone(phone),
            'phone_code_hash': code_hash,
            'telegram_request_accepted': True,
            'delivery_confirmed_by_telegram': False,
            'challenge_persisted': challenge_persisted,
            'persistence_warning': persist_error,
            **route,
        }
    except Exception as exc:
        print(f'telegram auth [{request_id}] failed stage={stage} error={type(exc).__name__}: {str(exc)[:220]}')
        raise
    finally:
        if client.is_connected() and not keep_connected:
            await client.disconnect()


async def _get_pending_login(code_hash: str):
    """Return an in-memory challenge or restore it from the encrypted DB row."""
    item = _pending.get(code_hash)
    if item:
        return item

    db = SessionLocal()
    try:
        row = db.query(TelegramLoginChallenge).filter_by(phone_code_hash=code_hash).first()
        if not row:
            return None
        expires_at = row.expires_at
        now = datetime.now(timezone.utc)
        if expires_at and expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at and expires_at <= now:
            db.delete(row)
            db.commit()
            return None
        phone = decrypt_session(row.phone_ciphertext)
        session_value = decrypt_session(row.session_ciphertext)
        request_id = row.request_id or 'restored'
        stage = row.stage or 'code'
        delivery_type = row.delivery_type or 'unknown'
    finally:
        db.close()

    client = TelegramClient(StringSession(session_value), int(settings.telegram_api_id), settings.telegram_api_hash)
    await client.connect()
    if not client.is_connected():
        raise RuntimeError('Telegram 授权会话恢复失败，请重新发送验证码。')
    item = {
        'client': client, 'phone': phone, 'phone_code_hash': code_hash,
        'stage': stage, 'request_id': request_id,
        'created_at': datetime.now(timezone.utc), 'delivery_type': delivery_type,
    }
    _pending[code_hash] = item
    print(f'telegram auth [{request_id}] pending challenge restored from encrypted database')
    return item


async def finish_login(code_hash: str, code: str = '', password: str | None = None, created_by_user_id: int | None = None):
    item = await _get_pending_login(code_hash)
    if not item:
        raise ValueError('Telegram 验证会话不存在或已超过有效期。请重新发送验证码，并使用最新验证码。')
    created = item.get('created_at')
    if created and datetime.now(timezone.utc) - created > timedelta(minutes=10):
        _pending.pop(code_hash, None)
        try:
            if item['client'].is_connected():
                await item['client'].disconnect()
        except Exception:
            pass
        db = SessionLocal()
        try:
            db.query(TelegramLoginChallenge).filter_by(phone_code_hash=code_hash).delete()
            db.commit()
        finally:
            db.close()
        raise ValueError('Telegram 验证会话已超过 10 分钟，请重新发送验证码。')

    client = item['client']
    request_id = item.get('request_id', 'unknown')
    # Do not replace the retained client or issue a second sendCode request here:
    # Telegram binds phone_code_hash to the exact challenge returned by begin_login.
    try:
        if not client.is_connected():
            await client.connect()
        if item.get('stage') == 'password':
            if not password:
                return {'needs_password': True, 'stage': 'password'}
            await client.sign_in(password=password)
        else:
            code = str(code or '').strip().replace(' ', '')
            if not code or not code.isdigit():
                raise ValueError('请输入 Telegram 已发送的数字验证码。')
            await client.sign_in(phone=item['phone'], code=code, phone_code_hash=item['phone_code_hash'])
    except SessionPasswordNeededError:
        item['stage'] = 'password'
        db = SessionLocal()
        try:
            row = db.query(TelegramLoginChallenge).filter_by(phone_code_hash=code_hash).first()
            if row:
                row.stage = 'password'
                db.commit()
        finally:
            db.close()
        print(f"telegram auth [{request_id}] code accepted; 2FA password required")
        return {'needs_password': True, 'stage': 'password'}
    except PhoneCodeInvalidError:
        print(f'telegram auth [{request_id}] complete rejected: PHONE_CODE_INVALID')
        raise ValueError('Telegram 验证码不正确。请使用本次最新验证码，不要使用上一次请求的验证码。')
    except PhoneCodeExpiredError:
        print(f'telegram auth [{request_id}] complete rejected: PHONE_CODE_EXPIRED')
        raise ValueError('Telegram 验证码已过期。请重新发送验证码后再输入。')
    except PhoneNumberBannedError:
        print(f'telegram auth [{request_id}] complete rejected: PHONE_NUMBER_BANNED')
        raise ValueError('Telegram 拒绝此号码登录（PHONE_NUMBER_BANNED），请在 Telegram 官方客户端确认账号状态。')
    except FloodWaitError as exc:
        print(f'telegram auth [{request_id}] complete rate limited: FLOOD_WAIT_{exc.seconds}')
        raise ValueError(f'Telegram 暂时限制登录请求，请等待 {exc.seconds} 秒后再试。')
    except AuthRestartError:
        print(f'telegram auth [{request_id}] complete rejected: AUTH_RESTART')
        raise ValueError('Telegram 要求重新开始授权。请重新点击发送验证码，并使用最新验证码。')
    except Exception as exc:
        print(f'telegram auth [{request_id}] complete RPC failed: {type(exc).__name__}: {str(exc)[:180]}')
        raise

    if not await client.is_user_authorized():
        raise ValueError('Telegram 尚未确认授权成功，请检查最新验证码。')
    me = await client.get_me()
    session = client.session.save()
    db = SessionLocal()
    try:
        account = TgAccount(
            label=(me.first_name or 'Telegram') + (f' {me.last_name}' if me.last_name else ''),
            phone_masked=mask_phone(item['phone']),
            session_ciphertext=encrypt_session(session),
            status='connected',
            created_by_user_id=created_by_user_id
        )
        db.add(account)
        db.commit()
        db.refresh(account)
        _clients[account.id] = client
        _pending.pop(code_hash, None)
        db.query(TelegramLoginChallenge).filter_by(phone_code_hash=code_hash).delete()
        db.commit()
        attach_handlers(account.id, client)
        queue_account_sync(account.id, sync_messages=False)
        print(f"telegram auth [{item.get('request_id','unknown')}] authorized account_id={account.id} session_saved=true")
        return {'account_id': account.id, 'label': account.label, 'phone_masked': account.phone_masked}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


async def _process_incoming_message(account_id: int, event):
    """Persist both customer messages and messages sent from the linked Telegram app.

    Telegram's NewMessage event also fires for messages sent outside this CRM.
    Those outgoing events must be stored in the same messages table so employee
    workbenches see the linked account's complete conversation in real time.
    """
    try:
        is_outgoing = bool(getattr(event, 'out', False))
        # CRM-originated sends are written by their API route. A short delay lets
        # that route commit first, preventing the event handler from racing it.
        if is_outgoing:
            await asyncio.sleep(0.35)
            peer_entity = await event.get_chat()
            sender = peer_entity
        else:
            sender = await event.get_sender()
            if getattr(sender, 'bot', False):
                return

        peer_id = str(event.chat_id)
        if not peer_id or peer_id == 'None':
            return
        name = ' '.join(filter(None, [getattr(sender, 'first_name', ''), getattr(sender, 'last_name', '')])).strip()
        username = getattr(sender, 'username', '') or ''
        phone = getattr(sender, 'phone', '') or ''
        mid = str(event.id)
        sender_label = 'Agent' if is_outgoing else 'Customer'

        # Resolve/create the dialog row first. Existing Saved Messages metadata is
        # deliberately preserved; outgoing direct-chat events use the dialog peer.
        with SessionLocal() as db:
            customer = db.query(Customer).filter_by(account_id=account_id, telegram_peer_id=peer_id).first()
            if not customer:
                alias = customer_label(sender)
                if is_outgoing and not alias:
                    alias = 'Telegram User'
                customer = Customer(
                    account_id=account_id, telegram_peer_id=peer_id,
                    telegram_access_hash=str(getattr(sender, 'access_hash', '') or ''),
                    real_username=username, real_name=name, phone=phone,
                    alias=alias
                )
                db.add(customer)
                db.commit()
                db.refresh(customer)
                customer_id = customer.id
            else:
                # For outgoing messages, event.get_chat() is the recipient/dialog,
                # not the authenticated account. For incoming, sender is customer.
                if not customer.is_saved_messages:
                    customer.real_username = username or customer.real_username
                    customer.real_name = name or customer.real_name
                    customer.phone = phone or customer.phone
                    customer.telegram_access_hash = str(getattr(sender, 'access_hash', '') or customer.telegram_access_hash)
                    customer.alias = customer_label(sender) or customer.alias
                customer_id = customer.id
                db.commit()

            existing = db.query(Message).filter_by(customer_id=customer_id, telegram_message_id=mid).first()
            existing_missing_media = bool(existing and getattr(event.message, 'media', None) and (
                not existing.media_path or not os.path.isfile(os.path.join(upload_root(), existing.media_path))
            ))
            message_exists = existing is not None

        media_path = ''
        if getattr(event.message, 'media', None) and (not message_exists or existing_missing_media):
            media_path = await save_message_media(account_id, event.message, customer_id)

        with SessionLocal() as db:
            existing = db.query(Message).filter_by(customer_id=customer_id, telegram_message_id=mid).first()
            if existing:
                # A CRM send may already have inserted this Telegram message ID.
                # Only repair missing media; do not create a duplicate row.
                if existing_missing_media:
                    existing.media_type = message_media_kind(event.message)
                    existing.media_pending = not bool(media_path)
                    if media_path:
                        existing.media_path = os.path.relpath(media_path, upload_root())
                if is_outgoing and existing.direction != 'out':
                    existing.direction = 'out'
                    existing.sender_label = 'Agent'
            else:
                db.add(Message(
                    customer_id=customer_id, telegram_message_id=mid,
                    direction='out' if is_outgoing else 'in',
                    body=event.raw_text or '',
                    media_path=os.path.relpath(media_path, upload_root()) if media_path else '',
                    media_type=message_media_kind(event.message),
                    media_pending=bool(getattr(event.message, 'media', None) and not media_path),
                    sent_at=event.date or datetime.now(timezone.utc),
                    sender_label=sender_label
                ))
            try:
                db.commit()
            except IntegrityError:
                db.rollback()  # History sync/API send may have inserted the same message concurrently.
    except Exception as e:
        _log_throttled(f'message-handler-{account_id}', 'telegram message handler failed:', account_id, type(e).__name__, str(e)[:160])

def attach_handlers(account_id: int, client: TelegramClient):
    @client.on(events.NewMessage)
    async def on_message(event):
        semaphore = _ACCOUNT_INCOMING_SEMAPHORES.setdefault(account_id, asyncio.Semaphore(6))
        async with semaphore:
            await _process_incoming_message(account_id, event)

    @client.on(events.Raw)
    async def on_read_receipt(update):
        # Inbox updates mean the linked Telegram account has viewed incoming
        # customer messages; outbox updates mean the recipient read our messages.
        try:
            update_name=type(update).__name__
            is_inbox=update_name=='UpdateReadHistoryInbox'
            is_outbox=update_name=='UpdateReadHistoryOutbox'
            if not (is_inbox or is_outbox):
                return
            peer_id=str(utils.get_peer_id(update.peer))
            max_message_id=int(update.max_id or 0)
            if max_message_id<=0:
                return
            with SessionLocal() as db:
                customer=db.query(Customer).filter_by(
                    account_id=account_id,telegram_peer_id=peer_id
                ).first()
                if not customer:
                    return
                changed=False
                if is_inbox:
                    candidates=db.query(Message.id,Message.telegram_message_id).filter(
                        Message.customer_id==customer.id,Message.direction=='in'
                    ).all()
                    local_cursor=0
                    for local_id,telegram_id in candidates:
                        try:
                            if int(telegram_id)<=max_message_id:
                                local_cursor=max(local_cursor,int(local_id))
                        except (TypeError,ValueError):
                            continue
                    if local_cursor>0:
                        employee_ids={row[0] for row in db.query(Assignment.user_id).filter_by(
                            customer_id=customer.id,active=True
                        ).all()}
                        account_owner=db.query(TgAccount.assigned_user_id).filter(
                            TgAccount.id==customer.account_id
                        ).scalar()
                        if account_owner:
                            employee_ids.add(int(account_owner))
                        for employee_id in employee_ids:
                            state=db.query(ReadState).filter_by(
                                customer_id=customer.id,user_id=employee_id
                            ).first()
                            if state is None:
                                db.add(ReadState(customer_id=customer.id,user_id=employee_id,
                                                 last_read_message_id=local_cursor))
                                changed=True
                            elif int(state.last_read_message_id or 0)<local_cursor:
                                state.last_read_message_id=local_cursor
                                changed=True
                if is_outbox:
                    rows=db.query(Message).filter(
                        Message.customer_id==customer.id,
                        Message.direction=='out',
                        Message.read_by_recipient.is_(False)
                    ).all()
                    for row in rows:
                        try:
                            if int(row.telegram_message_id)<=max_message_id:
                                row.read_by_recipient=True
                                changed=True
                        except (TypeError,ValueError):
                            continue
                if changed:
                    db.commit()
        except Exception as exc:
            _log_throttled(f'read-receipt-{account_id}', 'telegram read receipt handler failed:', account_id, type(exc).__name__, str(exc)[:160])

async def collect_dialogs(client: TelegramClient):
    """Collect main and archived folders and explicitly include Saved Messages.

    Telethon's folder=0 is the regular chat list and folder=1 is Archived Chats.
    We preserve folder metadata so the admin CRM can distinguish archived chats.
    Saved Messages is an account-private dialog and is marked separately.
    """
    dialogs_by_peer = {}
    for folder in (0, 1):
        try:
            folder_dialogs = await client.get_dialogs(limit=None, folder=folder)
        except TypeError:
            if folder == 0:
                folder_dialogs = await client.get_dialogs(limit=None)
            else:
                break
        for item in folder_dialogs:
            peer_key = str(item.id)
            dialogs_by_peer[peer_key] = SimpleNamespace(
                id=item.id,
                entity=item.entity,
                folder_id=int(getattr(item, 'folder_id', folder) or folder),
                read_outbox_max_id=int(getattr(getattr(item, 'dialog', None), 'read_outbox_max_id', getattr(item, 'read_outbox_max_id', 0)) or 0),
                is_saved_messages=False
            )

    # Saved Messages may not be returned consistently by get_dialogs() across
    # Telegram account states / Telethon versions. Add it explicitly by self ID.
    try:
        me = await client.get_me()
        if me and getattr(me, 'id', None):
            key = str(me.id)
            dialogs_by_peer[key] = SimpleNamespace(
                id=me.id,
                entity=me,
                folder_id=2,
                read_outbox_max_id=0,
                is_saved_messages=True
            )
    except Exception as exc:
        print('telegram saved messages discovery:', repr(exc))

    return list(dialogs_by_peer.values())


async def _sync_missing_avatars(account_id: int, avatar_jobs):
    """Download Telegram avatars with bounded concurrency and retry transient timeouts."""
    async with _AVATAR_SYNC_SEMAPHORE:
        for entity, customer_id, peer_id in avatar_jobs:
            for attempt in range(2):
                try:
                    avatar_stub = SimpleNamespace(telegram_peer_id=peer_id, avatar_path='')
                    saved = await asyncio.wait_for(save_avatar(account_id, avatar_stub, entity), timeout=45)
                    if avatar_stub.avatar_path:
                        with SessionLocal() as db:
                            row = db.get(Customer, customer_id)
                            if row:
                                current_path = ''
                                if row.avatar_path:
                                    try:
                                        current_path = os.path.join(upload_root(), row.avatar_path)
                                    except Exception:
                                        current_path = ''
                                if not current_path or not os.path.isfile(current_path):
                                    row.avatar_path = avatar_stub.avatar_path
                                    db.commit()
                    break
                except Exception as exc:
                    _log_throttled(f'avatar-sync-{account_id}', 'telegram avatar background sync:', account_id, 'latest_error=', type(exc).__name__, str(exc)[:140])
                    if attempt == 0:
                        await asyncio.sleep(2)


async def sync_dialogs(account_id: int, client: TelegramClient, sync_messages: bool = True):
    """Index Telegram dialogs using short DB sessions; never hold a connection during Telegram I/O."""
    created = 0
    updated = 0
    eligible = []
    avatar_jobs = []
    dialogs = await collect_dialogs(client)

    for dialog in dialogs:
        entity = dialog.entity
        if getattr(entity, 'bot', False) or not getattr(entity, 'id', None):
            continue
        peer_id = str(dialog.id)
        is_saved_messages = bool(getattr(dialog, 'is_saved_messages', False))
        folder_id = 2 if is_saved_messages else int(getattr(dialog, 'folder_id', 0) or 0)
        name = 'Saved Messages' if is_saved_messages else ' '.join(filter(None, [
            getattr(entity, 'first_name', ''), getattr(entity, 'last_name', '')
        ])).strip()
        username = getattr(entity, 'username', '') or ''

        with SessionLocal() as db:
            customer = db.query(Customer).filter_by(account_id=account_id, telegram_peer_id=peer_id).first()
            if not customer:
                customer = Customer(
                    account_id=account_id, telegram_peer_id=peer_id,
                    telegram_access_hash=str(getattr(entity, 'access_hash', '') or ''),
                    real_username=username, real_name=name,
                    phone=getattr(entity, 'phone', '') or '',
                    alias='Saved Messages' if is_saved_messages else customer_label(entity),
                    dialog_folder=folder_id, is_saved_messages=is_saved_messages
                )
                db.add(customer)
                try:
                    db.commit()
                    db.refresh(customer)
                    created += 1
                except IntegrityError:
                    db.rollback()
                    customer = db.query(Customer).filter_by(account_id=account_id, telegram_peer_id=peer_id).first()
            else:
                customer.real_username = username
                customer.real_name = name
                customer.phone = getattr(entity, 'phone', '') or ''
                customer.telegram_access_hash = str(getattr(entity, 'access_hash', '') or customer.telegram_access_hash)
                customer.alias = 'Saved Messages' if is_saved_messages else customer_label(entity)
                customer.dialog_folder = folder_id
                customer.is_saved_messages = is_saved_messages
                db.commit()
                updated += 1
            customer_id = customer.id if customer else None
            avatar_missing = not bool(customer and customer.avatar_path and os.path.isfile(os.path.join(upload_root(), customer.avatar_path)))

        if customer_id is None:
            continue
        eligible.append((entity, customer_id))
        # Reconcile read receipts missed while Railway/client was offline using
        # Telegram's authoritative per-dialog read_outbox_max_id watermark.
        read_max_id = int(getattr(dialog, 'read_outbox_max_id', 0) or 0)
        if read_max_id > 0:
            with SessionLocal() as db:
                outgoing = db.query(Message).filter(
                    Message.customer_id == customer_id,
                    Message.direction == 'out',
                    Message.read_by_recipient.is_(False)
                ).all()
                changed = False
                for row in outgoing:
                    try:
                        if int(row.telegram_message_id) <= read_max_id:
                            row.read_by_recipient = True
                            changed = True
                    except (TypeError, ValueError):
                        continue
                if changed:
                    db.commit()

        # Queue photos separately. Customer names/IDs are indexed first so staff
        # can start working while slower Telegram photo downloads continue.
        if avatar_missing:
            avatar_jobs.append((entity, customer_id, peer_id))

    if avatar_jobs:
        existing_avatar_task = _AVATAR_SYNC_TASKS.get(account_id)
        if not existing_avatar_task or existing_avatar_task.done():
            avatar_task = _track_task(asyncio.create_task(_sync_missing_avatars(account_id, avatar_jobs)))
            _AVATAR_SYNC_TASKS[account_id] = avatar_task

    with SessionLocal() as db:
        archived_count = db.query(Customer).filter_by(account_id=account_id, dialog_folder=1).count()
        saved_messages_included = db.query(Customer).filter_by(account_id=account_id, is_saved_messages=True).count() > 0

    result = {
        'account_id': account_id,
        'dialog_count': len(dialogs),
        'customer_count': len(eligible),
        'created_count': created,
        'updated_count': updated,
        'archived_count': archived_count,
        'saved_messages_included': saved_messages_included,
        'messages_synced': 0,
        'history_pending': not sync_messages
    }
    if sync_messages:
        history = await sync_dialog_messages(account_id, client, eligible)
        result.update(history)
        result['history_pending'] = False
        # Re-apply Telegram read watermarks after historical outgoing messages
        # have been imported, so old messages also receive their true status.
        watermarks = {
            str(dialog.id): int(getattr(dialog, 'read_outbox_max_id', 0) or 0)
            for dialog in dialogs
            if int(getattr(dialog, 'read_outbox_max_id', 0) or 0) > 0
        }
        if watermarks:
            with SessionLocal() as db:
                customer_rows = db.query(Customer).filter_by(account_id=account_id).all()
                changed = False
                for customer in customer_rows:
                    watermark = watermarks.get(str(customer.telegram_peer_id), 0)
                    if watermark <= 0:
                        continue
                    outgoing = db.query(Message).filter(
                        Message.customer_id == customer.id,
                        Message.direction == 'out',
                        Message.read_by_recipient.is_(False)
                    ).all()
                    for row in outgoing:
                        try:
                            if int(row.telegram_message_id) <= watermark:
                                row.read_by_recipient = True
                                changed = True
                        except (TypeError, ValueError):
                            continue
                if changed:
                    db.commit()
    return result

async def sync_dialog_messages(account_id: int, client: TelegramClient, dialog_rows=None):
    """Import Telegram history without holding a DB connection during network I/O."""
    synced = 0
    media_recovered = 0
    media_failed = 0
    errors = []

    if dialog_rows is None:
        dialogs = await collect_dialogs(client)
        dialog_rows = []
        with SessionLocal() as db:
            for dialog in dialogs:
                entity = dialog.entity
                if getattr(entity, 'bot', False) or not getattr(entity, 'id', None):
                    continue
                customer = db.query(Customer).filter_by(
                    account_id=account_id, telegram_peer_id=str(dialog.id)
                ).first()
                if customer:
                    dialog_rows.append((entity, customer.id))

    for entity, customer_id in dialog_rows:
        customer_synced = 0
        with SessionLocal() as state_db:
            state_customer = state_db.get(Customer, customer_id)
            if state_customer and state_customer.history_sync_state == 'completed':
                continue
        try:
            # Telethon iteration and media downloads occur without an open SQL session.
            async for msg in client.iter_messages(entity, limit=None, reverse=True):
                if not msg or not msg.id:
                    continue
                message_id = str(msg.id)
                with SessionLocal() as db:
                    existing = db.query(Message).filter_by(
                        customer_id=customer_id, telegram_message_id=message_id
                    ).first()
                    existing_id = existing.id if existing else None
                    existing_path = existing.media_path if existing else ''

                existing_file = os.path.join(upload_root(), existing_path) if existing_path else ''
                needs_media = bool(getattr(msg, 'media', None) and (
                    not existing_id or not existing_file or not os.path.isfile(existing_file)
                ))
                media_path = await save_message_media(account_id, msg, customer_id) if needs_media else ''

                with SessionLocal() as db:
                    existing = db.query(Message).filter_by(
                        customer_id=customer_id, telegram_message_id=message_id
                    ).first()
                    if existing:
                        if needs_media:
                            existing.media_type = message_media_kind(msg)
                            existing.media_pending = not bool(media_path)
                            if media_path:
                                existing.media_path = os.path.relpath(media_path, upload_root())
                                media_recovered += 1
                            else:
                                media_failed += 1
                            db.commit()
                        continue

                    db.add(Message(
                        customer_id=customer_id,
                        telegram_message_id=message_id,
                        direction='out' if msg.out else 'in',
                        body=msg.message or '',
                        media_path=os.path.relpath(media_path, upload_root()) if media_path else '',
                        media_type=message_media_kind(msg),
                        media_pending=bool(getattr(msg, 'media', None) and not media_path),
                        sent_at=msg.date or datetime.now(timezone.utc),
                        sender_label='Agent' if msg.out else 'Customer'
                    ))
                    try:
                        db.commit()
                        synced += 1
                        customer_synced += 1
                        if media_path:
                            media_recovered += 1
                        elif getattr(msg, 'media', None):
                            media_failed += 1
                    except IntegrityError:
                        db.rollback()
            with SessionLocal() as state_db:
                state_customer = state_db.get(Customer, customer_id)
                if state_customer:
                    state_customer.history_sync_state = 'completed'
                    state_customer.history_sync_completed_at = datetime.now(timezone.utc)
                    state_customer.history_sync_error = ''
                    state_customer.history_sync_message_count = (state_customer.history_sync_message_count or 0) + customer_synced
                    state_db.commit()
        except Exception as exc:
            errors.append(f'{getattr(entity, "id", "unknown")}: {exc}')
            with SessionLocal() as state_db:
                state_customer = state_db.get(Customer, customer_id)
                if state_customer:
                    state_customer.history_sync_state = 'error'
                    state_customer.history_sync_error = f'{type(exc).__name__}: {str(exc)[:240]}'
                    state_customer.history_sync_completed_at = datetime.now(timezone.utc)
                    state_db.commit()
            print('telegram history sync:', repr(exc))

    return {'messages_synced': synced, 'media_recovered': media_recovered,
            'media_failed': media_failed, 'history_errors': errors}

def _customer_history_state(customer_id: int) -> dict:
    with SessionLocal() as db:
        customer = db.get(Customer, customer_id)
        if not customer:
            return {'status': 'missing', 'error': 'Customer not found'}
        return {
            'status': customer.history_sync_state or 'pending',
            'started_at': customer.history_sync_started_at.isoformat() if customer.history_sync_started_at else None,
            'finished_at': customer.history_sync_completed_at.isoformat() if customer.history_sync_completed_at else None,
            'error': customer.history_sync_error or None,
            'messages_synced': int(customer.history_sync_message_count or 0),
            'attempts': int(customer.history_sync_attempts or 0),
        }


async def _run_customer_history_sync(account_id: int, customer_id: int):
    started = datetime.now(timezone.utc)
    with SessionLocal() as db:
        customer = db.get(Customer, customer_id)
        if not customer or customer.account_id != account_id:
            return
        customer.history_sync_state = 'running'
        customer.history_sync_started_at = started
        customer.history_sync_error = ''
        db.commit()
        peer_id = customer.telegram_peer_id

    client = _clients.get(account_id)
    if not client or not client.is_connected():
        with SessionLocal() as db:
            customer = db.get(Customer, customer_id)
            if customer:
                customer.history_sync_state = 'offline'
                customer.history_sync_error = 'Telegram account is not connected; reconnect it before retrying the first import.'
                db.commit()
        return

    synced = 0
    try:
        peer = await client.get_input_entity(int(peer_id))
        async for msg in client.iter_messages(peer, limit=None, reverse=True):
            if not msg or not msg.id:
                continue
            # Import text and message metadata without waiting for GetFileRequest.
            # Telegram media is fetched lazily only when a user opens that attachment.
            has_media = bool(getattr(msg, 'media', None))
            with SessionLocal() as db:
                existing = db.query(Message).filter_by(customer_id=customer_id, telegram_message_id=str(msg.id)).first()
                if existing:
                    if has_media and not existing.media_path and not existing.media_pending:
                        existing.media_pending = True
                        existing.media_type = message_media_kind(msg)
                        db.commit()
                    continue
                db.add(Message(
                    customer_id=customer_id, telegram_message_id=str(msg.id),
                    direction='out' if msg.out else 'in', body=msg.message or '',
                    media_path='',
                    media_type=message_media_kind(msg),
                    media_pending=has_media,
                    sent_at=msg.date or datetime.now(timezone.utc),
                    sender_label='Agent' if msg.out else 'Customer'
                ))
                try:
                    db.commit(); synced += 1
                except IntegrityError:
                    db.rollback()
        with SessionLocal() as db:
            customer = db.get(Customer, customer_id)
            if customer:
                customer.history_sync_state = 'completed'
                customer.history_sync_completed_at = datetime.now(timezone.utc)
                customer.history_sync_error = ''
                customer.history_sync_message_count = (customer.history_sync_message_count or 0) + synced
                db.commit()
        print(f'telegram customer history sync completed: account={account_id} customer={customer_id} new_messages={synced}')
    except Exception as exc:
        with SessionLocal() as db:
            customer = db.get(Customer, customer_id)
            if customer:
                customer.history_sync_state = 'error'
                customer.history_sync_error = f'{type(exc).__name__}: {str(exc)[:240]}'
                customer.history_sync_completed_at = datetime.now(timezone.utc)
                db.commit()
        print('telegram customer history sync failed:', account_id, customer_id, repr(exc))


def queue_customer_history_sync(account_id: int, customer_id: int) -> dict:
    current = _CUSTOMER_HISTORY_TASKS.get(customer_id)
    if current and not current.done():
        return _customer_history_state(customer_id)
    client = _clients.get(account_id)
    with SessionLocal() as db:
        customer = db.get(Customer, customer_id)
        if not customer or customer.account_id != account_id:
            return {'status': 'missing', 'error': 'Customer/account mapping not found'}
        state = customer.history_sync_state or 'pending'
        if state in ('completed', 'error', 'queued', 'running'):
            # queued/running may belong to another worker. Do not start a second
            # importer; startup recovery resets abandoned jobs after a safe timeout.
            return _customer_history_state(customer_id)
        if not client or not client.is_connected():
            customer.history_sync_state = 'offline'
            customer.history_sync_error = 'Telegram account is not connected. Reconnect the account before the first history import.'
            db.commit()
            return _customer_history_state(customer_id)
        # Offline/queued/running state can be resumed only when no task exists
        # and the account is now connected. Completed is always immutable.
        customer.history_sync_state = 'queued'
        customer.history_sync_attempts = (customer.history_sync_attempts or 0) + 1
        customer.history_sync_error = ''
        db.commit()
    task = _track_task(asyncio.create_task(_run_customer_history_sync(account_id, customer_id)))
    _CUSTOMER_HISTORY_TASKS[customer_id] = task
    return _customer_history_state(customer_id)


def customer_history_status(customer_id: int) -> dict:
    return _customer_history_state(customer_id)


def recover_interrupted_customer_history_syncs():
    """Allow only interrupted first-time imports to resume after a process restart."""
    # Railway runs one Uvicorn worker in this deployment. Any queued/running
    # state seen during process startup belongs to a process that has exited.
    with SessionLocal() as db:
        rows = db.query(Customer).filter(Customer.history_sync_state.in_(('queued', 'running'))).all()
        for customer in rows:
            customer.history_sync_state = 'pending'
            customer.history_sync_error = 'Previous import was interrupted by a server restart; waiting for first customer open.'
        db.commit()


async def restore_clients():
    """Restore saved Telegram sessions with bounded concurrency, not serial startup blocking."""
    with SessionLocal() as db:
        rows = [(row.id, row.session_ciphertext) for row in
                db.query(TgAccount).filter(TgAccount.status.in_(('connected', 'error'))).all()]

    async def restore_one(account_id: int, ciphertext: str):
        async with _ACCOUNT_RESTORE_SEMAPHORE:
            for attempt in range(3):
                client = None
                try:
                    client = TelegramClient(
                        StringSession(decrypt_session(ciphertext)),
                        int(settings.telegram_api_id), settings.telegram_api_hash
                    )
                    await asyncio.wait_for(client.connect(), timeout=25)
                    authorized = await asyncio.wait_for(client.is_user_authorized(), timeout=15)
                    if not authorized:
                        await client.disconnect()
                        with SessionLocal() as db:
                            row = db.get(TgAccount, account_id)
                            if row:
                                row.status = 'reauthorization_required'
                                db.commit()
                        return
                    _clients[account_id] = client
                    with SessionLocal() as db:
                        row = db.get(TgAccount, account_id)
                        if row and row.status != 'deleted':
                            row.status = 'connected'
                            db.commit()
                    attach_handlers(account_id, client)
                    return
                except Exception as exc:
                    if client:
                        try:
                            await client.disconnect()
                        except Exception:
                            pass
                    if attempt < 2:
                        await asyncio.sleep(1.5 * (attempt + 1))
                        continue
                    with SessionLocal() as db:
                        row = db.get(TgAccount, account_id)
                        if row:
                            # Keep the saved credential record; surface a recoverable
                            # connection state instead of deleting or overwriting it.
                            row.status = 'error'
                            db.commit()
                    print('restore account:', account_id, repr(exc))

    await asyncio.gather(*(restore_one(account_id, ciphertext) for account_id, ciphertext in rows))
    print(f'telegram restore complete: {len(_clients)}/{len(rows)} connected')


def _account_send_semaphore(account_id: int):
    return _ACCOUNT_SEND_SEMAPHORES.setdefault(account_id, asyncio.Semaphore(3))



async def refresh_customer_read_receipts(account_id: int, peer_id: str) -> int:
    """Refresh Telegram's authoritative inbox/outbox read watermarks into CRM state."""
    client=_clients.get(int(account_id))
    if not client or not client.is_connected():
        return 0
    try:
        dialogs=await client.get_dialogs(limit=1000)
        target_peer=str(peer_id)
        inbox_watermark=0
        outbox_watermark=0
        for dialog in dialogs:
            try:
                if str(utils.get_peer_id(dialog.entity))==target_peer:
                    inbox_watermark=int(getattr(dialog,'read_inbox_max_id',0) or 0)
                    outbox_watermark=int(getattr(dialog,'read_outbox_max_id',0) or 0)
                    break
            except Exception:
                continue
        changed=0
        with SessionLocal() as db:
            customer=db.query(Customer).filter_by(
                account_id=int(account_id),telegram_peer_id=target_peer
            ).first()
            if not customer:
                return 0

            # Telegram read_inbox_max_id means the linked account has already
            # viewed incoming messages. Translate Telegram message IDs to our
            # local Message IDs and advance each actively assigned employee's
            # durable ReadState so the CRM unread badge matches Telegram.
            if inbox_watermark>0:
                # Filter by Telegram's watermark without assuming local and
                # Telegram message IDs are numerically identical.
                candidates=db.query(Message.id,Message.telegram_message_id).filter(
                    Message.customer_id==customer.id,
                    Message.direction=='in'
                ).all()
                local_read_cursor=0
                for local_id,telegram_id in candidates:
                    try:
                        if int(telegram_id)<=inbox_watermark:
                            local_read_cursor=max(local_read_cursor,int(local_id))
                    except (TypeError,ValueError):
                        continue
                if local_read_cursor>0:
                    employee_ids={row[0] for row in db.query(Assignment.user_id).filter_by(
                        customer_id=customer.id,active=True
                    ).all()}
                    account_owner=db.query(TgAccount.assigned_user_id).filter(
                        TgAccount.id==customer.account_id
                    ).scalar()
                    if account_owner:
                        employee_ids.add(int(account_owner))
                    for employee_id in employee_ids:
                        state=db.query(ReadState).filter_by(
                            customer_id=customer.id,user_id=employee_id
                        ).first()
                        if state is None:
                            db.add(ReadState(customer_id=customer.id,user_id=employee_id,
                                             last_read_message_id=local_read_cursor))
                            changed+=1
                        elif int(state.last_read_message_id or 0)<local_read_cursor:
                            state.last_read_message_id=local_read_cursor
                            changed+=1

            # Telegram read_outbox_max_id means the recipient has read messages
            # sent by this linked account; preserve the existing double-check sync.
            if outbox_watermark>0:
                rows=db.query(Message).filter(
                    Message.customer_id==customer.id,
                    Message.direction=='out',
                    Message.read_by_recipient.is_(False)
                ).all()
                for row in rows:
                    try:
                        if int(row.telegram_message_id)<=outbox_watermark:
                            row.read_by_recipient=True
                            changed+=1
                    except (TypeError,ValueError):
                        continue
            if changed:
                db.commit()
        return changed
    except Exception as exc:
        _log_throttled(f'read-receipt-refresh-{account_id}', 'telegram read receipt refresh failed:', int(account_id), type(exc).__name__, str(exc)[:160])
        return 0


async def acknowledge_customer_read(account_id: int, peer_id: str, max_message_id: int) -> bool:
    """Acknowledge incoming messages as read on the linked personal Telegram account."""
    client = _clients.get(int(account_id))
    if not client or not client.is_connected():
        return False
    try:
        peer = await client.get_input_entity(int(peer_id))
        # Include the current Telegram dialog tail, not only messages already
        # imported into PostgreSQL, so an unread item arriving just before the
        # employee opens the CRM conversation is cleared as well.
        latest = await client.get_messages(peer, limit=1)
        latest_message = latest[0] if latest else None
        ack_max_id = max(int(max_message_id or 0), int(getattr(latest_message, 'id', 0) or 0))
        if ack_max_id <= 0:
            return True
        async with _account_send_semaphore(int(account_id)):
            await client.send_read_acknowledge(peer, max_id=ack_max_id)
        return True
    except Exception as exc:
        print('Telegram read acknowledgement:', int(account_id), repr(exc))
        return False


async def _ensure_saved_messages_client(account_id: int):
    """Reconnect the assigned Telegram session on demand for employee Saved Messages.

    A Saved Messages shortcut can remain visible while the process-local Telethon
    client is still restoring (or was dropped after a transient disconnect).
    Reuse the encrypted session from PostgreSQL; never request a new login/code.
    """
    lock = _ACCOUNT_CLIENT_LOCKS.setdefault(account_id, asyncio.Lock())
    async with lock:
        client = _clients.get(account_id)
        if client and client.is_connected():
            try:
                if await asyncio.wait_for(client.is_user_authorized(), timeout=10):
                    return client
            except Exception:
                pass
        if client:
            _clients.pop(account_id, None)
            try:
                await client.disconnect()
            except Exception:
                pass

        with SessionLocal() as db:
            row = db.get(TgAccount, account_id)
            ciphertext = row.session_ciphertext if row and row.status != 'deleted' else ''
        if not ciphertext:
            raise RuntimeError('Assigned Telegram account has no saved session. Ask an administrator to reconnect it.')

        restored = None
        try:
            restored = TelegramClient(
                StringSession(decrypt_session(ciphertext)),
                int(settings.telegram_api_id), settings.telegram_api_hash
            )
            await asyncio.wait_for(restored.connect(), timeout=25)
            authorized = await asyncio.wait_for(restored.is_user_authorized(), timeout=15)
            if not authorized:
                await restored.disconnect()
                with SessionLocal() as db:
                    row = db.get(TgAccount, account_id)
                    if row and row.status != 'deleted':
                        row.status = 'reauthorization_required'
                        db.commit()
                raise RuntimeError('Assigned Telegram session requires reauthorization. Ask an administrator to reconnect it.')
            _clients[account_id] = restored
            with SessionLocal() as db:
                row = db.get(TgAccount, account_id)
                if row and row.status != 'deleted':
                    row.status = 'connected'
                    db.commit()
            attach_handlers(account_id, restored)
            return restored
        except Exception:
            if restored:
                try:
                    await restored.disconnect()
                except Exception:
                    pass
            raise


async def send_message(account_id: int, customer: Customer, text: str):
    is_saved_messages = bool(getattr(customer, 'is_saved_messages', False))
    client = _clients.get(account_id)
    if is_saved_messages and (not client or not client.is_connected()):
        client = await _ensure_saved_messages_client(account_id)
    if not client or not client.is_connected():
        raise RuntimeError('Telegram account is offline; reconnect from admin panel')
    async with _account_send_semaphore(account_id):
        # Telegram Saved Messages is the account's self-chat, not a normal peer
        # lookup. Use the authenticated account's own InputPeerUser directly.
        if is_saved_messages:
            peer = await client.get_me(input_peer=True)
        else:
            peer = await client.get_input_entity(int(customer.telegram_peer_id))
        sent = await client.send_message(peer, text)
        return sent


async def send_media(account_id: int, customer: Customer, file_path: str, caption: str = ''):
    is_saved_messages = bool(getattr(customer, 'is_saved_messages', False))
    client = _clients.get(account_id)
    if is_saved_messages and (not client or not client.is_connected()):
        client = await _ensure_saved_messages_client(account_id)
    if not client or not client.is_connected():
        raise RuntimeError('Telegram account is offline; reconnect from admin panel')
    async with _account_send_semaphore(account_id):
        # Saved Messages is the authenticated Telegram account's self-chat.
        peer = await client.get_me(input_peer=True) if is_saved_messages else await client.get_input_entity(int(customer.telegram_peer_id))
        ext = os.path.splitext(file_path)[1].lower()
        is_voice = ext in ('.ogg', '.opus')
        sent = await client.send_file(peer, file_path, caption=caption or None, voice_note=is_voice)
        return sent


async def delete_message(account_id: int, peer_id: str, telegram_message_id: int, revoke: bool = True):
    """Delete one message through the connected Telegram user account."""
    client = _clients.get(account_id)
    if not client or not client.is_connected():
        raise RuntimeError('Telegram account is offline; reconnect from admin panel')
    async with _account_send_semaphore(account_id):
        peer = await client.get_input_entity(int(peer_id))
        return await client.delete_messages(peer, [int(telegram_message_id)], revoke=bool(revoke))


async def forward_message(account_id: int, source_customer: Customer, target_customer: Customer, telegram_message_id: str):
    client = _clients.get(account_id)
    if not client or not client.is_connected():
        raise RuntimeError('Telegram account is offline; reconnect from admin panel')
    async with _account_send_semaphore(account_id):
        source_peer = await client.get_input_entity(int(source_customer.telegram_peer_id))
        target_peer = await client.get_input_entity(int(target_customer.telegram_peer_id))
        forwarded = await client.forward_messages(target_peer, int(telegram_message_id), from_peer=source_peer)
        if isinstance(forwarded, list):
            if not forwarded:
                raise RuntimeError('Telegram did not return a forwarded message.')
            return forwarded[0]
        return forwarded


async def close_clients():
    """Gracefully stop sync/photo tasks and disconnect Telegram clients on shutdown."""
    tasks = [task for task in list(_BACKGROUND_TASKS) if not task.done()]
    for task in tasks:
        task.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
    _BACKGROUND_TASKS.clear()
    clients = list(_clients.values())
    _clients.clear()
    for client in clients:
        try:
            if client.is_connected():
                await client.disconnect()
        except Exception as exc:
            print('telegram client shutdown:', repr(exc))
    # Login challenges are encrypted in PostgreSQL and survive process restarts.
    _pending.clear()


