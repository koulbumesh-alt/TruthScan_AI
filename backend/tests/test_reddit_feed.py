from __future__ import annotations

import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from backend.app import main
from backend.app.reddit_feed import _oauth_post, fetch_reddit_posts


class _Settings:
    reddit_client_id = ""
    reddit_client_secret = ""
    reddit_user_agent = "TRUTHSCAN tests"


class RedditFeedTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        main.reddit_feed_cache = None

    def test_direct_listing_normalizes_public_metadata_and_media(self) -> None:
        post = _oauth_post(
            {
                "id": "abc123",
                "title": "A claim shown in a Reddit image",
                "selftext": "The post supplies context.",
                "author": "reader",
                "subreddit": "factcheck",
                "permalink": "/r/factcheck/comments/abc123/example/",
                "created_utc": 1_700_000_000,
                "score": 42,
                "num_comments": 7,
                "post_hint": "image",
                "url_overridden_by_dest": "https://i.redd.it/example.jpg",
                "thumbnail": "https://preview.redd.it/example.jpg",
            }
        )
        self.assertIsNotNone(post)
        assert post is not None
        self.assertEqual(post["group"], "Verification")
        self.assertEqual(post["subreddit"], "factcheck")
        self.assertEqual(post["media_kind"], "image")
        self.assertEqual(post["media_url"], "https://i.redd.it/example.jpg")
        self.assertTrue(post["direct_reddit_post"])
        self.assertTrue(post["permalink"].startswith("https://www.reddit.com/"))

    async def test_without_credentials_uses_honestly_labelled_index_fallback(self) -> None:
        fallback = [{
            "id": "indexed-1",
            "title": "Current indexed Reddit title",
            "body": None,
            "author": None,
            "subreddit": "india",
            "group": "India",
            "permalink": "https://news.google.com/rss/articles/example",
            "created_at": datetime.now(UTC).isoformat(),
            "score": 0,
            "comment_count": 0,
            "thumbnail_url": None,
            "media_url": None,
            "media_kind": None,
            "discovery_method": "google_news_index",
            "direct_reddit_post": False,
        }]
        with patch(
            "backend.app.reddit_feed._google_reddit_posts",
            new=AsyncMock(return_value=fallback),
        ) as discovery:
            payload = await fetch_reddit_posts(
                client_id="",
                client_secret="",
                user_agent="TRUTHSCAN tests",
                limit=20,
                timeout=5,
            )
        discovery.assert_awaited_once()
        self.assertEqual(payload["mode"], "Google News Reddit discovery")
        self.assertFalse(payload["posts"][0]["direct_reddit_post"])
        self.assertIn("indexed by Google News", " ".join(payload["warnings"]))

    async def test_oauth_is_preferred_when_credentials_exist(self) -> None:
        settings = _Settings()
        settings.reddit_client_id = "client"
        settings.reddit_client_secret = "secret"
        direct = [{
            "id": "direct-1",
            "title": "Direct Reddit listing",
            "body": "Post body",
            "author": "reader",
            "subreddit": "worldnews",
            "group": "World",
            "permalink": "https://www.reddit.com/r/worldnews/comments/direct1/post/",
            "created_at": datetime.now(UTC).isoformat(),
            "score": 8,
            "comment_count": 2,
            "thumbnail_url": None,
            "media_url": None,
            "media_kind": None,
            "discovery_method": "reddit_oauth",
            "direct_reddit_post": True,
        }]
        with (
            patch("backend.app.reddit_feed._reddit_oauth_posts", new=AsyncMock(return_value=direct)) as oauth,
            patch("backend.app.reddit_feed._google_reddit_posts", new=AsyncMock()) as fallback,
        ):
            payload = await fetch_reddit_posts(
                client_id=settings.reddit_client_id,
                client_secret=settings.reddit_client_secret,
                user_agent=settings.reddit_user_agent,
                limit=20,
                timeout=5,
            )
        oauth.assert_awaited_once()
        fallback.assert_not_awaited()
        self.assertEqual(payload["mode"], "Reddit OAuth API")
        self.assertTrue(payload["posts"][0]["direct_reddit_post"])

    def test_route_filters_groups_and_bounds_output(self) -> None:
        posts = []
        for index, group in enumerate(("Verification", "India", "World")):
            posts.append({
                "id": f"post-{index}",
                "title": f"{group} post",
                "body": None,
                "author": None,
                "subreddit": "factcheck" if group == "Verification" else group.lower(),
                "group": group,
                "permalink": f"https://www.reddit.com/r/test/comments/{index}/post/",
                "created_at": datetime.now(UTC).isoformat(),
                "score": index,
                "comment_count": index,
                "thumbnail_url": None,
                "media_url": None,
                "media_kind": None,
                "discovery_method": "reddit_oauth",
                "direct_reddit_post": True,
            })
        payload = {
            "posts": posts,
            "mode": "Reddit OAuth API",
            "communities": ["r/factcheck", "r/india", "r/worldnews"],
            "warnings": [],
            "refreshed_at": datetime.now(UTC).isoformat(),
        }
        with (
            patch("backend.app.main.fetch_reddit_posts", new=AsyncMock(return_value=payload)) as fetcher,
            TestClient(main.app) as client,
        ):
            response = client.get("/api/v1/reddit/posts?group=India&limit=1&refresh=true")
            invalid = client.get("/api/v1/reddit/posts?group=Unknown")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([item["group"] for item in response.json()["posts"]], ["India"])
        self.assertEqual(invalid.status_code, 422)
        fetcher.assert_awaited_once()

    def test_frontend_exposes_feed_and_user_triggered_verify(self) -> None:
        root = Path(__file__).resolve().parents[2]
        html = (root / "index.html").read_text(encoding="utf-8")
        script = (root / "app.js").read_text(encoding="utf-8")
        self.assertIn('data-nav="reddit"', html)
        self.assertIn("function renderReddit()", script)
        self.assertIn("COMPARE WITH FACT-CHECK SOURCES", script)
        self.assertIn("No comparison ran when this post was fetched or opened", script)
        self.assertIn("NEWS-TO-FACT-CHECK COMPARISON", script)
        self.assertIn("Comparison With Fact-Checking Sources", script)
        self.assertIn("Direct Reddit permalink could not be recovered", script)


if __name__ == "__main__":
    unittest.main()
