#!/usr/bin/env python3
"""Give an existing account the administrator role.

    python website/scripts/grant_admin.py someone@example.org --yes

Without --yes the script only reports what it would do."""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from server import ops_env

# Read from sys.argv before the database path is resolved.
ops_env.load_env_from_argv(ROOT)

from server import data_paths

DB_PATH = data_paths.db_path(ROOT)


def main(argv: list[str] | None = None) -> int:
    # allow_abbrev=False: --env-file/--no-env are read from sys.argv before argparse runs.
    parser = argparse.ArgumentParser(description="Give an existing Hydro2Go account the administrator role.",
                                     allow_abbrev=False)
    parser.add_argument("email", help="E-mail address of the registered account.")
    parser.add_argument("--yes", action="store_true", help="Apply the change (without it nothing is written).")
    ops_env.add_env_arguments(parser, ROOT)
    args = parser.parse_args(argv)

    email = args.email.strip().lower()
    if "@" not in email:
        print(f"Not an e-mail address: {args.email}", file=sys.stderr)
        return 2
    if not DB_PATH.is_file():
        print(f"Database not found: {DB_PATH} (check HYDRO2GO_DATA_DIR; start the website once to create it).",
              file=sys.stderr)
        return 1
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        try:
            row = conn.execute("SELECT id, email, role, email_verified FROM users WHERE lower(email) = ?",
                               (email,)).fetchone()
        except sqlite3.OperationalError as exc:
            print(f"Cannot read the users table of {DB_PATH}: {exc}", file=sys.stderr)
            return 1
        if row is None:
            print(f"No account {email} in {DB_PATH}. Register or sign in with this address once, then run "
                  "this script again.", file=sys.stderr)
            return 1
        if row["role"] == "admin":
            print(f"{row['email']} is already an administrator ({DB_PATH}).")
            return 0
        if not args.yes:
            print(f"Would set role=admin for {row['email']} (now role={row['role']}) in {DB_PATH}. "
                  "Nothing was changed: pass --yes to apply.", file=sys.stderr)
            return 1
        with conn:
            conn.execute("UPDATE users SET role = 'admin' WHERE id = ?", (row["id"],))
        print(f"{row['email']} is now an administrator ({DB_PATH}).")
        if not row["email_verified"]:
            print("This e-mail address is not verified yet; the account must finish verification before it "
                  "can sign in.")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
