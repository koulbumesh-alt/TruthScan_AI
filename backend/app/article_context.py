from __future__ import annotations

import html
import ipaddress
import json
import re
import socket
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx


MAX_PAGE_BYTES = 1_200_000
MAX_CONTEXT_PARAGRAPHS = 4
MAX_CONTEXT_CHARACTERS = 3_200
ARTICLE_TYPES = {"article", "newsarticle", "reportagenewsarticle", "analysisnewsarticle"}


def _clean(value: Any, limit: int = 4_000) -> str:
    if value is None:
        return ""
    text = html.unescape(str(value))
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def _public_host(hostname: str) -> bool:
    try:
        addresses = {
            ipaddress.ip_address(item[4][0])
            for item in socket.getaddrinfo(hostname, None, proto=socket.IPPROTO_TCP)
        }
    except (OSError, ValueError):
        return False
    for address in addresses:
        if (
            address.is_private
            or address.is_loopback
            or address.is_link_local
            or address.is_reserved
            or address.is_multicast
            or address.is_unspecified
        ):
            return False
    return bool(addresses)


def _safe_url(value: str) -> bool:
    try:
        parsed = urlparse(value)
        return parsed.scheme in {"http", "https"} and bool(parsed.hostname) and _public_host(parsed.hostname)
    except (ValueError, UnicodeError):
        return False


class ArticlePageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, str] = {}
        self.title_parts: list[str] = []
        self.jsonld_parts: list[str] = []
        self.article_paragraphs: list[str] = []
        self._in_title = False
        self._in_jsonld = False
        self._article_depth = 0
        self._main_depth = 0
        self._paragraph_scope = ""
        self._paragraph_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {str(key).casefold(): value or "" for key, value in attrs}
        tag = tag.casefold()
        if tag == "meta":
            key = (values.get("property") or values.get("name") or values.get("itemprop") or "").casefold()
            content = values.get("content", "")
            if key and content and key not in self.meta:
                self.meta[key] = content
        elif tag == "title":
            self._in_title = True
        elif tag == "script" and "ld+json" in values.get("type", "").casefold():
            self._in_jsonld = True
        elif tag == "article":
            self._article_depth += 1
        elif tag == "main":
            self._main_depth += 1
        elif tag == "p" and (self._article_depth or self._main_depth):
            self._paragraph_scope = "article" if self._article_depth else "main"
            self._paragraph_parts = []

    def handle_endtag(self, tag: str) -> None:
        tag = tag.casefold()
        if tag == "title":
            self._in_title = False
        elif tag == "script" and self._in_jsonld:
            self._in_jsonld = False
        elif tag == "p" and self._paragraph_scope:
            text = _clean(" ".join(self._paragraph_parts), 1_200)
            if len(text) >= 50:
                self.article_paragraphs.append(text)
            self._paragraph_scope = ""
            self._paragraph_parts = []
        elif tag == "article" and self._article_depth:
            self._article_depth -= 1
        elif tag == "main" and self._main_depth:
            self._main_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_parts.append(data)
        if self._in_jsonld:
            self.jsonld_parts.append(data)
        if self._paragraph_scope:
            self._paragraph_parts.append(data)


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


def _article_jsonld(parts: list[str]) -> dict[str, Any]:
    raw = "".join(parts).strip()
    if not raw:
        return {}
    documents: list[Any] = []
    try:
        documents.append(json.loads(raw))
    except json.JSONDecodeError:
        for candidate in re.findall(r"\{.*?\}(?=\s*\{?|\s*$)", raw, flags=re.S):
            try:
                documents.append(json.loads(candidate))
            except json.JSONDecodeError:
                continue
    for document in documents:
        for item in _walk_json(document):
            item_type = item.get("@type", "")
            types = item_type if isinstance(item_type, list) else [item_type]
            if any(str(kind).casefold() in ARTICLE_TYPES for kind in types):
                return item
    return {}


