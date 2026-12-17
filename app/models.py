from datetime import datetime, timezone
from sqlalchemy import String, Integer, Boolean, DateTime, Text, ForeignKey, UniqueConstraint, Index
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .db import Base

def now(): return datetime.now(timezone.utc)

class User(Base):
    __tablename__ = 'users'
    id: Mapped[int] = mapped_column(primary_key=True)
    public_id: Mapped[str | None] = mapped_column(String(6), unique=True, nullable=True, index=True)
    totp_secret: Mapped[str | None] = mapped_column(String(255), nullable=True)
    totp_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    username: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), default='employee')
    team_id: Mapped[int | None] = mapped_column(ForeignKey('teams.id'), nullable=True)
    created_by_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    permissions: Mapped[str] = mapped_column(Text, default='[]')
    telegram_account_limit: Mapped[int] = mapped_column(Integer, default=0)
    employee_account_limit: Mapped[int] = mapped_column(Integer, default=0)
    admin_account_limit: Mapped[int] = mapped_column(Integer, default=0)
    plan_tier: Mapped[str] = mapped_column(String(20), default='PROFESSIONAL')
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    expired_locked: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_seen: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

class Team(Base):
    __tablename__ = 'teams'
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class TgAccount(Base):
    __tablename__ = 'telegram_accounts'
    id: Mapped[int] = mapped_column(primary_key=True)
    label: Mapped[str] = mapped_column(String(120))
    phone_masked: Mapped[str] = mapped_column(String(40), default='')
    session_ciphertext: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(30), default='connected')
    assigned_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    created_by_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class TelegramLoginChallenge(Base):
    __tablename__ = 'telegram_login_challenges'
    id: Mapped[int] = mapped_column(primary_key=True)
    phone_code_hash: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    phone_ciphertext: Mapped[str] = mapped_column(Text)
    session_ciphertext: Mapped[str] = mapped_column(Text)
    stage: Mapped[str] = mapped_column(String(20), default='code')
    request_id: Mapped[str] = mapped_column(String(32), default='')
    delivery_type: Mapped[str] = mapped_column(String(40), default='unknown')
    delivery_label: Mapped[str] = mapped_column(String(200), default='')
    next_delivery_type: Mapped[str] = mapped_column(String(40), default='')
    next_delivery_timeout: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_by_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class Customer(Base):
    __tablename__ = 'customers'
    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey('telegram_accounts.id'), index=True)
    telegram_peer_id: Mapped[str] = mapped_column(String(100), index=True)
    telegram_access_hash: Mapped[str] = mapped_column(String(100), default='')
    real_username: Mapped[str] = mapped_column(String(255), default='')
    real_name: Mapped[str] = mapped_column(String(255), default='')
    phone: Mapped[str] = mapped_column(String(80), default='')
    alias: Mapped[str] = mapped_column(String(120), default='')
    avatar_path: Mapped[str] = mapped_column(String(500), default='')
    # Telegram dialog metadata is admin-visible; Saved Messages is private to admins.
    dialog_folder: Mapped[int] = mapped_column(Integer, default=0)
    is_saved_messages: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    history_sync_state: Mapped[str] = mapped_column(String(20), default='pending', index=True)
    history_sync_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    history_sync_completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    history_sync_error: Mapped[str] = mapped_column(Text, default='')
    history_sync_message_count: Mapped[int] = mapped_column(Integer, default=0)
    history_sync_attempts: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint('account_id','telegram_peer_id', name='uq_customer_peer'),)

class Assignment(Base):
    __tablename__ = 'assignments'
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey('customers.id'), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    assigned_by: Mapped[int] = mapped_column(ForeignKey('users.id'))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

class Message(Base):
    __tablename__ = 'messages'
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey('customers.id'), index=True)
    telegram_message_id: Mapped[str] = mapped_column(String(100))
    direction: Mapped[str] = mapped_column(String(10))
    body: Mapped[str] = mapped_column(Text, default='')
    media_path: Mapped[str] = mapped_column(Text, default='')
    media_type: Mapped[str] = mapped_column(String(20), default='')
    media_pending: Mapped[bool] = mapped_column(Boolean, default=False)
    transcript: Mapped[str] = mapped_column(Text, default='')
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    sender_label: Mapped[str] = mapped_column(String(120), default='Customer')
    read_by_recipient: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_pinned: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    pin_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    __table_args__ = (UniqueConstraint('customer_id','telegram_message_id', name='uq_message_tg'),)

