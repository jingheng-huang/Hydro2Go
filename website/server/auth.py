"""Accounts, passwords, verification codes, sessions and Google sign-in."""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import sqlite3
import sys
from dataclasses import dataclass
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request as UrlRequest
from urllib.request import urlopen
from server import email_service
from server import runtime_config
from server.core import (
    ADMIN_EMAIL,
    AppError,
    CODE_TTL_SECONDS,
    GOOGLE_OAUTH2_CERTS_URL,
    MAX_GOOGLE_CREDENTIAL_BYTES,
    PASSWORD_PBKDF2_ITERATIONS,
    SESSION_TTL_SECONDS,
    VERIFICATION_RESEND_COOLDOWN_SECONDS,
    admin_email_bootstrap_enabled,
    allow_prototype_codes,
    db,
    input_limits,
    maintenance_mode_enabled,
    maintenance_status,
    now_ts,
)


def password_ok(password: str) -> bool:
    return len(password) >= 8 and bool(re.search(r"[A-Za-z]", password)) and bool(re.search(r"\d", password))


def validate_new_password(password: str) -> None:
    if len(password) > 128:
        raise AppError(HTTPStatus.BAD_REQUEST, "Password must not exceed 128 characters.", {"field": "new_password"})
    if not password_ok(password):
        raise AppError(HTTPStatus.BAD_REQUEST,
                       "Password must be at least 8 characters and contain both letters and numbers.",
                       {"field": "new_password"})


def ensure_verification_delivery_allowed() -> None:
    if email_service.email_mode() == "dryrun" and not allow_prototype_codes():
        raise AppError(
            HTTPStatus.SERVICE_UNAVAILABLE,
            "Email delivery is not configured. Ask the administrator to enable email before using this action.",
        )


def auth_role_for_email(email: str) -> str:
    if ADMIN_EMAIL and admin_email_bootstrap_enabled() and email.strip().lower() == ADMIN_EMAIL:
        return "admin"
    return "user"


def hash_password(value: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        value.encode("utf-8"),
        bytes.fromhex(salt),
        max(10_000, PASSWORD_PBKDF2_ITERATIONS),
    ).hex()
    return f"pbkdf2_sha256${max(10_000, PASSWORD_PBKDF2_ITERATIONS)}${salt}${digest}"


def verify_password(password: str, stored_hash: str) -> bool:
    if stored_hash.startswith("pbkdf2_sha256$"):
        try:
            _, iterations_text, salt, digest = stored_hash.split("$", 3)
            iterations = int(iterations_text)
            expected = hashlib.pbkdf2_hmac(
                "sha256",
                password.encode("utf-8"),
                bytes.fromhex(salt),
                iterations,
            ).hex()
        except (TypeError, ValueError):
            return False
        return secrets.compare_digest(expected, digest)
    return False


def verification_code_hash(code: str) -> str:
    return "code$" + hashlib.sha256(code.encode("utf-8")).hexdigest()


def session_token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def google_client_id() -> str:
    return os.environ.get("HYDRO2GO_GOOGLE_CLIENT_ID", "").strip()


@dataclass(frozen=True)
class GoogleAuthHttpResponse:
    status: int
    data: bytes


class GoogleCertificatesRequest:
    """Fetch only Google's OAuth signing certificates for google-auth."""

    def __call__(
        self,
        url: str,
        method: str = "GET",
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
        **_: Any,
    ) -> GoogleAuthHttpResponse:
        try:
            from google.auth import exceptions as google_auth_exceptions
        except ImportError as exc:  # pragma: no cover - checked before use
            raise RuntimeError("google-auth is required for Google sign-in.") from exc

        if url != GOOGLE_OAUTH2_CERTS_URL or method.upper() not in {"GET", "HEAD"} or body:
            raise google_auth_exceptions.TransportError("Unexpected Google certificate request.")

        request_headers = dict(headers or {})
        request_headers.setdefault("User-Agent", "Hydro2Go-Server/1.0 (+https://hydro2go.org)")
        request = UrlRequest(
            GOOGLE_OAUTH2_CERTS_URL,
            headers=request_headers,
            method=method.upper(),
        )
        try:
            with urlopen(request, timeout=timeout or 15) as response:
                return GoogleAuthHttpResponse(int(response.status), response.read())
        except HTTPError as exc:
            return GoogleAuthHttpResponse(int(exc.code), exc.read())
        except OSError as exc:
            raise google_auth_exceptions.TransportError("Google certificate fetch failed.") from exc


