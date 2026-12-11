#!/usr/bin/env python3
"""Start the Hydro2Go website."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

WEBSITE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WEBSITE_ROOT))

from server import env_loader  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Start the Hydro2Go website.")
    parser.add_argument("--host", default="127.0.0.1", help="Use 0.0.0.0 to listen on all interfaces.")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--env-file", default=str(WEBSITE_ROOT / ".env"), help="Configuration file to load.")
    parser.add_argument("--no-env", action="store_true", help="Do not load a configuration file.")
    args = parser.parse_args(argv)

    if args.no_env:
        os.environ["HYDRO2GO_SKIP_ENV_FILE"] = "1"
        print("Configuration file: none")
    else:
        loaded = env_loader.load_env_file(args.env_file)
        print(f"Configuration file: {args.env_file} ({len(loaded)} value(s))")
    from server import app

    return app.main(["--host", args.host, "--port", str(args.port)])


if __name__ == "__main__":
    raise SystemExit(main())
