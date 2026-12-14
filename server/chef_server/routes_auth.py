"""Регистрация, сессии и личный профиль (SC-01, SC-14)."""
from __future__ import annotations

from psycopg import Connection
from psycopg.errors import UniqueViolation

from fastapi import APIRouter, Body, Depends, Request, Response
from fastapi.responses import JSONResponse

from .activity import Trace
from .db import new_id, now
from .deps import as_object, get_conn, ok, require_user, rid
from .errors import ApiError, validation
from .profile import validate_profile
from .security import (PASSWORD_MAX, check_password_policy, hash_password, needs_rehash, new_session_token,
                       normalize_email, session_expiry, token_hash, verify_password)

router = APIRouter()


def create_account(conn: Connection, email: str, password: str, role: str) -> dict:
    """Создание аккаунта; повторный email (без учёта регистра) — 409 EMAIL_EXISTS."""
    user = {"user_id": new_id(), "email": email, "role": role, "created_at": now()}
    pw_hash = hash_password(password)  # медленный хеш — вне транзакции записи
    result = conn.execute("INSERT INTO users(user_id, email, role, password_hash, created_at) "
                          "VALUES (%s,%s,%s,%s,%s) ON CONFLICT(email) DO NOTHING",
                          (user["user_id"], email, role, pw_hash, user["created_at"]))
    if not result.rowcount:
        raise ApiError(409, "EMAIL_EXISTS", "Этот email уже зарегистрирован.")
    return user


@router.post("/auth/register", status_code=201)
def register(request: Request, payload=Body(None), conn: Connection = Depends(get_conn)):
    body = as_object(payload)
    if "role" in body:  # публичная регистрация не назначает роль
        raise validation("Самостоятельная регистрация создаёт только пользователя.")
    email = normalize_email(body.get("email"))
    password = check_password_policy(body.get("password"))
    trace = Trace(rid(request))
    user = create_account(conn, email, password, "user")
    trace.skip("LLM")
    request.app.state.activity.record(conn, trace, "register", user["user_id"])
    return ok(request, user)


@router.post("/auth/login")
def login(request: Request, payload=Body(None), conn: Connection = Depends(get_conn)):
    body = as_object(payload)
    email = normalize_email(body.get("email"))
    password = body.get("password")
    if not isinstance(password, str) or not password:
        raise validation("Введите пароль")
    st = request.app.state
    ip = request.client.host if request.client else "?"
    st.limiter.check(email, ip)
    trace = Trace(rid(request))
    row = conn.execute("SELECT user_id, password_hash FROM users WHERE email = %s", (email,)).fetchone()
    if not verify_password(row["password_hash"] if row else None, password):
        st.limiter.fail(email, ip)
        trace.skip("LLM")
        st.activity.record(conn, trace, "login", None, status="error")
        raise ApiError(401, "INVALID_CREDENTIALS", "Неверный email или пароль.")
    refreshed = hash_password(password) if needs_rehash(row["password_hash"]) else None
    token = new_session_token()
    t = now()
    s = st.settings
    with conn.transaction():
        # Не выдаём новую сессию по данным, изменённым во время проверки Argon2.
        if not conn.execute("SELECT 1 FROM users WHERE user_id = %s AND email = %s AND password_hash = %s FOR UPDATE",
                            (row["user_id"], email, row["password_hash"])).fetchone():
            raise ApiError(401, "INVALID_CREDENTIALS", "Неверный email или пароль.")
        if refreshed:
            conn.execute("UPDATE users SET password_hash = %s WHERE user_id = %s", (refreshed, row["user_id"]))
        conn.execute("DELETE FROM sessions WHERE user_id = %s AND expires_at <= %s", (row["user_id"], t))
        conn.execute("INSERT INTO sessions(token_hash, user_id, created_at, last_seen_at, expires_at) VALUES (%s,%s,%s,%s,%s)",
                     (token_hash(token), row["user_id"], t, t, session_expiry(s.session_ttl_hours)))
        profile = account_profile(conn, row["user_id"])
    st.limiter.success(email, ip)
    trace.skip("LLM")
    st.activity.record(conn, trace, "login", row["user_id"])
    response = JSONResponse(ok(request, profile))
    response.set_cookie(s.session_cookie, token, max_age=s.session_ttl_hours * 3600, path="/",
                        httponly=True, samesite="lax", secure=s.cookie_secure)
    return response


