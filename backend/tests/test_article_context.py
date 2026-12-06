from __future__ import annotations

import json
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from backend.app.article_context import (
    ArticlePageParser,
    _article_jsonld,
    _body_paragraphs,
    _select_paragraphs,
)
from backend.app.main import app


class ArticleContextTests(unittest.TestCase):
    def test_extracts_only_page_article_information(self) -> None:
        structured = {
            "@context": "https://schema.org",
            "@type": "NewsArticle",
            "headline": "Publisher headline",
            "author": {"@type": "Person", "name": "Named Author"},
            "articleBody": (
                "The publisher supplied the first detailed sentence about the reported event. "
                "It supplied a second sentence with additional context for its readers.\n\n"
                "The same publisher supplied another paragraph explaining the current situation."
            ),
        }
        markup = (
            "<html><head><script type='application/ld+json'>"
            + json.dumps(structured)
            + "</script></head><body><article><p>"
            + "A readable paragraph from the same article page provides further publisher context."
            + "</p></article></body></html>"
        )
        parser = ArticlePageParser()
        parser.feed(markup)
        article = _article_jsonld(parser.jsonld_parts)
        paragraphs = _select_paragraphs(
            [*_body_paragraphs(article["articleBody"]), *parser.article_paragraphs]
        )
        self.assertEqual(article["headline"], "Publisher headline")
        self.assertGreaterEqual(len(paragraphs), 2)
        self.assertTrue(all(len(paragraph) >= 50 for paragraph in paragraphs))

    def test_context_deduplicates_repeated_page_paragraphs(self) -> None:
        text = "The selected publisher provides this sufficiently detailed paragraph about its report."
        self.assertEqual(_select_paragraphs([text, text, text]), [text])

    def test_feed_fallback_always_returns_readable_paragraphs(self) -> None:
        row = {
            "id": "fallback-article",
            "headline": "Publisher headline about a reported event",
            "description": "The publisher feed supplies a short summary of the reported event.",
            "source": "Example Publisher",
            "provider": "publisher_rss",
            "author": "Named Reporter",
            "url": "https://example.com/news/fallback-article",
            "category": "India",
            "published_at": "2026-09-30T08:00:00+00:00",
        }
        with (
            patch("backend.app.main.repository.get", return_value=row),
            patch("backend.app.main.fetch_source_context", new=AsyncMock(return_value={})),
            TestClient(app) as client,
        ):
            response = client.get("/api/v1/news/fallback-article/context")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["source"], "Example Publisher")
        self.assertEqual(payload["retrieval"], "feed_summary")
        self.assertGreaterEqual(len(payload["paragraphs"]), 2)
        self.assertIn("at least one readable summary paragraph", payload["note"])


if __name__ == "__main__":
    unittest.main()
