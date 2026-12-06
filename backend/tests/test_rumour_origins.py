from __future__ import annotations

import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from backend.app import main
from backend.app.database import NewsRepository
from backend.app.rumour_origins import extract_rumour_origins


class RumourOriginExtractorTests(unittest.TestCase):
    def test_extracts_claim_cited_posts_and_earliest_timestamped_copy(self) -> None:
        markup = """
        <html><head><script type="application/ld+json">
        {
          "@context":"https://schema.org",
          "@type":"ClaimReview",
          "claimReviewed":"A video claims that a bridge collapsed during yesterday's storm.",
          "itemReviewed":{"@type":"CreativeWork","appearance":[
            {"@type":"SocialMediaPosting","url":"https://x.com/example/status/1890000000000000000","headline":"Viral bridge video","datePublished":"2025-02-13T10:00:00Z"}
          ]}
        }
        </script></head><body>
          <article>
            <p>The viral claim was also shared in this public post:
              <a href="https://www.instagram.com/reel/ABC123/?utm_source=share">Instagram reel</a>
            </p>
            <blockquote><time datetime="2025-02-12T08:30:00Z"></time>
              An earlier public copy of the viral video
              <a href="https://x.com/earlier/status/1889000000000000000">February 12 post</a>
            </blockquote>
            <p><a href="https://factcheck.example/about">About us</a></p>
          </article>
        </body></html>
        """
        with patch("backend.app.rumour_origins._safe_public_url", return_value=True):
            result = extract_rumour_origins(
                markup,
                "https://factcheck.example/review/bridge-video",
                "Fact check: bridge video",
            )

        self.assertEqual(result["claim_basis"], "structured_claim_review")
        self.assertIn("bridge collapsed", result["claim_text"])
        self.assertEqual(len(result["cited_sources"]), 3)
        self.assertEqual(
            {source["platform"] for source in result["cited_sources"]},
            {"X", "Instagram"},
        )
        self.assertEqual(
            result["earliest_public_copy"]["url"],
            "https://x.com/earlier/status/1889000000000000000",
        )
        self.assertEqual(
            result["earliest_public_copy"]["published_at"],
            "2025-02-12T08:30:00+00:00",
        )

    def test_explicit_claim_text_outranks_unrelated_viral_story_links(self) -> None:
        markup = """
        <html><body><article>
          <li>Fake tanker explosion video circulates in another country</li>
          <p>A video is being widely shared online. Claim: A monkey danced inside the Ayodhya Ram temple while priests sang a bhajan. Fact: The clip contains AI-generated visual distortions and was not a real recording.</p>
        </article></body></html>
        """
        with patch("backend.app.rumour_origins._safe_public_url", return_value=True):
            result = extract_rumour_origins(
                markup,
                "https://factcheck.example/review/monkey-video",
                "This video of a monkey dancing at the Ayodhya Ram temple is AI-generated",
            )
        self.assertEqual(result["claim_basis"], "fact_checker_claim_text")
        self.assertIn("monkey danced inside", result["claim_text"])
        self.assertNotIn("tanker explosion", result["claim_text"])

    def test_does_not_invent_an_origin_when_no_public_post_is_cited(self) -> None:
        markup = """
        <html><body><article>
          <p>Claim: A message says a new government payment has been announced.</p>
          <p>The review found no official announcement.</p>
          <p><a href="https://factcheck.example/privacy">Privacy policy</a></p>
        </article></body></html>
        """
        with patch("backend.app.rumour_origins._safe_public_url", return_value=True):
            result = extract_rumour_origins(
                markup,
                "https://factcheck.example/review/payment-message",
                "Fact check: payment message",
            )
        self.assertEqual(result["claim_basis"], "fact_checker_claim_text")
        self.assertEqual(result["cited_sources"], [])
        self.assertIsNone(result["earliest_public_copy"])


class RumourOriginRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.repository = NewsRepository(Path(self.directory.name) / "origins-test.db")
        now = datetime.now(UTC).isoformat()
        self.repository.upsert_many([
            {
                "id": "review-1",
                "headline": "False bridge video circulates online",
                "description": "A fact-check review.",
                "source": "Example Fact Check",
                "provider": "publisher_rss",
                "url": "https://factcheck.example/review/bridge-video",
                "category": "Fact Check",
                "published_at": now,
                "fetched_at": now,
                "raw": {},
            }
        ])
        self.repository_patch = patch.object(main, "repository", self.repository)
        self.repository_patch.start()
        main.rumour_origin_cache.clear()
        self.client = TestClient(main.app)

    def tearDown(self) -> None:
        self.client.close()
        self.repository_patch.stop()
        main.rumour_origin_cache.clear()
        self.directory.cleanup()

    def test_route_returns_cited_and_earliest_sources_with_scope_note(self) -> None:
        traced = {
            "claim_text": "A bridge collapsed during the storm.",
            "claim_basis": "structured_claim_review",
            "cited_sources": [{
                "url": "https://x.com/example/status/1890000000000000000",
                "platform": "X",
                "source_kind": "social_post",
                "account": "@example",
                "title": "Viral bridge video",
                "citation_context": "The fact-check cited this viral post.",
                "published_at": "2025-02-13T10:00:00Z",
                "timestamp_basis": "fact_check_embed",
                "relationship": "fact_checker_cited",
            }],
            "earliest_public_copy": {
                "url": "https://x.com/example/status/1890000000000000000",
                "platform": "X",
                "source_kind": "social_post",
                "account": "@example",
                "title": "Viral bridge video",
                "citation_context": "The fact-check cited this viral post.",
                "published_at": "2025-02-13T10:00:00Z",
                "timestamp_basis": "fact_check_embed",
                "relationship": "fact_checker_cited",
            },
            "resolved_review_url": "https://factcheck.example/review/bridge-video",
        }
        with patch.object(main, "fetch_rumour_origins", AsyncMock(return_value=traced)):
            response = self.client.get("/api/v1/rumours/review-1/origins")
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload["status"], "sources_found")
        self.assertEqual(payload["cited_sources"][0]["platform"], "X")
        self.assertEqual(payload["earliest_public_copy"]["account"], "@example")
        self.assertIn("not proof of the first uploader", payload["note"])


class RumourOriginInterfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        project_dir = Path(__file__).resolve().parents[2]
        cls.javascript = (project_dir / "app.js").read_text(encoding="utf-8")
        cls.styles = (project_dir / "styles.css").read_text(encoding="utf-8")
        cls.verification = (project_dir / "backend" / "app" / "verification.py").read_text(encoding="utf-8")
        cls.models = (project_dir / "backend" / "app" / "models.py").read_text(encoding="utf-8")

    def test_rumour_cards_keep_reviews_and_add_public_source_trace(self) -> None:
        for text in (
            "TRACE PUBLIC SOURCE",
            "CIRCULATING CLAIM",
            "EARLIEST PUBLIC COPY TRUTHSCAN COULD TIMESTAMP",
            "ORIGIN NOT PUBLICLY TRACEABLE",
            "/api/v1/rumours/${encodeURIComponent(id)}/origins",
            "⚖ READ FACT CHECK",
            "function verifyRumourReview(",
            "VIEW IN-APP REVIEW EVIDENCE",
        ):
            with self.subTest(text=text):
                self.assertIn(text, self.javascript)

    def test_source_trace_has_professional_responsive_styles(self) -> None:
        for selector in (
            ".circulation-trace",
            ".circulation-source",
            ".circulation-disclosure",
            ".article-circulation-section",
            ".source-record-head",
            ".source-link-actions",
        ):
            with self.subTest(selector=selector):
                self.assertIn(selector, self.styles)

    def test_rumour_publisher_and_source_links_have_functional_routes(self) -> None:
        for text in (
            "function openRumourSource(",
            "case 'rumour-source'",
            "function renderRumourSource(",
            "OPEN PUBLIC SOURCE ↗",
            "rumour-publisher-link",
            "target=\"_blank\" rel=\"noopener noreferrer\"",
            "trace.review_url",
        ):
            with self.subTest(text=text):
                self.assertIn(text, self.javascript)

    def test_profile_settings_offer_two_persisted_news_themes(self) -> None:
        for text in (
            "truthscan_theme",
            "AVAILABLE_THEMES = ['newsprint','midnight']",
            "function setTheme(theme)",
            "PROFILE SETTINGS",
            "Reading appearance",
            "Newsprint",
            "Midnight Desk",
        ):
            with self.subTest(text=text):
                self.assertIn(text, self.javascript)
        for selector in (
            ".profile-settings",
            ".theme-options",
            ".theme-option",
            'html[data-theme="midnight"]',
        ):
            with self.subTest(selector=selector):
                self.assertIn(selector, self.styles)

    def test_ordinary_news_does_not_display_rumour_threshold_ui(self) -> None:
        for text in (
            "NEWS · NAMED PUBLISHER",
            "SOURCE-BASED NEWS REPORT",
            "const isNewsReport=evidenceMode==='news_reporting'",
            "negativeCount>0",
            "Reporting Summary",
        ):
            with self.subTest(text=text):
                self.assertIn(text, self.javascript)
        self.assertNotIn("EXTERNAL EVIDENCE AGGREGATION", self.javascript)
        self.assertIn(".feed-verdict.feed-news", self.styles)

    def test_backend_distinguishes_news_reporting_from_claim_review(self) -> None:
        for text in (
            'if source_count > 0 and not fact_checks and not seed_is_fact_check',
            '"evidence_mode": evidence_mode',
            '"SOURCE-BASED NEWS REPORTING"',
            '"ATTRIBUTED FACT-CHECK EVIDENCE"',
            'verdict = "NEWS REPORTED BY NAMED PUBLISHERS"',
            'if negative_reviews:',
        ):
            with self.subTest(text=text):
                self.assertIn(text, self.verification)
        self.assertIn('evidence_mode: Literal["news_reporting", "claim_review"]', self.models)


if __name__ == "__main__":
    unittest.main()
