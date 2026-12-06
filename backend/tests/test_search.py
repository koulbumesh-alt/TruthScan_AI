from __future__ import annotations

import tempfile
import unittest
import warnings
from datetime import UTC, datetime, timedelta
from pathlib import Path

from backend.app.config import settings
from backend.app.database import NewsRepository, _search_terms
from backend.app.service import NewsService, _is_recent_search_news

warnings.filterwarnings("ignore", category=ResourceWarning, message="unclosed database.*")


class SearchRegressionTests(unittest.TestCase):
    def test_natural_language_and_punctuation_produce_useful_terms(self) -> None:
        self.assertEqual(
            _search_terms('What is the latest news about “Pathankot?”'),
            ["pathankot"],
        )

    def test_exact_older_story_is_not_crowded_out_by_generic_recent_items(self) -> None:
        warnings.simplefilter("ignore", ResourceWarning)
        with tempfile.TemporaryDirectory() as directory:
            repository = NewsRepository(Path(directory) / "search.db")
            now = datetime.now(UTC)
            rows = []
            for index in range(320):
                rows.append(
                    {
                        "id": f"generic-{index}",
                        "headline": f"Indian daily bulletin number {index}",
                        "description": "Current reporting from an Indian publisher.",
                        "source": "Example News",
                        "provider": "publisher_rss",
                        "url": f"https://example.com/generic-{index}",
                        "category": "India",
                        "published_at": (now - timedelta(minutes=index)).isoformat(),
                        "fetched_at": now.isoformat(),
                        "is_trending": False,
                    }
                )
            rows.append(
                {
                    "id": "sridevi-result",
                    "headline": "Famous Bollywood actress Sridevi died from drowning",
                    "description": "A report about actress Sri Devi and her death.",
                    "source": "Example Archive",
                    "provider": "publisher_rss",
                    "url": "https://example.com/sridevi-result",
                    "category": "Entertainment",
                    "published_at": (now - timedelta(days=365)).isoformat(),
                    "fetched_at": now.isoformat(),
                    "is_trending": False,
                }
            )
            repository.upsert_many(rows)
            results = repository.search(
                query="indian famous actress sri devi died or not",
                sort="newest",
                limit=10,
            )
            self.assertIn("sridevi-result", [item["id"] for item in results])
            current_results = repository.search(
                query="indian famous actress sri devi died or not",
                sort="newest",
                limit=20,
                published_after=(now - timedelta(days=30)).isoformat(),
            )
            self.assertNotIn("sridevi-result", [item["id"] for item in current_results])

    def test_search_news_window_excludes_old_or_undated_articles(self) -> None:
        now = datetime.now(UTC)
        self.assertTrue(_is_recent_search_news((now - timedelta(days=2)).isoformat()))
        self.assertFalse(_is_recent_search_news((now - timedelta(days=31)).isoformat()))
        self.assertFalse(_is_recent_search_news(None))

    def test_only_close_results_receive_best_label(self) -> None:
        service = NewsService(repository=None, settings=settings)  # type: ignore[arg-type]
        now = datetime.now(UTC).isoformat()
        articles = [
            {
                "id": "close",
                "headline": "Government increases onion procurement rate",
                "description": "The latest onion rate paid to farmers.",
                "source": "Publisher A",
                "published_at": now,
                "is_trending": False,
            },
            {
                "id": "loose",
                "headline": "Central bank changes interest rate",
                "description": "A monetary policy report.",
                "source": "Publisher B",
                "published_at": now,
                "is_trending": False,
            },
        ]
        ranked = service._rank_search("rate of onion", articles, "relevant")
        labels = {item["id"]: item["match_type"] for item in ranked}
        self.assertEqual(labels["close"], "best")
        self.assertEqual(labels["loose"], "related")


if __name__ == "__main__":
    unittest.main()