def auth_config() -> dict[str, Any]:
    return {
        "google_oauth_enabled": bool(google_client_id()),
        "google_client_id": google_client_id(),
        "email_mode": email_service.email_mode(),
        "contact_email": ADMIN_EMAIL,
        "maintenance": maintenance_status(),
        "limits": input_limits(),
        # Shown as a banner when the site only simulates boundaries/preprocessing/HPC.
        "modes": runtime_config.runtime_modes(),
    }


def verify_google_credential(credential: str) -> dict[str, Any]:
    client_id = google_client_id()
    if not client_id:
        raise AppError(HTTPStatus.BAD_REQUEST, "Google OAuth is not configured.")
    if not credential:
        raise AppError(HTTPStatus.BAD_REQUEST, "Google credential is required.")
    if len(credential.encode("utf-8")) > MAX_GOOGLE_CREDENTIAL_BYTES:
        raise AppError(HTTPStatus.UNAUTHORIZED, "Google credential could not be verified.")
    try:
        from google.auth import exceptions as google_auth_exceptions
        from google.oauth2 import id_token as google_id_token
    except ImportError as exc:
        raise AppError(
            HTTPStatus.SERVICE_UNAVAILABLE,
            "Google sign-in verification is not available.",
        ) from exc
    try:
        claims = google_id_token.verify_oauth2_token(
            credential,
            GoogleCertificatesRequest(),
            client_id,
            clock_skew_in_seconds=30,
        )
    except google_auth_exceptions.TransportError as exc:
        raise AppError(
            HTTPStatus.BAD_GATEWAY,
            "Google verification service is not reachable.",
        ) from exc
    except (ValueError, google_auth_exceptions.GoogleAuthError) as exc:
        raise AppError(
            HTTPStatus.UNAUTHORIZED,
            "Google credential could not be verified.",
        ) from exc
    if claims.get("email_verified") not in {True, "true", "True", "1"}:
        raise AppError(HTTPStatus.UNAUTHORIZED, "Google email is not verified.")
    email = str(claims.get("email", "")).strip().lower()
    sub = str(claims.get("sub", "")).strip()
    if not email or not sub:
        raise AppError(HTTPStatus.UNAUTHORIZED, "Google credential is missing email or subject.")
    return claims


def login_with_google(data: dict[str, Any]) -> dict[str, Any]:
    claims = verify_google_credential(str(data.get("credential", "")).strip())
    email = str(claims["email"]).strip().lower()
    display_name = " ".join(str(claims.get("name") or email.split("@")[0]).split())[:DISPLAY_NAME_MAX_LENGTH]
    google_sub = str(claims["sub"]).strip()
    role = auth_role_for_email(email)
    ts = now_ts()
    with db() as conn:
        user = conn.execute("SELECT * FROM users WHERE google_sub = ? OR email = ?", (google_sub, email)).fetchone()
        if user is None:
            if maintenance_mode_enabled() and role != "admin":
                raise AppError(
                    HTTPStatus.SERVICE_UNAVAILABLE,
                    "Hydro2Go is currently under maintenance. Please try again later.",
                    {"action": "google_auth"},
                )
            conn.execute(
                """
                INSERT INTO users (email, display_name, password_hash, role, email_verified, preferred_language, created_at, google_sub, auth_provider)
                VALUES (?, ?, ?, ?, 1, ?, ?, ?, 'google')
                """,
                (email, display_name, hash_password(secrets.token_urlsafe(24)), role, normalize_language(data.get("preferred_language", "en")), ts, google_sub),
            )
        else:
            conn.execute(
                """
                UPDATE users
                SET display_name = ?, role = ?, email_verified = 1, google_sub = ?, auth_provider = 'google'
                WHERE id = ?
                """,
                (display_name, role if role == "admin" else user["role"], google_sub, user["id"]),
            )
            if not user["email_verified"]:
                # An unverified row may have been pre-registered by someone else with
                # their own password: drop it so only a reset by the owner can set one.
                conn.execute("UPDATE users SET password_hash = ? WHERE id = ?",
                             (hash_password(secrets.token_urlsafe(24)), user["id"]))
                revoke_account_credentials(conn, user["email"])
            # The row was found by google_sub: its e-mail may differ from the
            # Google account's current address, so re-read it by id.
            user = conn.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone()
        if user is None:
            user = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    return create_session(user)


