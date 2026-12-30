"""Email extraction and noise filtering from crawled HTML and Markdown."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import unquote

EMAIL_REGEX = re.compile(
    r"(?<![A-Za-z0-9._%+\-])([A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9.\-]{1,253}\.[A-Za-z]{2,16})(?![A-Za-z0-9._%+\-])"
)
MAILTO_REGEX = re.compile(r"mailto:([^?\"'>\s#]+)", re.IGNORECASE)

IGNORED_EXTENSIONS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".svg",
    ".webp",
    ".ico",
    ".css",
    ".js",
    ".woff",
    ".woff2",
    ".ttf",
    ".eot",
    ".pdf",
    ".mp4",
    ".mp3",
}

IGNORED_DOMAIN_SUBSTRINGS = (
    "sentry.io",
    "sentry-next.wixpress.com",
    "wixpress.com",
    "wix.com",
    "squarespace.com",
    "shopify.com",
    "wordpress.org",
    "w3.org",
    "schema.org",
    "cloudflare.com",
    "googletagmanager.com",
    "google-analytics.com",
    "googleusercontent.com",
    "gravatar.com",
    "facebook.com",
    "instagram.com",
    "linkedin.com",
    "twitter.com",
    "x.com",
    "jsdelivr.net",
    "yourdomain.com",
    "domain.com",
    "email.com",
    "mysite.com",
)

IGNORED_LOCAL_PREFIXES = (
    "noreply",
    "no-reply",
    "donotreply",
    "do-not-reply",
    "mailer-daemon",
    "postmaster",
    "webmaster",
    "abuse",
    "privacy",
    "gdpr",
    "dpo",
    "unsubscribe",
    "notifications",
)


@dataclass(frozen=True)
class ExtractedEmail:
    email: str
    source_page: str


def is_junk_email(email: str) -> bool:
    """Return True if the extracted string looks like an asset filename or platform noise."""
    cleaned = email.strip().lower()
    if "@" not in cleaned or cleaned.count("@") != 1:
        return True

    local, domain = cleaned.split("@", 1)
    if not local or not domain or "." not in domain:
        return True

    for ext in IGNORED_EXTENSIONS:
        if cleaned.endswith(ext) or domain.endswith(ext):
            return True

    # Filter webpack/retina asset names like logo@2x.png or icon@3x.webp
    if re.search(r"@\d+x\.", cleaned):
        return True

    if any(sub in domain for sub in IGNORED_DOMAIN_SUBSTRINGS):
        return True

    if any(local == prefix or local.startswith(prefix + ".") or local.startswith(prefix + "-") for prefix in IGNORED_LOCAL_PREFIXES):
        return True

    # Reject long hex hashes (e.g. Sentry DSNs or tracking IDs)
    if re.fullmatch(r"[0-9a-f]{24,}", local):
        return True

    return False


def extract_emails_from_text(content: str, source_page: str) -> list[ExtractedEmail]:
    """Extract deduplicated candidate contact emails from HTML/Markdown text."""
    if not content:
        return []

    candidates: list[str] = []
    for match in MAILTO_REGEX.findall(content):
        candidates.append(unquote(match).strip().strip(".,;:()[]<>\"'"))
    for match in EMAIL_REGEX.findall(content):
        candidates.append(match.strip().strip(".,;:()[]<>\"'"))

    seen: set[str] = set()
    results: list[ExtractedEmail] = []
    for raw in candidates:
        lowered = raw.lower()
        if lowered in seen or is_junk_email(lowered):
            continue
        seen.add(lowered)
        results.append(ExtractedEmail(email=lowered, source_page=source_page))
    return results