class MessageUserHide(Base):
    __tablename__ = 'message_user_hides'
    id: Mapped[int] = mapped_column(primary_key=True)
    message_id: Mapped[int] = mapped_column(ForeignKey('messages.id'), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    hidden_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint('message_id', 'user_id', name='uq_message_hidden_user'),)

class ReadState(Base):
    __tablename__ = 'read_states'
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey('customers.id'), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    last_read_message_id: Mapped[int] = mapped_column(Integer, default=0)
    __table_args__ = (UniqueConstraint('customer_id','user_id', name='uq_read_state'),)


class CustomerUserState(Base):
    __tablename__ = 'customer_user_states'
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey('customers.id'), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_pinned: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    manual_unread: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    __table_args__ = (UniqueConstraint('customer_id', 'user_id', name='uq_customer_user_state'),)


class Tag(Base):
    __tablename__ = 'tags'
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey('customers.id'), index=True)
    owner_user_id: Mapped[int | None] = mapped_column(ForeignKey('users.id'), nullable=True)
    team_id: Mapped[int | None] = mapped_column(ForeignKey('teams.id'), nullable=True)
    scope: Mapped[str] = mapped_column(String(20)) # private or team
    key: Mapped[str] = mapped_column(String(80))
    value: Mapped[str] = mapped_column(String(500))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

class AuditLog(Base):
    __tablename__ = 'audit_logs'
    id: Mapped[int] = mapped_column(primary_key=True)
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey('users.id'), nullable=True)
    action: Mapped[str] = mapped_column(String(100))
    target_type: Mapped[str] = mapped_column(String(50), default='')
    target_id: Mapped[str] = mapped_column(String(100), default='')
    detail: Mapped[str] = mapped_column(Text, default='')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class PresenceSession(Base):
    __tablename__ = 'presence_sessions'
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    session_key: Mapped[str] = mapped_column(String(120))
    login_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    logout_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    channel: Mapped[str] = mapped_column(String(40), default='Telegram')
    __table_args__ = (UniqueConstraint('user_id', 'session_key', name='uq_presence_user_session'),)


class EmployeeAlertConfig(Base):
    __tablename__ = 'employee_alert_config'
    id: Mapped[int] = mapped_column(primary_key=True)
    bot_token_ciphertext: Mapped[str] = mapped_column(Text, default='')
    chat_ids: Mapped[str] = mapped_column(Text, default='[]')
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

class EmployeeAlertState(Base):
    __tablename__ = 'employee_alert_states'
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), unique=True, index=True)
    offline_key: Mapped[str] = mapped_column(String(80), default='')
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class InboxNotification(Base):
    __tablename__ = 'inbox_notifications'
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    kind: Mapped[str] = mapped_column(String(40), default='customer_assigned')
    title: Mapped[str] = mapped_column(String(180), default='New customer assigned')
    body: Mapped[str] = mapped_column(Text, default='')
    customer_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)

class AttendanceBotConfig(Base):
    __tablename__ = 'attendance_bot_config'
    id: Mapped[int] = mapped_column(primary_key=True)
    bot_token_ciphertext: Mapped[str] = mapped_column(Text, default='')
    bot_id: Mapped[str] = mapped_column(String(40), default='')
    group_chat_id: Mapped[str] = mapped_column(String(40), default='')
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    last_update_id: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

class EmployeeTelegramIdentity(Base):
    __tablename__ = 'employee_telegram_identities'
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), unique=True, index=True)
    telegram_user_id: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

class EmployeeBreakState(Base):
    __tablename__ = 'employee_break_states'
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), primary_key=True)
    break_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_return_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_action: Mapped[str] = mapped_column(String(20), default='')


class EmployeeAttendanceEvent(Base):
    __tablename__ = 'employee_attendance_events'
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    break_type: Mapped[str] = mapped_column(String(20), default='Other')
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    returned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)


class AttendanceIngestReceipt(Base):
    """Deduplicate Bot A retries so one Telegram action creates one attendance event."""
    __tablename__ = 'attendance_ingest_receipts'
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    action: Mapped[str] = mapped_column(String(16))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class EmployeeIPRule(Base):
    __tablename__ = 'employee_ip_rules'
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    ip_address: Mapped[str] = mapped_column(String(64), index=True)
    rule_type: Mapped[str] = mapped_column(String(10), default='allow', index=True)
    note: Mapped[str] = mapped_column(String(255), default='')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint('user_id', 'ip_address', 'rule_type', name='uq_employee_ip_rule'),)


class UpgradeContactConfig(Base):
    __tablename__ = 'upgrade_contact_config'
    id: Mapped[int] = mapped_column(primary_key=True)
    telegram_username: Mapped[str] = mapped_column(String(80), default='')
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
