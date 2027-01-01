"""Initialize only missing local keys. Never print secrets or overwrite existing keys."""

import argparse
import json
import os
from datetime import datetime, timedelta, timezone
import re
import secrets
from pathlib import Path


def buyer_pilot(data):
    """One-time personal pilot. Existing membership or grants require a manual merge."""
    until = (datetime.now(timezone.utc).date() + timedelta(days=30)).isoformat()
    members = {
        secrets.token_hex(32): dict(workspace="pilot", user="owner", role="admin")
    }
    grants = {
        name: dict(
            reference="Singapore Open Data Licence / " + name,
            research=True,
            until=until,
        )
        for name in ("sg_acra", "sg_gebiz")
    }
    values = dict(
        BUYER_MEMBERS=json.dumps(members),
        BUYER_DISCOVERY_WORKSPACES="pilot",
        CRM_SOURCE_GRANTS=json.dumps(grants),
    )
    for key, value in values.items():
        pattern = re.compile(
            r"(?m)^[ \t]*(?:export[ \t]+)?" + key + r"[ \t]*=([^\n]*)$"
        )
        matches = list(pattern.finditer(data))
        if (
            os.environ.get(key)
            or len(matches) > 1
            or (matches and matches[0].group(1).strip().strip("'\"") not in ("", "{}"))
        ):
            raise SystemExit(
                f"Existing {key}. Merge manually per docs/buyers.md. No files changed."
            )
        new = key + "='" + value + "'"
        data = (
            pattern.sub(lambda _: new, data)
            if matches
            else data.rstrip() + "\n" + new + "\n"
        )
    return data, list(values)


def initialize(root, *, buyer_sg=False):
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
    if buyer_sg:
        data, buyer_keys = buyer_pilot(data)
        changed.extend(buyer_keys)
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
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--buyer-sg",
        action="store_true",
        help="Opt into SG open data research for a new local pilot (30 days)",
    )
    initialize(
        Path(__file__).resolve().parents[1], buyer_sg=parser.parse_args().buyer_sg
    )