@router.get("/auth/me")
def me(request: Request, conn: Connection = Depends(get_conn)):
    user = require_user(request, conn)
    return ok(request, account_profile(conn, user.user_id))


@router.post("/auth/logout", status_code=204)
def logout(request: Request, conn: Connection = Depends(get_conn)):
    user = require_user(request, conn)
    conn.execute("DELETE FROM sessions WHERE token_hash = %s", (user.session_hash,))
    trace = Trace(rid(request))
    trace.skip("LLM")
    request.app.state.activity.record(conn, trace, "logout", user.user_id)
    return clear_session_cookie(request)


def clear_session_cookie(request: Request) -> Response:
    s = request.app.state.settings
    response = Response(status_code=204)
    response.delete_cookie(s.session_cookie, path="/", httponly=True, samesite="lax", secure=s.cookie_secure)
    return response


def account_profile(conn: Connection, user_id: str) -> dict:
    row = conn.execute(
        "SELECT user_id, email, role, created_at, display_name, avatar_jpeg_base64 FROM users WHERE user_id = %s",
        (user_id,),
    ).fetchone()
    return dict(row)


@router.patch("/auth/me")
def update_profile(request: Request, payload=Body(None), conn: Connection = Depends(get_conn)):
    user = require_user(request, conn)
    changes = validate_profile(as_object(payload))
    with conn.transaction():
        conn.execute("SELECT 1 FROM users WHERE user_id = %s FOR UPDATE", (user.user_id,))
        require_user(request, conn)
        for field, value in changes.items():
            # validate_profile допускает только два известных имени полей.
            conn.execute(f"UPDATE users SET {field} = %s WHERE user_id = %s", (value, user.user_id))
        profile = account_profile(conn, user.user_id)
    return ok(request, profile)


@router.patch("/auth/me/credentials", status_code=204)
def update_credentials(request: Request, payload=Body(None), conn: Connection = Depends(get_conn)):
    user = require_user(request, conn)
    body = as_object(payload)
    if body.keys() - {"current_password", "email", "new_password"} or not {"email", "new_password"} & body.keys():
        raise validation("Укажите новый email или пароль.")
    current = body.get("current_password")
    if not isinstance(current, str) or not 1 <= len(current) <= PASSWORD_MAX:
        raise validation("Укажите текущий пароль.")
    email = normalize_email(body["email"]) if "email" in body else user.email
    password = check_password_policy(body["new_password"]) if "new_password" in body else None
    limiter = request.app.state.credentials_limiter
    ip = request.client.host if request.client else "?"
    limiter.check(user.user_id, ip)
    stored = conn.execute("SELECT password_hash FROM users WHERE user_id = %s", (user.user_id,)).fetchone()["password_hash"]
    if not verify_password(stored, current):
        limiter.fail(user.user_id, ip)
        raise ApiError(403, "INVALID_CURRENT_PASSWORD", "Неверный текущий пароль.")
    new_hash = hash_password(password) if password is not None else None
    try:
        with conn.transaction():
            # Вход и смена пароля сериализуются на строке одного пользователя.
            conn.execute("SELECT 1 FROM users WHERE user_id = %s FOR UPDATE", (user.user_id,))
            require_user(request, conn)
            conn.execute("UPDATE users SET email = %s, password_hash = COALESCE(%s, password_hash) WHERE user_id = %s",
                         (email, new_hash, user.user_id))
            conn.execute("DELETE FROM sessions WHERE user_id = %s", (user.user_id,))
    except UniqueViolation:
        raise ApiError(409, "EMAIL_EXISTS", "Этот email уже зарегистрирован.") from None
    limiter.success(user.user_id, ip)
    return clear_session_cookie(request)
