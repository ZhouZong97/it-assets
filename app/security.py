import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, Request

from .db import connection


COOKIE_NAME = "asset_session"
SESSION_DAYS = 7


def validate_password(password):
    if len(password) < 12 or len(password.encode("utf-8")) > 1024:
        raise ValueError("密码长度须至少 12 个字符，且不超过 1024 字节")


def password_hash(password):
    validate_password(password)
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt$16384$8$1${salt.hex()}${digest.hex()}"


def verify_password(password, stored):
    try:
        kind, n, r, p, salt, digest = stored.split("$")
        if kind != "scrypt" or len(password.encode()) > 1024:
            return False
        actual = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(actual, bytes.fromhex(digest))
    except (ValueError, TypeError):
        return False


def new_session(con, admin_id):
    token = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    expires = (now + timedelta(days=SESSION_DAYS)).isoformat()
    con.execute("DELETE FROM sessions WHERE expires_at <= ?", (now.isoformat(),))
    con.execute("INSERT INTO sessions(token_hash, admin_id, csrf_token, expires_at) VALUES(?,?,?,?)", (hashlib.sha256(token.encode()).hexdigest(), admin_id, csrf, expires))
    return token


def current_admin(request: Request):
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None
    with connection() as con:
        row = con.execute("""SELECT a.id, a.username, a.is_superadmin, s.csrf_token, s.token_hash FROM sessions s
            JOIN admins a ON a.id=s.admin_id WHERE s.token_hash=? AND s.expires_at>? AND a.is_active=1""",
            (hashlib.sha256(token.encode()).hexdigest(), datetime.now(timezone.utc).isoformat())).fetchone()
    return dict(row) if row else None


def require_csrf(form, admin):
    if not hmac.compare_digest(str(form.get("csrf_token", "")), admin["csrf_token"]):
        raise HTTPException(status_code=403, detail="表单已失效，请刷新后重试")
