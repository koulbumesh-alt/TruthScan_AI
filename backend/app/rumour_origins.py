from __future__ import annotations

import html
import ipaddress
import json
import re
import socket
from datetime import UTC, datetime
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, urlencode, urljoin, urlparse, urlunparse

import httpx


MAX_PAGE_BYTES = 1_500_000
MAX_CITED_SOURCES = 8
BLOCK_TAGS = {"p", "blockquote", "figcaption", "li", "h2", "h3", "h4"}
CLAIM_CUES = (
    "claim", "claimed", "viral", "circulat", "shared", "posted", "uploaded",
    "source", "video", "photo", "image", "message", "rumour", "rumor",
    "दावा", "वायरल", "पोस्ट", "वीडियो", "तस्वीर", "साझा", "फर्जी", "भ्रामक",
)
NON_ORIGIN_CUES = (
    "detection tool", "ai detector", "reverse image", "forensic tool", "analysis tool",
    "research paper", "methodology", "verification tool", "fact-checking tool",
)
ARCHIVE_HOST_PARTS = (
    "archive.org", "archive.ph", "archive.is", "web.archive.org", "ghostarchive.org",
    "awesomescreenshot.com",
)
SKIP_HOST_PARTS = (
    "doubleclick.", "googlesyndication.", "google-analytics.", "googletagmanager.",
    "scorecardresearch.", "taboola.", "outbrain.", "amazon-adsystem.",
)


def _clean(value: Any, limit: int = 800) -> str:
    if value is None:
        return ""
    text = html.unescape(str(value))
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()[:limit]


def _public_host(hostname: str) -> bool:
    if not hostname or hostname.casefold() == "localhost":
        return False
    try:
        addresses = {
            ipaddress.ip_address(item[4][0])
            for item in socket.getaddrinfo(hostname, None, proto=socket.IPPROTO_TCP)
        }
    except (OSError, ValueError):
        return False
    return bool(addresses) and all(
        not (
            address.is_private
            or address.is_loopback
            or address.is_link_local
            or address.is_reserved
            or address.is_multicast
            or address.is_unspecified
        )
        for address in addresses
    )


def _safe_public_url(value: str) -> bool:
    try:
        parsed = urlparse(value)
        return parsed.scheme in {"http", "https"} and bool(parsed.hostname) and _public_host(parsed.hostname)
    except (ValueError, UnicodeError):
        return False


def _parse_datetime(value: Any) -> str | None:
    text = _clean(value, 100)
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC).isoformat()
    except ValueError:
        return None


def _walk_json(value: Any) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if isinstance(value, dict):
        found.append(value)
        for child in value.values():
            found.extend(_walk_json(child))
    elif isinstance(value, list):
        for child in value:
            found.extend(_walk_json(child))
    return found


