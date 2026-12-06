from __future__ import annotations

import asyncio
import hashlib
import html
import re
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote_plus

import feedparser
import httpx

from .social import _plain, _reddit_image_url, _reddit_video_url


REDDIT_GROUPS: dict[str, tuple[str, ...]] = {
    "Verification": ("IsItBullshit", "DebunkThis", "factcheck"),
    "India": ("india", "IndiaNews"),
    "World": ("news", "worldnews"),
}
ALL_SUBREDDITS = tuple(
    subreddit
    for subreddits in REDDIT_GROUPS.values()
    for subreddit in subreddits
)
GOOGLE_NEWS_LOCALE = "hl=en-IN&gl=IN&ceid=IN:en"


def _group_for(subreddit: str) -> str:
    lower = subreddit.casefold()
    for group, names in REDDIT_GROUPS.items():
        if any(lower == name.casefold() for name in names):
            return group
    return "World"


def _post_id(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:24]


def _published(entry: Any) -> str | None:
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if parsed:
        import calendar

        return datetime.fromtimestamp(calendar.timegm(parsed), UTC).isoformat()
    raw = str(entry.get("published") or entry.get("updated") or "")
    if raw:
        try:
            return datetime.fromisoformat(raw.replace("Z", "+00:00")).isoformat()
        except ValueError:
            return None
    return None


def _oauth_post(post: dict[str, Any]) -> dict[str, Any] | None:
    if post.get("over_18") or post.get("stickied"):
        return None
    title = _plain(str(post.get("title") or ""), 500)
    permalink_path = str(post.get("permalink") or "")
    if len(title) < 5 or not permalink_path.startswith("/"):
        return None
    subreddit = _plain(str(post.get("subreddit") or "Reddit"), 80)
    author = _plain(str(post.get("author") or ""), 120)
    body = _plain(str(post.get("selftext") or ""), 2_000)
    created_at = None
    try:
        created_at = datetime.fromtimestamp(
            float(post.get("created_utc")), tz=UTC
        ).isoformat()
    except (TypeError, ValueError, OSError):
        pass

    media_url = _reddit_video_url(post)
    media_kind = "video" if media_url else None
    if not media_url:
        media_url = _reddit_image_url(post)
        if media_url:
            media_kind = "image"
    thumbnail = html.unescape(str(post.get("thumbnail") or ""))
    if not thumbnail.startswith("http"):
        thumbnail = ""
    return {
        "id": str(post.get("name") or post.get("id") or _post_id(permalink_path)),
        "title": title,
        "body": body or None,
        "author": author.removeprefix("u/") or None,
        "subreddit": subreddit.removeprefix("r/"),
        "group": _group_for(subreddit),
        "permalink": f"https://www.reddit.com{permalink_path}",
        "created_at": created_at,
        "score": int(post.get("score") or 0),
        "comment_count": int(post.get("num_comments") or 0),
        "thumbnail_url": thumbnail or (media_url if media_kind == "image" else None),
        "media_url": media_url,
        "media_kind": media_kind,
        "discovery_method": "Reddit OAuth API",
        "direct_reddit_post": True,
    }


async def _reddit_oauth_posts(
    client_id: str,
    client_secret: str,
    user_agent: str,
    limit: int,
    timeout: int,
) -> list[dict[str, Any]]:
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(max(20, timeout), connect=min(15, timeout)),
        follow_redirects=True,
        headers={"User-Agent": user_agent},
    ) as client:
        token_response = await client.post(
            "https://www.reddit.com/api/v1/access_token",
            auth=httpx.BasicAuth(client_id, client_secret),
            data={"grant_type": "client_credentials"},
        )
        token_response.raise_for_status()
        token = str(token_response.json().get("access_token") or "")
        if not token:
            raise ValueError("Reddit OAuth returned no application token")
        communities = "+".join(ALL_SUBREDDITS)
        response = await client.get(
            f"https://oauth.reddit.com/r/{communities}/new",
            headers={"Authorization": f"Bearer {token}"},
            params={"limit": str(min(100, max(limit * 2, 40))), "raw_json": "1"},
        )
        response.raise_for_status()
        children = ((response.json().get("data") or {}).get("children") or [])
    posts = [
        parsed
        for child in children
        if isinstance(child, dict)
        and isinstance(child.get("data"), dict)
        if (parsed := _oauth_post(child["data"]))
    ]
    posts.sort(key=lambda item: item.get("created_at") or "", reverse=True)
    return posts[:limit]


def _discovery_queries() -> tuple[tuple[str, str], ...]:
    verification = " OR ".join(
        f"site:reddit.com/r/{name}" for name in REDDIT_GROUPS["Verification"]
    )
    india = " OR ".join(
        f"site:reddit.com/r/{name}" for name in REDDIT_GROUPS["India"]
    )
    world = " OR ".join(
        f"site:reddit.com/r/{name}" for name in REDDIT_GROUPS["World"]
    )
    return (
        ("Verification", f"({verification}) when:7d"),
        ("India", f"({india}) when:2d"),
        ("World", f"({world}) when:1d"),
    )


