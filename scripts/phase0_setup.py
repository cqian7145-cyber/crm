"""Initialize only missing local keys. Never print secrets or overwrite existing keys."""

import os
import re
import secrets
from pathlib import Path


def initialize(root):
    path = root / ".env"
    existing = path.exists()
    source = path if existing else root / ".env.example"
    data = source.read_text(encoding="utf-8-sig")
    changed = []
    for key in ("APP_SECRET_KEY", "CRM_OPERATOR_TOKEN", "CRM_INTERNAL_TOKEN"):
        pattern = re.compile(
            r"(?m)^[ \t]*(?:export[ \t]+)?" + key + r"[ \t]*=([^\n]*)$"
        )
        matches = list(pattern.finditer(data))
        if len(matches) > 1:
            raise SystemExit(f"Duplicate {key}, resolve manually")
        if matches:
            value = matches[0].group(1).strip().strip("'\"")
            if value:
                if len(value) < 32 or value.startswith(
                    ("change_me", "b2b-lead-studio-default", "your_")
                ):
                    raise SystemExit(
                        f"Existing {key} requires manual rotation. No files changed."
                    )
                continue
        new = key + "=" + secrets.token_hex(32)
        data = pattern.sub(new, data) if matches else data.rstrip() + "\n" + new + "\n"
        changed.append(key)
    if not existing or changed:
        tmp = root / (".env." + secrets.token_hex(8) + ".tmp")
        try:
            with os.fdopen(
                os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600),
                "w",
                encoding="utf-8",
            ) as f:
                f.write(data)
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
    print("Initialized " + ", ".join(changed) if changed else "Existing keys retained.")


if __name__ == "__main__":
    initialize(Path(__file__).resolve().parents[1])
