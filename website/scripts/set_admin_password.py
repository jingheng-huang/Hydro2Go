#!/usr/bin/env python3
"""Create an administrator account or reset its password."""

from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from server import app
from server.auth import revoke_account_credentials  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Set the Hydro2Go local admin password.")
    parser.add_argument("--email", default=app.ADMIN_EMAIL, help="Administrator email address.")
    args = parser.parse_args()

    email = args.email.strip().lower()
    password = getpass.getpass("Hydro2Go admin password: ")
    confirm = getpass.getpass("Confirm password: ")
    if password != confirm:
        raise SystemExit("Passwords do not match.")
    if not app.password_ok(password):
        raise SystemExit("Password must be at least 8 characters and contain both letters and numbers.")

    app.init_db()
    ts = app.now_ts()
    with app.db() as conn:
        row = conn.execute("SELECT id, email FROM users WHERE lower(email) = ?", (email,)).fetchone()
        if row:
            conn.execute(
                """
                UPDATE users
                SET password_hash = ?, role = 'admin', email_verified = 1, auth_provider = 'password'
                WHERE id = ?
                """,
                (app.hash_password(password), row["id"]),
            )
        else:
            conn.execute(
                """
                INSERT INTO users (email, display_name, password_hash, role, email_verified, preferred_language, created_at, auth_provider)
                VALUES (?, ?, ?, 'admin', 1, 'en', ?, 'password')
                """,
                (email, email.split("@")[0], app.hash_password(password), ts),
            )
        revoke_account_credentials(conn, row["email"] if row else email)
    print(f"Admin password updated for {email}.")


if __name__ == "__main__":
    main()