def _community_from_title(title: str, group: str) -> tuple[str, str]:
    for community in REDDIT_GROUPS[group]:
        match = re.match(
            rf"^(?:r/)?{re.escape(community)}(?:\s+on\s+Reddit)?\s*:\s*(.+)$",
            title,
            flags=re.I,
        )
        if match:
            return community, match.group(1).strip()
    return "Unknown", title


async def _google_discovery_group(
    client: httpx.AsyncClient,
    group: str,
    query: str,
    per_group: int,
) -> list[dict[str, Any]]:
    url = (
        "https://news.google.com/rss/search?q="
        f"{quote_plus(query)}&{GOOGLE_NEWS_LOCALE}"
    )
    response = await client.get(url)
    response.raise_for_status()
    parsed = feedparser.parse(response.content)
    if parsed.bozo and not parsed.entries:
        raise ValueError(str(parsed.bozo_exception))
    posts: list[dict[str, Any]] = []
    for entry in parsed.entries[:per_group]:
        raw_title = _plain(str(entry.get("title") or ""), 500)
        raw_title = re.sub(r"\s+-\s+Reddit$", "", raw_title, flags=re.I)
        subreddit, title = _community_from_title(raw_title, group)
        link = str(entry.get("link") or "").strip()
        if len(title) < 5 or not link.startswith("http"):
            continue
        description = _plain(
            str(entry.get("summary") or entry.get("description") or ""), 1_200
        )
        posts.append({
            "id": _post_id(f"{group}|{link}|{title}"),
            "title": title,
            "body": description or None,
            "author": None,
            "subreddit": subreddit,
            "group": group,
            "permalink": link,
            "created_at": _published(entry),
            "score": 0,
            "comment_count": 0,
            "thumbnail_url": None,
            "media_url": None,
            "media_kind": None,
            "discovery_method": "Google News Reddit discovery",
            "direct_reddit_post": False,
        })
    return posts


async def _google_reddit_posts(limit: int, timeout: int) -> list[dict[str, Any]]:
    per_group = max(5, min(30, (limit + 2) // 3 + 3))
    headers = {
        "User-Agent": "TRUTHSCAN/1.0 Reddit news discovery",
        "Accept": "application/rss+xml, application/xml, text/xml, */*",
    }
    async with httpx.AsyncClient(
        headers=headers,
        timeout=httpx.Timeout(max(20, timeout), connect=min(15, timeout)),
        follow_redirects=True,
    ) as client:
        batches = await asyncio.gather(
            *(
                _google_discovery_group(client, group, query, per_group)
                for group, query in _discovery_queries()
            ),
            return_exceptions=True,
        )
    posts: list[dict[str, Any]] = []
    for batch in batches:
        if isinstance(batch, list):
            posts.extend(batch)
    unique: dict[str, dict[str, Any]] = {}
    for post in posts:
        key = re.sub(r"\W+", " ", post["title"].casefold()).strip()
        if key and key not in unique:
            unique[key] = post
    ordered = list(unique.values())
    ordered.sort(key=lambda item: item.get("created_at") or "", reverse=True)
    return ordered[:limit]


async def fetch_reddit_posts(
    *,
    client_id: str,
    client_secret: str,
    user_agent: str,
    limit: int,
    timeout: int,
) -> dict[str, Any]:
    warnings: list[str] = []
    posts: list[dict[str, Any]] = []
    mode = "Google News Reddit discovery"
    if client_id and client_secret:
        try:
            posts = await _reddit_oauth_posts(
                client_id,
                client_secret,
                user_agent,
                limit,
                timeout,
            )
            mode = "Reddit OAuth API"
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            warnings.append(
                f"Reddit OAuth listing was unavailable ({type(exc).__name__}); current indexed Reddit discovery is shown instead."
            )
    if not posts:
        mode = "Google News Reddit discovery"
        posts = await _google_reddit_posts(limit, timeout)
        if not client_id or not client_secret:
            warnings.append(
                "Showing current Reddit posts indexed by Google News. Optional Reddit app credentials enable a more complete official new-post stream with scores, comments, and media metadata."
            )
        elif not warnings:
            warnings.append(
                "The official Reddit listing returned no usable posts, so current Google-indexed Reddit discovery is shown instead."
            )
        if not posts:
            warnings.append(
                "No current Reddit records were returned by the available discovery source."
            )
    return {
        "posts": posts,
        "mode": mode,
        "communities": [f"r/{name}" for name in ALL_SUBREDDITS],
        "warnings": warnings,
        "refreshed_at": datetime.now(UTC).isoformat(),
    }
