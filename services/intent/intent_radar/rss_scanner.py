"""Lightweight RSS 2.0 / Atom public feed scanner with offline MOCK_INTENT_FEED support."""

from __future__ import annotations

import datetime as dt
import hashlib
import logging
import os
import re
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from b2b_core.config import get_settings
from b2b_core.enums import IntentSourcePlatform
from intent_radar.mock_feed import get_mock_intent_posts

logger = logging.getLogger(__name__)
HTML_TAG_RE = re.compile(r"<[^>]+>")


def _strip_html(raw: str) -> str:
    cleaned = HTML_TAG_RE.sub(" ", raw or "")
    return re.sub(r"\s+", " ", cleaned).strip()


def _parse_datetime(raw: str | None) -> str:
    if not raw:
        return dt.datetime.now(dt.timezone.utc).isoformat()
    val = raw.strip()
    try:
        return dt.datetime.fromisoformat(val.replace("Z", "+00:00")).isoformat()
    except ValueError:
        pass
    try:
        parsed = parsedate_to_datetime(val)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.isoformat()
    except Exception:
        return dt.datetime.now(dt.timezone.utc).isoformat()


def _detect_platform(feed_url: str, item_link: str) -> str:
    combined = f"{feed_url} {item_link}".lower()
    if "reddit.com" in combined:
        return IntentSourcePlatform.REDDIT.value
    if "linkedin.com" in combined:
        return IntentSourcePlatform.LINKEDIN_WEBHOOK.value
    return IntentSourcePlatform.FORUM_RSS.value


def parse_rss_or_atom_xml(xml_text: str, feed_url: str) -> list[dict[str, Any]]:
    """Parse standard RSS 2.0 or Atom XML into normalized raw intent signal dicts."""
    root = ET.fromstring(xml_text)
    results: list[dict[str, Any]] = []

    # RSS 2.0: <rss><channel><item>
    items = root.findall(".//item")
    if items:
        for item in items[:30]:
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or feed_url).strip()
            guid = (item.findtext("guid") or "").strip()
            desc = _strip_html(item.findtext("description") or "")
            author = (item.findtext("author") or item.findtext("{http://purl.org/dc/elements/1.1/}creator") or "").strip() or None
            pub_date = item.findtext("pubDate")
            ext_id = guid or hashlib.sha256(f"{link}|{title}".encode("utf-8")).hexdigest()[:32]
            if not title and not desc:
                continue
            results.append(
                {
                    "source_platform": _detect_platform(feed_url, link),
                    "external_id": ext_id[:250],
                    "source_url": link[:1000],
                    "author_handle": author[:150] if author else None,
                    "title": (title or desc[:120])[:500],
                    "raw_text": (desc or title)[:4000],
                    "detected_at": _parse_datetime(pub_date),
                }
            )
        return results

    # Atom: <feed xmlns="http://www.w3.org/2005/Atom"><entry>
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    entries = root.findall(".//atom:entry", ns) or root.findall(".//entry")
    for entry in entries[:30]:
        title = (entry.findtext("atom:title", default="", namespaces=ns) or entry.findtext("title") or "").strip()
        entry_id = (entry.findtext("atom:id", default="", namespaces=ns) or entry.findtext("id") or "").strip()
        link_el = entry.find("atom:link", ns) or entry.find("link")
        link = (link_el.attrib.get("href") if link_el is not None else None) or feed_url
        summary = (
            entry.findtext("atom:content", default="", namespaces=ns)
            or entry.findtext("atom:summary", default="", namespaces=ns)
            or entry.findtext("content")
            or entry.findtext("summary")
            or ""
        )
        summary_clean = _strip_html(summary)
        author_el = entry.find("atom:author/atom:name", ns) or entry.find("author/name")
        author = author_el.text.strip() if author_el is not None and author_el.text else None
        updated = entry.findtext("atom:updated", default="", namespaces=ns) or entry.findtext("updated")
        ext_id = entry_id or hashlib.sha256(f"{link}|{title}".encode("utf-8")).hexdigest()[:32]
        if not title and not summary_clean:
            continue
        results.append(
            {
                "source_platform": _detect_platform(feed_url, link),
                "external_id": ext_id[:250],
                "source_url": link[:1000],
                "author_handle": author[:150] if author else None,
                "title": (title or summary_clean[:120])[:500],
                "raw_text": (summary_clean or title)[:4000],
                "detected_at": _parse_datetime(updated),
            }
        )
    return results


def fetch_feed_signals(force_mock: bool | None = None, feed_urls: list[str] | None = None) -> list[dict[str, Any]]:
    """Fetch signals from mock dataset when MOCK_INTENT_FEED=true, or poll configured public RSS/Atom URLs."""
    settings = get_settings()
    env_mock = os.getenv("MOCK_INTENT_FEED")
    use_mock = (
        force_mock
        if force_mock is not None
        else (env_mock.lower() in ("true", "1", "yes") if env_mock is not None else settings.mock_intent_feed)
    )
    if use_mock:
        return get_mock_intent_posts()

    urls = feed_urls
    if urls is None:
        raw_feeds = os.getenv("INTENT_RSS_FEEDS") or settings.intent_rss_feeds or ""
        urls = [u.strip() for u in raw_feeds.split(",") if u.strip()]

    if not urls:
        logger.warning("MOCK_INTENT_FEED=false but INTENT_RSS_FEEDS is empty; returning empty scan.")
        return []

    collected: list[dict[str, Any]] = []
    with httpx.Client(timeout=15.0, follow_redirects=True, headers={"User-Agent": "B2B-Intent-Radar/2.2"}) as client:
        for url in urls:
            try:
                resp = client.get(url)
                resp.raise_for_status()
                collected.extend(parse_rss_or_atom_xml(resp.text, url))
            except Exception as exc:
                logger.warning("Failed to fetch RSS feed %s: %s", url, exc)
    return collected