EMAIL_MAX_LENGTH = 254
DISPLAY_NAME_MAX_LENGTH = 100
SUPPORTED_LANGUAGES = ("en", "ru")
# Local part, "@", a domain with at least one dot and no whitespace.
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_email(value: Any) -> str:
    email = str(value or "").strip().lower()
    if not email or len(email) > EMAIL_MAX_LENGTH or not EMAIL_RE.fullmatch(email):
        raise AppError(HTTPStatus.BAD_REQUEST, "A valid email is required.", {"field": "email"})
    return email


def normalize_language(value: Any, default: str = "en") -> str:
    language = str(value or default).strip().lower() or default
    return language if language in SUPPORTED_LANGUAGES else default


def normalize_display_name(value: Any, fallback: str) -> str:
    display_name = " ".join(str(value or "").split()) or fallback
    if len(display_name) > DISPLAY_NAME_MAX_LENGTH:
        raise AppError(HTTPStatus.BAD_REQUEST,
                       f"Display name must not exceed {DISPLAY_NAME_MAX_LENGTH} characters.",
                       {"field": "display_name", "max_length": DISPLAY_NAME_MAX_LENGTH})
    return display_name


def validate_registration(data: dict[str, Any]) -> tuple[str, str, str, str]:
    """Check a registration form; returns (email, display_name, password, language).

    The server calls this before the registration rate limit, so a rejected
    form (HTTP 400) does not use up the hourly registration quota."""
    email = normalize_email(data.get("email", ""))
    display_name = normalize_display_name(data.get("display_name", ""), email.split("@")[0])
    password = str(data.get("password", ""))
    language = normalize_language(data.get("preferred_language", "en"))
    if not password_ok(password):
        raise AppError(
            HTTPStatus.BAD_REQUEST,
            "Password must be at least 8 characters and contain both letters and numbers.",
            {"field": "password"},
        )
    validate_new_password(password)
    return email, display_name, password, language


def register_user(data: dict[str, Any]) -> dict[str, Any]:
    email, display_name, password, language = validate_registration(data)
    ensure_verification_delivery_allowed()
    # Hashed before the lookup, for known and new addresses alike, so the
    # response time does not reveal which e-mails have accounts.
    password_hash = hash_password(password)
    code = f"{secrets.randbelow(1000000):06d}"
    ts = now_ts()
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if existing and existing["email_verified"]:
            # Same answer as for a new address, so the response does not reveal
            # which e-mails have accounts; the owner is told by e-mail instead.
            conn.commit()
            return _notify_existing_registration(email)
        if existing:
            conn.execute(
                """
                UPDATE users
                SET display_name = ?, password_hash = ?, preferred_language = ?
                WHERE email = ?
                """,
                (display_name, password_hash, language, email),
            )
        else:
            conn.execute(
                """
                INSERT INTO users (email, display_name, password_hash, role, email_verified, preferred_language, created_at)
                VALUES (?, ?, ?, ?, 0, ?, ?)
                """,
                (email, display_name, password_hash, auth_role_for_email(email), language, ts),
            )
        conn.execute("UPDATE verification_codes SET used_at = ? WHERE email = ? AND purpose = 'register' AND used_at IS NULL", (ts, email))
        conn.execute(
            "INSERT INTO verification_codes (email, purpose, code_hash, expires_at, created_at) VALUES (?, 'register', ?, ?, ?)",
            (email, verification_code_hash(code), ts + CODE_TTL_SECONDS, ts),
        )
    try:
        delivery = email_service.send_verification_code(email, "register", code, CODE_TTL_SECONDS)
    except email_service.EmailError as exc:
        raise AppError(HTTPStatus.INTERNAL_SERVER_ERROR, f"Email delivery failed: {exc.message}", exc.details) from exc
    response = _registration_response(email, delivery)
    if not delivery.sent and allow_prototype_codes():
        response["prototype_code"] = code
    return response