def _author(value: Any) -> str:
    if isinstance(value, dict):
        return _clean(value.get("name"), 200)
    if isinstance(value, list):
        names = [_author(item) for item in value]
        return ", ".join(name for name in names if name)[:200]
    return _clean(value, 200)


def _body_paragraphs(body: str) -> list[str]:
    raw_parts = [part.strip() for part in re.split(r"\n{2,}|\r\n{2,}", body) if part.strip()]
    if len(raw_parts) <= 1:
        sentences = re.split(r"(?<=[.!?।])\s+", _clean(body, 8_000))
        raw_parts = []
        current = ""
        for sentence in sentences:
            sentence = sentence.strip()
            if not sentence:
                continue
            if current and len(current) + len(sentence) > 650:
                raw_parts.append(current)
                current = sentence
            else:
                current = f"{current} {sentence}".strip()
        if current:
            raw_parts.append(current)
    return [_clean(part, 800) for part in raw_parts if len(_clean(part)) >= 50]


def _select_paragraphs(candidates: list[str]) -> list[str]:
    selected: list[str] = []
    seen: set[str] = set()
    total = 0
    for candidate in candidates:
        text = _clean(candidate, 800)
        key = re.sub(r"\W+", " ", text.casefold()).strip()
        if len(text) < 50 or not key or key in seen:
            continue
        if total + len(text) > MAX_CONTEXT_CHARACTERS:
            remaining = MAX_CONTEXT_CHARACTERS - total
            if remaining >= 140:
                text = text[:remaining].rsplit(" ", 1)[0] + "…"
            else:
                break
        selected.append(text)
        seen.add(key)
        total += len(text)
        if len(selected) >= MAX_CONTEXT_PARAGRAPHS:
            break
    return selected


async def fetch_source_context(url: str, timeout: int = 12) -> dict[str, Any]:
    """Retrieve attributed context from only the article's own public page.

    No other publisher is queried here. Redirects are checked one by one to
    prevent access to private network addresses, and downloaded HTML is capped.
    """
    current = url
    headers = {
        "User-Agent": "TRUTHSCAN/1.0 (source-specific article context)",
        "Accept": "text/html,application/xhtml+xml",
    }
    async with httpx.AsyncClient(timeout=timeout, headers=headers, follow_redirects=False) as client:
        for _ in range(5):
            if not _safe_url(current):
                raise ValueError("Only public article pages can be retrieved.")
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
                parser = ArticlePageParser()
                parser.feed(markup)
                structured = _article_jsonld(parser.jsonld_parts)
                body = _clean(structured.get("articleBody"), 8_000)
                body_parts = _body_paragraphs(body) if body else []
                paragraphs = _select_paragraphs([*body_parts, *parser.article_paragraphs])
                description = _clean(
                    structured.get("description")
                    or parser.meta.get("og:description")
                    or parser.meta.get("twitter:description")
                    or parser.meta.get("description"),
                    1_200,
                )
                if not paragraphs and description:
                    paragraphs = [description]
                headline = _clean(
                    structured.get("headline")
                    or parser.meta.get("og:title")
                    or " ".join(parser.title_parts),
                    500,
                )
                keywords_value = structured.get("keywords") or parser.meta.get("news_keywords") or ""
                if isinstance(keywords_value, list):
                    keywords = [_clean(item, 80) for item in keywords_value if _clean(item, 80)]
                else:
                    keywords = [_clean(item, 80) for item in str(keywords_value).split(",") if _clean(item, 80)]
                return {
                    "headline": headline,
                    "description": description,
                    "paragraphs": paragraphs,
                    "author": _author(structured.get("author")) or _clean(parser.meta.get("author"), 200),
                    "published_at": _clean(structured.get("datePublished") or parser.meta.get("article:published_time"), 100),
                    "modified_at": _clean(structured.get("dateModified") or parser.meta.get("article:modified_time"), 100),
                    "section": _clean(structured.get("articleSection") or parser.meta.get("article:section"), 120),
                    "keywords": keywords[:12],
                    "final_host": urlparse(current).hostname or "",
                }
    return {}