class RumourCitationParser(HTMLParser):
    """Collect links together with the paragraph or embed that cites them."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[dict[str, str | None]] = []
        self.blocks: list[str] = []
        self.json_documents: list[Any] = []
        self._block_tag = ""
        self._block_depth = 0
        self._block_parts: list[str] = []
        self._block_links: list[dict[str, str]] = []
        self._block_datetime: str | None = None
        self._anchor_href = ""
        self._anchor_parts: list[str] = []
        self._anchor_before = ""
        self._jsonld = False
        self._json_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {str(key).casefold(): value or "" for key, value in attrs}
        tag = tag.casefold()
        if tag == "script" and "ld+json" in values.get("type", "").casefold():
            self._jsonld = True
            self._json_parts = []
            return
        if tag in BLOCK_TAGS:
            if not self._block_tag:
                self._block_tag = tag
                self._block_depth = 1
                self._block_parts = []
                self._block_links = []
                self._block_datetime = None
            else:
                self._block_depth += 1
        if tag == "time" and values.get("datetime") and self._block_tag:
            self._block_datetime = values["datetime"]
        if tag == "a" and values.get("href"):
            self._anchor_href = values["href"]
            self._anchor_parts = []
            self._anchor_before = _clean(" ".join(self._block_parts), 1_000)[-320:] if self._block_tag else ""
        for key in ("src", "cite", "data-instgrm-permalink"):
            value = values.get(key, "")
            if value and (tag in {"iframe", "blockquote", "video", "source"} or key == "data-instgrm-permalink"):
                entry = {"url": value, "text": "Embedded public post", "context": "Embedded public post", "datetime": self._block_datetime}
                if self._block_tag:
                    self._block_links.append({"url": value, "text": "Embedded public post"})
                else:
                    self.links.append(entry)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.casefold()
        if tag == "script" and self._jsonld:
            raw = "".join(self._json_parts).strip()
            if raw:
                try:
                    self.json_documents.append(json.loads(raw))
                except json.JSONDecodeError:
                    pass
            self._jsonld = False
            self._json_parts = []
            return
        if tag == "a" and self._anchor_href:
            text = _clean(" ".join(self._anchor_parts), 250)
            entry = {
                "url": self._anchor_href,
                "text": text,
                "near_context": _clean(f"{self._anchor_before} {text}", 500),
            }
            if self._block_tag:
                self._block_links.append(entry)
            else:
                self.links.append({**entry, "context": text, "datetime": None})
            self._anchor_href = ""
            self._anchor_parts = []
            self._anchor_before = ""
        if self._block_tag and tag in BLOCK_TAGS:
            self._block_depth -= 1
            if self._block_depth <= 0:
                context = _clean(" ".join(self._block_parts), 1_000)
                if context:
                    self.blocks.append(context)
                for link in self._block_links:
                    self.links.append({
                        **link,
                        "context": link.get("near_context") or context,
                        "datetime": self._block_datetime,
                    })
                self._block_tag = ""
                self._block_depth = 0
                self._block_parts = []
                self._block_links = []
                self._block_datetime = None

    def handle_data(self, data: str) -> None:
        if self._jsonld:
            self._json_parts.append(data)
            return
        if self._block_tag:
            self._block_parts.append(data)
        if self._anchor_href:
            self._anchor_parts.append(data)


def _unwrap_embed_url(value: str, base_url: str) -> str:
    absolute = urljoin(base_url, html.unescape(value).strip())
    try:
        parsed = urlparse(absolute)
    except ValueError:
        return ""
    host = (parsed.hostname or "").casefold()
    query = parse_qs(parsed.query)
    if "facebook.com" in host and parsed.path.casefold().startswith("/plugins/"):
        nested = (query.get("href") or [""])[0]
        if nested:
            return html.unescape(nested)
    if host.endswith("youtube.com") and "/embed/" in parsed.path:
        video_id = parsed.path.rstrip("/").rsplit("/", 1)[-1]
        return f"https://www.youtube.com/watch?v={video_id}"
    return absolute


def _normalized_url(value: str, base_url: str) -> str:
    unwrapped = _unwrap_embed_url(value, base_url)
    if not unwrapped:
        return ""
    try:
        parsed = urlparse(unwrapped)
        query = parse_qs(parsed.query, keep_blank_values=True)
        clean_query = {
            key: values for key, values in query.items()
            if not key.casefold().startswith("utm_")
            and key.casefold() not in {"fbclid", "gclid", "igshid", "ref", "ref_src"}
        }
        return urlunparse((
            parsed.scheme.casefold(), parsed.netloc.casefold(), parsed.path.rstrip("/") or "/",
            "", urlencode(clean_query, doseq=True), "",
        ))
    except ValueError:
        return ""


def _platform(url: str) -> tuple[str, str] | None:
    parsed = urlparse(url)
    host = (parsed.hostname or "").casefold().removeprefix("www.")
    path = parsed.path.casefold()
    query = parse_qs(parsed.query)
    if host in {"x.com", "twitter.com", "mobile.twitter.com"} and re.search(r"/status/\d+", path):
        return "X", "social_post"
    if host.endswith("facebook.com") and (
        any(token in path for token in ("/posts/", "/videos/", "/reel/", "/watch/", "/permalink/"))
        or "story_fbid" in query or "v" in query
    ):
        return "Facebook", "social_post"
    if host.endswith("instagram.com") and re.search(r"/(p|reel|reels|tv)/[^/]+", path):
        return "Instagram", "social_post"
    if host in {"youtube.com", "m.youtube.com", "youtu.be"} and (
        host == "youtu.be" or "/watch" in path or "/shorts/" in path
    ):
        return "YouTube", "video"
    if host.endswith("tiktok.com") and "/video/" in path:
        return "TikTok", "video"
    if host.endswith("reddit.com") and "/comments/" in path:
        return "Reddit", "social_post"
    if host.endswith("threads.net") and "/post/" in path:
        return "Threads", "social_post"
    return None


def _generic_public_source(url: str, context: str, anchor_text: str) -> tuple[str, str] | None:
    parsed = urlparse(url)
    host = (parsed.hostname or "").casefold().removeprefix("www.")
    if any(part in host for part in SKIP_HOST_PARTS):
        return None
    path = parsed.path.casefold()
    if any(token in path for token in ("/share", "/intent/", "/login", "/signup", "/privacy", "/terms", "/about", "/contact")):
        return None
    nearby = f"{context} {anchor_text}".casefold()
    if any(cue in nearby for cue in NON_ORIGIN_CUES):
        return None
    if any(part in host for part in ARCHIVE_HOST_PARTS):
        return "Archived public copy", "public_page"
    # Ordinary websites are included only when the nearby sentence attributes
    # publication or circulation to the linked page. A generic evidence/tool
    # link elsewhere in the fact-check is not treated as the rumour's source.
    strong_cues = (
        "shared", "posted", "uploaded", "published", "circulat", "viral post",
        "viral video", "source of the claim", "original post", "archived post",
        "साझा", "पोस्ट किया", "अपलोड", "प्रकाशित", "वायरल",
    )
    if not any(cue in nearby for cue in strong_cues):
        return None
    return host or "Public website", "public_page"


def _account_from_url(url: str, platform: str) -> str | None:
    parsed = urlparse(url)
    parts = [part for part in parsed.path.split("/") if part]
    if platform == "X" and parts:
        return f"@{parts[0]}"
    if platform == "Instagram" and len(parts) >= 3:
        return None
    if platform == "TikTok" and parts and parts[0].startswith("@"):
        return parts[0]
    if platform == "Reddit" and len(parts) >= 2 and parts[0].casefold() in {"r", "u", "user"}:
        return f"{parts[0]}/{parts[1]}"
    return None


def _x_snowflake_datetime(url: str) -> str | None:
    match = re.search(r"/status/(\d+)", url)
    if not match:
        return None
    try:
        milliseconds = (int(match.group(1)) >> 22) + 1_288_834_974_657
        parsed = datetime.fromtimestamp(milliseconds / 1_000, UTC)
        if parsed.year < 2006 or parsed > datetime.now(UTC):
            return None
        return parsed.isoformat()
    except (OverflowError, OSError, ValueError):
        return None


def _claim_review_data(documents: list[Any]) -> tuple[str, list[dict[str, Any]]]:
    claim = ""
    appearances: list[dict[str, Any]] = []
    for document in documents:
        for item in _walk_json(document):
            item_type = item.get("@type", "")
            types = item_type if isinstance(item_type, list) else [item_type]
            if not any(str(kind).casefold() == "claimreview" for kind in types):
                continue
            claim = claim or _clean(item.get("claimReviewed"), 700)
            reviewed = item.get("itemReviewed")
            reviewed_items = reviewed if isinstance(reviewed, list) else [reviewed]
            for reviewed_item in reviewed_items:
                if not isinstance(reviewed_item, dict):
                    continue
                appearance = reviewed_item.get("appearance") or reviewed_item.get("subjectOf") or []
                appearance_items = appearance if isinstance(appearance, list) else [appearance]
                for source in appearance_items:
                    if not isinstance(source, dict):
                        continue
                    url = source.get("url") or source.get("sameAs")
                    if url:
                        appearances.append({
                            "url": str(url),
                            "text": _clean(source.get("headline") or source.get("name"), 250),
                            "context": claim,
                            "datetime": source.get("datePublished") or reviewed_item.get("datePublished"),
                        })
    return claim, appearances


def _claim_from_blocks(blocks: list[str], fallback: str) -> tuple[str, str]:
    # Explicit Claim:/दावा: fields on the fact-check page outrank sidebar links
    # or related-story headlines that merely contain words such as “viral”.
    for block in blocks:
        explicit = re.search(
            r"(?:\bclaim|वायरल दावा|दावा)\s*[:：-]\s*(.+?)(?=\s+(?:fact|verdict|reality|सच्चाई|तथ्य)\s*[:：-])",
            block,
            flags=re.I | re.S,
        )
        if explicit:
            candidate = _clean(explicit.group(1), 700)
            if len(candidate) >= 20:
                return candidate, "fact_checker_claim_text"

    fallback_terms = {
        word for word in re.findall(r"[^\W_]+", fallback.casefold(), flags=re.UNICODE)
        if len(word) >= 4
    }
    ranked: list[tuple[int, str]] = []
    for block in blocks:
        normalized = block.casefold()
        if len(block) < 25 or len(block) > 700 or not any(cue in normalized for cue in CLAIM_CUES):
            continue
        block_terms = set(re.findall(r"[^\W_]+", normalized, flags=re.UNICODE))
        overlap = len(fallback_terms & block_terms)
        candidate = re.sub(
            r"^(claim|viral claim|the claim|दावा|वायरल दावा)\s*[:：-]\s*",
            "", block, flags=re.I,
        ).strip()
        ranked.append((overlap, candidate))
    if ranked:
        overlap, candidate = max(ranked, key=lambda item: item[0])
        if overlap >= 2 and len(candidate) >= 20:
            return _clean(candidate, 700), "fact_checker_claim_text"
    return _clean(fallback, 700), "review_headline"


def extract_rumour_origins(
    markup: str,
    page_url: str,
    review_headline: str,
) -> dict[str, Any]:
    parser = RumourCitationParser()
    parser.feed(markup)
    structured_claim, structured_links = _claim_review_data(parser.json_documents)
    claim_text, claim_basis = (
        (structured_claim, "structured_claim_review")
        if structured_claim
        else _claim_from_blocks(parser.blocks, review_headline)
    )

    review_host = (urlparse(page_url).hostname or "").casefold().removeprefix("www.")
    candidates: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in [*structured_links, *parser.links]:
        url = _normalized_url(str(raw.get("url") or ""), page_url)
        if not url or url in seen:
            continue
        parsed = urlparse(url)
        host = (parsed.hostname or "").casefold().removeprefix("www.")
        if not host or host == review_host or host.endswith(f".{review_host}"):
            continue
        context = _clean(raw.get("context") or raw.get("text"), 500)
        classified = _platform(url) or _generic_public_source(
            url, context, _clean(raw.get("text"), 250)
        )
        if not classified or not _safe_public_url(url):
            continue
        platform, source_kind = classified
        published_at = _parse_datetime(raw.get("datetime"))
        timestamp_basis = "fact_check_embed" if published_at else None
        if not published_at and platform == "X":
            published_at = _x_snowflake_datetime(url)
            timestamp_basis = "x_post_id" if published_at else None
        candidates.append({
            "url": url,
            "platform": platform,
            "source_kind": source_kind,
            "account": _account_from_url(url, platform),
            "title": _clean(raw.get("text"), 220) or f"{platform} source cited by the fact-checker",
            "citation_context": context or "Public source linked in the fact-check review.",
            "published_at": published_at,
            "timestamp_basis": timestamp_basis,
            "relationship": "fact_checker_cited",
        })
        seen.add(url)
        if len(candidates) >= MAX_CITED_SOURCES:
            break

    dated = [item for item in candidates if item.get("published_at")]
    earliest = min(dated, key=lambda item: str(item["published_at"])) if dated else None
    return {
        "claim_text": claim_text,
        "claim_basis": claim_basis,
        "cited_sources": candidates,
        "earliest_public_copy": earliest,
    }


async def fetch_rumour_origins(
    review_url: str,
    review_headline: str,
    timeout: int = 12,
) -> dict[str, Any]:
    current = review_url
    headers = {
        "User-Agent": "TRUTHSCAN/1.0 (public rumour-source trace)",
        "Accept": "text/html,application/xhtml+xml",
    }
    async with httpx.AsyncClient(timeout=timeout, headers=headers, follow_redirects=False) as client:
        for _ in range(5):
            if not _safe_public_url(current):
                raise ValueError("Only public fact-check pages can be traced.")
            async with client.stream("GET", current) as response:
                if response.status_code in {301, 302, 303, 307, 308}:
                    location = response.headers.get("location")
                    if not location:
                        break
                    current = urljoin(current, location)
                    continue
                response.raise_for_status()
                if "html" not in response.headers.get("content-type", "").casefold():
                    break
                chunks: list[bytes] = []
                size = 0
                async for chunk in response.aiter_bytes():
                    size += len(chunk)
                    if size > MAX_PAGE_BYTES:
                        break
                    chunks.append(chunk)
                markup = b"".join(chunks).decode(response.encoding or "utf-8", errors="replace")
                result = extract_rumour_origins(markup, current, review_headline)
                result["resolved_review_url"] = current
                return result
    return {
        "claim_text": _clean(review_headline, 700),
        "claim_basis": "review_headline",
        "cited_sources": [],
        "earliest_public_copy": None,
        "resolved_review_url": current,
    }