def _registration_response(email: str, delivery: email_service.EmailDeliveryResult) -> dict[str, Any]:
    return {
        "email": email,
        "verification_expires_in_seconds": CODE_TTL_SECONDS,
        "resend_cooldown_seconds": VERIFICATION_RESEND_COOLDOWN_SECONDS,
        "email_delivery": {"mode": delivery.mode, "sent": delivery.sent},
        "message": "Verification code has been sent." if delivery.sent else "Prototype only: code is returned in the response instead of being sent by email.",
    }


def _notify_existing_registration(email: str) -> dict[str, Any]:
    """Registration with an address that already has a verified account: no code,
    an e-mail to the owner instead, and the normal 'code sent' response."""
    subject, body = existing_account_notice()
    try:
        delivery = email_service.send_email(email, subject, body)
    except email_service.EmailError as exc:
        sys.stderr.write(f"Existing-account notice delivery failed for a registration attempt: {exc.message}\n")
        delivery = email_service.EmailDeliveryResult(mode=email_service.email_mode(), recipient=email,
                                                     subject=subject, sent=False)
    return _registration_response(email, email_service.EmailDeliveryResult(
        mode=delivery.mode, recipient=email, subject=subject, sent=delivery.sent or not allow_prototype_codes()))


def existing_account_notice() -> tuple[str, str]:
    return ("Hydro2Go account already exists",
            "Someone tried to register on Hydro2Go with this e-mail address, but an account already exists.\n\n"
            "If this was you, simply sign in; use \"Forgot password\" to reset a lost password. "
            "Otherwise you can ignore this message.\n\nThis is an automatic message.\n")


def check_and_consume_code(conn: sqlite3.Connection, email: str, purpose: str, code: str) -> AppError | None:
    """Caller holds a write transaction and must commit failed-attempt counts before raising."""
    ts = now_ts()
    row = conn.execute(
        "SELECT * FROM verification_codes WHERE email = ? AND purpose = ? ORDER BY created_at DESC, id DESC LIMIT 1",
        (email, purpose),
    ).fetchone()
    if row is None or row["used_at"] is not None:
        return AppError(HTTPStatus.BAD_REQUEST, "Verification code was not found.")
    if row["expires_at"] <= ts:
        return AppError(HTTPStatus.BAD_REQUEST, "Verification code has expired.")
    if row["attempts"] >= 5:
        return AppError(HTTPStatus.TOO_MANY_REQUESTS, "Too many verification attempts. Request a new code.")
    if not secrets.compare_digest(row["code_hash"], verification_code_hash(code)):
        conn.execute("UPDATE verification_codes SET attempts = attempts + 1 WHERE id = ?", (row["id"],))
        return AppError(HTTPStatus.BAD_REQUEST, "Verification code is incorrect.")
    conn.execute("UPDATE verification_codes SET used_at = ? WHERE id = ?", (ts, row["id"]))
    return None


def consume_verification_code(email: str, purpose: str, code: str) -> None:
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        error = check_and_consume_code(conn, email, purpose, code)
    if error:
        raise error


def verify_email(data: dict[str, Any]) -> dict[str, Any]:
    email = str(data.get("email", "")).strip().lower()
    code = str(data.get("code", "")).strip()
    if not email or not code:
        raise AppError(HTTPStatus.BAD_REQUEST, "Email and verification code are required.")
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        error = check_and_consume_code(conn, email, "register", code)
        if error is None:
            result = conn.execute("UPDATE users SET email_verified = 1 WHERE email = ?", (email,))
            if result.rowcount == 0:
                raise AppError(HTTPStatus.NOT_FOUND, "User was not found.")
    if error:
        raise error
    # The code proves the address and the password was set at registration:
    # sign the user in right away.
    with db() as conn:
        user = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    return {**create_session(user), "email": email, "email_verified": True, "message": "Email verified."}


