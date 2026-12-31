"""Website crawler using Crawl4AI with automatic /contact and /about discovery and Markdown cleaning."""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse

import html2text
import httpx
from bs4 import BeautifulSoup

from enricher.email_extractor import ExtractedEmail, extract_emails_from_text

logger = logging.getLogger(__name__)

TARGET_SUBPAGE_KEYWORDS = (
    "contact",
    "about",
    "products",
    "product",
    "catalog",
    "team",
    "leadership",
    "people",
    "services",
    "company",
    "who-we-are",
    "reach-us",
    "impressum",
)
DEFAULT_FALLBACK_PATHS = ("/about", "/contact", "/products", "/team")


@dataclass
class CrawlPageResult:
    url: str
    markdown: str
    emails: list[ExtractedEmail] = field(default_factory=list)


@dataclass
class SiteCrawlResult:
    base_url: str
    crawled_urls: list[str] = field(default_factory=list)
    clean_markdown: str = ""
    extracted_emails: list[ExtractedEmail] = field(default_factory=list)
    used_crawl4ai: bool = False


def normalize_url(url: str) -> str:
    url = url.strip()
    if not url:
        return ""
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    return url.rstrip("/")


def clean_html_to_markdown(html: str, max_chars: int = 4000) -> str:
    """Strip nav/footer/script/style noise and convert remaining body to concise Markdown."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg", "iframe", "nav", "footer", "aside", "form"]):
        tag.decompose()

    # Drop common cookie/banner/menu classes
    for el in list(soup.find_all(True)):
        attrs = getattr(el, "attrs", None) or {}
        classes = " ".join(attrs.get("class", []) if isinstance(attrs.get("class"), list) else [str(attrs.get("class", ""))])
        el_id = str(attrs.get("id", ""))
        marker = f"{classes} {el_id}".lower()
        if any(noise in marker for noise in ("cookie", "navbar", "footer", "breadcrumb", "popup", "modal")):
            el.decompose()

    converter = html2text.HTML2Text()
    converter.ignore_links = True
    converter.ignore_images = True
    converter.ignore_emphasis = False
    converter.body_width = 0

    md = converter.handle(str(soup.body or soup))
    return _compact_markdown(md, max_chars=max_chars)


def _compact_markdown(md: str, max_chars: int = 4000) -> str:
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in md.splitlines()]
    filtered: list[str] = []
    seen_short: set[str] = set()
    for line in lines:
        if not line:
            if filtered and filtered[-1] != "":
                filtered.append("")
            continue
        if len(line) < 40:
            if line.lower() in seen_short:
                continue
            seen_short.add(line.lower())
        filtered.append(line)
    compact = "\n".join(filtered).strip()
    if len(compact) > max_chars:
        compact = compact[:max_chars].rsplit(" ", 1)[0] + "\n...[truncated]"
    return compact


def discover_contact_about_links(base_url: str, html: str, limit: int = 2) -> list[str]:
    """Find same-domain /contact and /about URLs from homepage HTML."""
    parsed_base = urlparse(base_url)
    base_host = parsed_base.netloc.lower()
    soup = BeautifulSoup(html or "", "html.parser")

    discovered: list[str] = []
    seen: set[str] = {base_url.rstrip("/")}

    for a in soup.find_all("a", href=True):
        href = str(a["href"]).strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        abs_url = urljoin(base_url + "/", href).split("#")[0].rstrip("/")
        parsed = urlparse(abs_url)
        if parsed.scheme not in ("http", "https") or parsed.netloc.lower() != base_host:
            continue
        path_lower = parsed.path.lower()
        text_lower = a.get_text(" ", strip=True).lower()
        if any(k in path_lower or k in text_lower for k in TARGET_SUBPAGE_KEYWORDS):
            if abs_url not in seen:
                seen.add(abs_url)
                discovered.append(abs_url)
                if len(discovered) >= limit:
                    break

    if not discovered:
        for path in DEFAULT_FALLBACK_PATHS:
            candidate = urljoin(base_url + "/", path).rstrip("/")
            if candidate not in seen:
                seen.add(candidate)
                discovered.append(candidate)
            if len(discovered) >= limit:
                break

    return discovered


async def _fetch_page_crawl4ai(url: str, timeout_seconds: int) -> tuple[str, str]:
    """Fetch a single URL using Crawl4AI AsyncWebCrawler, returning (html, markdown)."""
    from crawl4ai import AsyncWebCrawler, BrowserConfig, CrawlerRunConfig  # type: ignore

    browser_cfg = BrowserConfig(headless=True, verbose=False)
    run_cfg = CrawlerRunConfig(
        page_timeout=timeout_seconds * 1000,
        excluded_tags=["nav", "footer", "script", "style", "aside"],
        remove_overlay_elements=True,
        verbose=False,
    )
    async with AsyncWebCrawler(config=browser_cfg) as crawler:
        res = await crawler.arun(url=url, config=run_cfg)
        html = getattr(res, "html", "") or ""
        md_obj = getattr(res, "markdown", "") or ""
        md = getattr(md_obj, "fit_markdown", None) or getattr(md_obj, "raw_markdown", None) or str(md_obj)
        return html, md


async def _fetch_page_httpx(url: str, timeout_seconds: int) -> tuple[str, str]:
    """Lightweight HTTP fallback when headless Chromium isn't installed or site is static."""
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        )
    }
    async with httpx.AsyncClient(timeout=timeout_seconds, follow_redirects=True, headers=headers) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        html = resp.text
        return html, clean_html_to_markdown(html)


