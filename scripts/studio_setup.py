"""Create a private Studio environment file exactly once. Never print keys."""

import argparse
import os
import re
import secrets
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", required=True, help="public DNS hostname, no scheme")
    parser.add_argument("--supabase-url", required=True)
    parser.add_argument(
        "--publishable-key", required=True, help="sb_publishable_ key only"
    )
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]+\.[a-z]{2,}", args.host):
        parser.error("Invalid host")
    if not re.fullmatch(r"https://[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", args.supabase_url):
        parser.error("Expected an HTTPS Supabase project origin")
    if not re.fullmatch(r"sb_publishable_[A-Za-z0-9_-]{10,}", args.publishable_key):
        parser.error("Use only the publishable key, never a secret or service role key")
    values = {
        "STUDIO_HOST": args.host,
        "SUPABASE_URL": args.supabase_url,
        "SUPABASE_PUBLISHABLE_KEY": args.publishable_key,
    }
    for name in ("STUDIO_OWNER_PASSWORD", "STUDIO_DB_PASSWORD", "APP_SECRET_KEY"):
        values[name] = secrets.token_hex(32)
    root = Path(__file__).resolve().parents[1]
    contents = (root / ".env.studio.example").read_text(encoding="utf-8")
    try:
        fd = os.open(root / ".env.studio", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        parser.error(
            ".env.studio already exists. Preserve it and update its values manually."
        )
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        for line in contents.splitlines():
            name, _, default = line.partition("=")
            print(name + "=" + values.get(name, default), file=out)
    print("Created .env.studio. Verify auth, DNS and source grants before launch.")


if __name__ == "__main__":
    main()