def create_session(user: sqlite3.Row) -> dict[str, Any]:
    token = secrets.token_urlsafe(32)
    ts = now_ts()
    expires_at = ts + SESSION_TTL_SECONDS
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        current = conn.execute("SELECT password_hash, email_verified FROM users WHERE id = ?", (user["id"],)).fetchone()
        if current is None or not current["email_verified"] or current["password_hash"] != user["password_hash"]:
            raise AppError(HTTPStatus.UNAUTHORIZED, "Invalid email or password.")
        conn.execute(
            """
            INSERT INTO sessions (token_hash, user_id, email, created_at, expires_at, last_seen_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (session_token_hash(token), user["id"], user["email"], ts, expires_at, ts),
        )
        conn.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (ts, user["id"]))
    return {
        "token": token,
        "expires_at": expires_at,
        "expires_in_seconds": SESSION_TTL_SECONDS,
        "user": {
            "email": user["email"],
            "display_name": user["display_name"],
            "role": user["role"],
            "preferred_language": user["preferred_language"],
        },
    }


# Hash compared against for unknown addresses (never matches a real password).
_UNKNOWN_USER_HASH = hash_password(secrets.token_urlsafe(32))


def login_user(data: dict[str, Any]) -> dict[str, Any]:
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))
    if not email or not password:
        raise AppError(HTTPStatus.BAD_REQUEST, "Email and password are required.")
    with db() as conn:
        user = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    if user is None:
        # Same PBKDF2 work as for a known account, so the response time does
        # not reveal whether the address is registered.
        verify_password(password, _UNKNOWN_USER_HASH)
        raise AppError(HTTPStatus.UNAUTHORIZED, "Invalid email or password.")
    if not verify_password(password, user["password_hash"]):
        raise AppError(HTTPStatus.UNAUTHORIZED, "Invalid email or password.")
    if ADMIN_EMAIL and admin_email_bootstrap_enabled() and email == ADMIN_EMAIL and (user["role"] != "admin" or not user["email_verified"]):
        with db() as conn:
            conn.execute("UPDATE users SET role = 'admin', email_verified = 1 WHERE id = ?", (user["id"],))
            user = conn.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone()
    if not user["email_verified"]:
        raise AppError(HTTPStatus.FORBIDDEN, "Email is not verified.")
    return create_session(user)


def user_from_token(token: str) -> dict[str, Any] | None:
    if not token:
        return None
    token_hash = session_token_hash(token)
    ts = now_ts()
    with db() as conn:
        row = conn.execute(
            """
            SELECT sessions.*, users.display_name, users.role, users.preferred_language, users.email_verified
            FROM sessions
            JOIN users ON users.id = sessions.user_id
            WHERE sessions.token_hash = ?
            """,
            (token_hash,),
        ).fetchone()
        if row is None or row["expires_at"] < ts:
            return None
        conn.execute("UPDATE sessions SET last_seen_at = ? WHERE token_hash = ?", (ts, token_hash))
    return {
        "id": row["user_id"],
        "email": row["email"],
        "display_name": row["display_name"],
        "role": row["role"],
        "preferred_language": row["preferred_language"],
        "email_verified": bool(row["email_verified"]),
        "session_expires_at": row["expires_at"],
    }


def bearer_token(handler: SimpleHTTPRequestHandler) -> str:
    value = handler.headers.get("authorization", "")
    if value.lower().startswith("bearer "):
        return value[7:].strip()
    return ""


def require_authenticated_user(handler: SimpleHTTPRequestHandler) -> dict[str, Any]:
    user = user_from_token(bearer_token(handler))
    if user is None:
        raise AppError(HTTPStatus.UNAUTHORIZED, "Login is required.")
    handler.current_user = user
    return user


def logout_user(token: str) -> dict[str, Any]:
    if token:
        with db() as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (session_token_hash(token),))
    return {"authenticated": False, "message": "Logged out."}


def request_password_reset(data: dict[str, Any]) -> dict[str, Any]:
    email = str(data.get("email", "")).strip().lower()
    if not email:
        raise AppError(HTTPStatus.BAD_REQUEST, "Email is required.")
    ensure_verification_delivery_allowed()
    generic_response: dict[str, Any] = {
        "email": email,
        "verification_expires_in_seconds": CODE_TTL_SECONDS,
        "resend_cooldown_seconds": VERIFICATION_RESEND_COOLDOWN_SECONDS,
        "message": "If this email is registered, a reset code has been sent.",
    }
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        user = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        if user is None:
            return generic_response
        code = f"{secrets.randbelow(1000000):06d}"
        ts = now_ts()
        conn.execute("UPDATE verification_codes SET used_at = ? WHERE email = ? AND purpose = 'password_reset' AND used_at IS NULL", (ts, email))
        conn.execute(
            "INSERT INTO verification_codes (email, purpose, code_hash, expires_at, created_at) VALUES (?, 'password_reset', ?, ?, ?)",
            (email, verification_code_hash(code), ts + CODE_TTL_SECONDS, ts),
        )
    try:
        delivery = email_service.send_verification_code(email, "password_reset", code, CODE_TTL_SECONDS)
    except email_service.EmailError:
        # Do not disclose whether this address exists, even on delivery failure.
        sys.stderr.write("Password recovery email delivery failed; check email provider configuration.\n")
        return generic_response
    if not delivery.sent and allow_prototype_codes():
        generic_response["prototype_code"] = code
    return generic_response


def reset_password(data: dict[str, Any]) -> dict[str, Any]:
    email = str(data.get("email", "")).strip().lower()
    code = str(data.get("code", "")).strip()
    new_password = str(data.get("new_password", ""))
    if not email or not code:
        raise AppError(HTTPStatus.BAD_REQUEST, "Email and reset code are required.")
    validate_new_password(new_password)
    password_hash = hash_password(new_password)
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        error = check_and_consume_code(conn, email, "password_reset", code)
        if error is None:
            # A reset code also proves ownership for an unfinished registration.
            result = conn.execute("UPDATE users SET password_hash = ?, email_verified = 1 WHERE email = ?", (password_hash, email))
            if result.rowcount == 0:
                raise AppError(HTTPStatus.NOT_FOUND, "User was not found.")
            revoke_account_credentials(conn, email)
    if error:
        raise error
    return {"email": email, "message": "Password has been reset."}


def revoke_account_credentials(conn: sqlite3.Connection, email: str) -> None:
    conn.execute("DELETE FROM sessions WHERE user_id IN (SELECT id FROM users WHERE email = ?)", (email,))
    conn.execute("UPDATE verification_codes SET used_at = ? WHERE email = ? AND used_at IS NULL", (now_ts(), email))


def change_password(data: dict[str, Any], authenticated_user: dict[str, Any]) -> dict[str, Any]:
    current_password = str(data.get("current_password", ""))
    new_password = str(data.get("new_password", ""))
    validate_new_password(new_password)
    with db() as conn:
        user = conn.execute("SELECT * FROM users WHERE id = ?", (authenticated_user["id"],)).fetchone()
    if user is None or not verify_password(current_password, user["password_hash"]):
        raise AppError(HTTPStatus.BAD_REQUEST, "Current password is incorrect.", {"field": "current_password"})
    if current_password == new_password:
        raise AppError(HTTPStatus.BAD_REQUEST, "New password must differ from the current password.", {"field": "new_password"})
    password_hash = hash_password(new_password)
    with db() as conn:
        # Compare-and-set prevents a concurrent reset/change from being overwritten.
        result = conn.execute("UPDATE users SET password_hash = ? WHERE id = ? AND password_hash = ?",
                              (password_hash, user["id"], user["password_hash"]))
        if result.rowcount != 1:
            raise AppError(HTTPStatus.CONFLICT, "Password changed elsewhere. Please sign in again.")
        revoke_account_credentials(conn, user["email"])
    return {"message": "Password has been changed. Please sign in again."}