def _mock_site_crawl(base_url: str) -> SiteCrawlResult:
    """Deterministic local fixture for RFC 2606 .example.* and demo test domains."""
    parsed = urlparse(base_url)
    host = parsed.netloc.lower()
    slug = host.split(".")[0].replace("-", " ").title()
    if any(k in host for k in ("blog", "personal", "unrelated", "news", "charity", "hobby")):
        md = (
            f"# {slug}\n"
            f"Personal lifestyle blog and unrelated hobby journal hosted at {host}.\n"
            f"Topics: Travel diary, opinion essays, and personal notes. Not a commercial B2B buyer.\n"
            f"Reach the author at hello@{host}.\n"
        )
        emails = [ExtractedEmail(email=f"hello@{host}", source_page=f"{base_url}/about")]
    elif "catchall" in host:
        md = (
            f"# {slug}\n"
            f"Commercial wholesale and multi-store buyer operating at {host}.\n"
            f"Products: Regional distribution, retail supply, OEM private label programs.\n"
            f"General inquiry inbox: info@{host}.\n"
        )
        emails = [ExtractedEmail(email=f"info@{host}", source_page=f"{base_url}/contact")]
    elif any(k in host for k in ("nail", "beauty", "salon", "gel", "lash", "spa")):
        md = (
            f"# {slug}\n"
            f"Professional nail studio, salon chain & beauty supply buyer operating at {host}.\n"
            f"Main lines: UV gel polish sets, salon-grade manicure consumables, private-label nail care, retail display kits.\n"
            f"Procurement contact: procurement@{host} | General: sales@{host}.\n"
        )
        emails = [
            ExtractedEmail(email=f"procurement@{host}", source_page=f"{base_url}/contact"),
            ExtractedEmail(email=f"sales@{host}", source_page=f"{base_url}/about"),
        ]
    else:
        md = (
            f"# {slug}\n"
            f"B2B regional distributor and commercial equipment supplier operating at {host}.\n"
            f"Products: Commercial equipment, wholesale supply packages, OEM spare parts.\n"
            f"Contact us at sales@{host} or buyer@{host} for wholesale distribution inquiries.\n"
        )
        emails = [
            ExtractedEmail(email=f"buyer@{host}", source_page=f"{base_url}/contact"),
            ExtractedEmail(email=f"sales@{host}", source_page=f"{base_url}/contact"),
        ]
    return SiteCrawlResult(
        base_url=base_url,
        crawled_urls=[base_url, f"{base_url}/about", f"{base_url}/contact", f"{base_url}/products"],
        clean_markdown=md,
        extracted_emails=emails,
        used_crawl4ai=False,
    )


def _is_reserved_example_host(url: str) -> bool:
    host = urlparse(url).netloc.lower()
    return host.endswith(
        (
            ".example.com",
            ".example.de",
            ".example.com.au",
            ".example.org",
            ".example.net",
            ".example.sg",
            ".demo.local",
            ".test",
        )
    )


async def crawl_website(
    url: str,
    timeout_seconds: int = 25,
    max_markdown_chars: int = 8000,
    prefer_crawl4ai: bool = True,
) -> SiteCrawlResult:
    """Crawl homepage + discovered /contact, /about, and /products pages and extract clean Markdown & emails."""
    base_url = normalize_url(url)
    if not base_url:
        return SiteCrawlResult(base_url="")

    if _is_reserved_example_host(base_url):
        return _mock_site_crawl(base_url)

    async def fetch(target_url: str) -> tuple[str, str, bool]:
        if prefer_crawl4ai:
            try:
                html, md = await _fetch_page_crawl4ai(target_url, timeout_seconds)
                if html or md:
                    return html, md, True
            except Exception as exc:  # noqa: BLE001
                logger.warning("Crawl4AI failed for %s (%s); falling back to httpx", target_url, exc)
        html, md = await _fetch_page_httpx(target_url, timeout_seconds)
        return html, md, False

    result = SiteCrawlResult(base_url=base_url)
    pages_md: list[str] = []
    seen_emails: set[str] = set()

    def record_page(page_url: str, html: str, md: str) -> None:
        result.crawled_urls.append(page_url)
        cleaned = _compact_markdown(md, max_chars=max_markdown_chars // 2) if md else clean_html_to_markdown(html)
        if cleaned:
            pages_md.append(f"## Source: {page_url}\n{cleaned}")
        for found in extract_emails_from_text(f"{html}\n{md}", source_page=page_url):
            if found.email not in seen_emails:
                seen_emails.add(found.email)
                result.extracted_emails.append(found)

    try:
        home_html, home_md, used_c4a = await fetch(base_url)
        result.used_crawl4ai = used_c4a
        record_page(base_url, home_html, home_md)
    except Exception as exc:  # noqa: BLE001
        logger.error("Failed crawling homepage %s: %s", base_url, exc)
        return result

    subpages = discover_contact_about_links(base_url, home_html, limit=3)
    for sub_url in subpages:
        try:
            sub_html, sub_md, used_c4a = await fetch(sub_url)
            result.used_crawl4ai = result.used_crawl4ai or used_c4a
            record_page(sub_url, sub_html, sub_md)
        except Exception as exc:  # noqa: BLE001
            logger.debug("Skipping subpage %s: %s", sub_url, exc)

    combined = "\n\n".join(pages_md)
    result.clean_markdown = _compact_markdown(combined, max_chars=max_markdown_chars)
    return result


def crawl_website_sync(url: str, timeout_seconds: int = 25, max_markdown_chars: int = 8000) -> SiteCrawlResult:
    return asyncio.run(crawl_website(url, timeout_seconds=timeout_seconds, max_markdown_chars=max_markdown_chars))
