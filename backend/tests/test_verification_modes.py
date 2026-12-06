from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from backend.app.verification import VerificationService


class _FakeNewsService:
    def __init__(self, rows: list[dict]) -> None:
        self.rows = rows
        self.settings = SimpleNamespace(
            google_fact_check_api_key=None,
            request_timeout_seconds=2,
            youtube_api_key="",
            gemini_api_key="",
            gemini_model="gemini-test",
            x_bearer_token="",
            meta_access_token="",
            meta_graph_version="v24.0",
            meta_instagram_account_id="",
        )

    async def list_articles(self, **_kwargs):
        return self.rows, {}

    @staticmethod
    def _score_article(_query: str, _article: dict) -> float:
        return 60.0


class VerificationModeTests(unittest.IsolatedAsyncioTestCase):
    async def test_named_news_uses_news_reporting_without_negative_threshold(self) -> None:
        rows = [{
            "id": "news-1",
            "headline": "Space agency launches a new weather satellite",
            "description": "The satellite entered orbit after launch.",
            "source": "BBC News",
            "provider": "publisher_rss",
            "author": "Newsroom",
            "url": "https://example.com/weather-satellite",
            "image_url": None,
            "category": "Science",
            "published_at": None,
            "fetched_at": "2026-12-06T00:00:00Z",
            "is_trending": False,
            "relevance_score": 75.0,
            "match_type": "best",
            "recognized_publisher": True,
        }]
        service = VerificationService(_FakeNewsService(rows))
        with patch(
            "backend.app.verification.search_fact_checks",
            AsyncMock(return_value=([], [])),
        ):
            result = await service.verify(
                "Space agency launches a new weather satellite",
                input_type="text",
            )

        self.assertEqual(result["evidence_mode"], "news_reporting")
        self.assertEqual(result["assessment_basis"], "SOURCE-BASED NEWS REPORTING")
        self.assertIsNone(result["matching_negative_fact_checker_count"])
        self.assertIsNone(result["minimum_named_fact_checkers"])
        self.assertFalse(any(signal["title"] == "Published fact checks" for signal in result["signals"]))
        self.assertFalse(any("five" in item.casefold() for item in result["important_information"]))

    async def test_selected_rumour_review_remains_claim_review_without_invented_negative_finding(self) -> None:
        seed = {
            "id": "review-seed",
            "headline": "Publisher checks a circulating video claim",
            "description": "An attributed fact-check review.",
            "source": "Example Fact Check",
            "provider": "publisher_rss",
            "author": "Fact-check desk",
            "url": "https://factcheck.example/review/video-claim",
            "image_url": None,
            "category": "Fact Check",
            "published_at": "2026-12-06T00:00:00Z",
            "fetched_at": "2026-12-06T01:00:00Z",
            "is_trending": False,
            "relevance_score": 100.0,
            "match_type": "best",
            "recognized_publisher": False,
        }
        service = VerificationService(_FakeNewsService([]))
        with patch(
            "backend.app.verification.search_fact_checks",
            AsyncMock(return_value=([], [])),
        ):
            result = await service.verify(
                seed["headline"], input_type="article", seed_article=seed
            )

        self.assertEqual(result["evidence_mode"], "claim_review")
        self.assertEqual(len(result["fact_checks"]), 1)
        self.assertEqual(result["fact_checks"][0]["publisher"], "Example Fact Check")
        self.assertEqual(result["matching_negative_fact_checker_count"], 0)
        self.assertIn("finding not explicit", result["fact_checks"][0]["rating"])
        self.assertFalse(any("at least 5" in item for item in result["important_information"]))

    async def test_review_without_negative_rating_does_not_show_zero_of_five_policy(self) -> None:
        review = {
            "publisher": "Example Fact Check",
            "site": "factcheck.example",
            "rating": "Review available",
            "title": "Review of the circulating claim",
            "url": "https://factcheck.example/review/claim",
            "review_date": None,
            "claim_text": "A circulating claim",
            "claimant": None,
            "language_code": "en",
            "structured": False,
        }
        service = VerificationService(_FakeNewsService([]))
        with patch(
            "backend.app.verification.search_fact_checks",
            AsyncMock(return_value=([review], [])),
        ):
            result = await service.verify("A circulating claim", input_type="text")

        self.assertEqual(result["evidence_mode"], "claim_review")
        self.assertEqual(result["matching_negative_fact_checker_count"], 0)
        self.assertFalse(any("at least 5" in item for item in result["important_information"]))
        self.assertTrue(any(signal["title"] == "Published fact checks" for signal in result["signals"]))

    async def test_social_no_verdict_explains_successful_video_extraction(self) -> None:
        social_context = {
            "platform": "Facebook",
            "source_url": "https://www.facebook.com/reel/2240901683339550",
            "title": "Bridge update",
            "author": "Public page",
            "description": None,
            "published_at": "2026-09-30",
            "resolver": "yt-dlp public Facebook extraction",
            "thumbnail_url": None,
            "retrieved_at": "2026-09-30T00:00:00+00:00",
            "official_api_access_used": False,
            "official_api_provider": None,
            "official_api_note": "Public extraction used.",
            "audiovisual_content_analyzed": True,
            "content_analysis_provider": "Google Gemini video understanding (gemini-test)",
            "content_summary": "The speaker discusses a bridge reopening.",
            "extracted_claims": ["The bridge reopened on 30 September."],
            "visible_text": ["BRIDGE OPEN"],
            "content_analysis_notes": None,
            "content_analysis_error": None,
        }
        service = VerificationService(_FakeNewsService([]))
        with (
            patch(
                "backend.app.verification.resolve_social_url",
                AsyncMock(return_value=social_context),
            ),
            patch(
                "backend.app.verification.search_fact_checks",
                AsyncMock(return_value=([], [])),
            ),
        ):
            result = await service.verify(
                social_context["source_url"], input_type="text"
            )

        self.assertEqual(result["input_type"], "social")
        self.assertEqual(result["verdict"], "NO VERDICT — INSUFFICIENT EVIDENCE")
        self.assertEqual(result["query"], "The bridge reopened on 30 September.")
        self.assertIn("analyzed the public Facebook video's audio and frames", result["summary"])
        self.assertIn("limitation is the available external evidence", result["real_context"])
        self.assertTrue(
            any("For this Facebook link" in item for item in result["important_information"])
        )

    async def test_reddit_image_claim_is_searched_and_explained(self) -> None:
        social_context = {
            "platform": "Reddit",
            "source_url": "https://www.reddit.com/r/factcheck/comments/example/post/",
            "title": "A circulating image makes a claim",
            "author": "u/example_user · r/factcheck",
            "description": None,
            "published_at": "2026-09-30T00:00:00+00:00",
            "resolver": "Reddit public JSON",
            "thumbnail_url": None,
            "retrieved_at": "2026-09-30T00:00:00+00:00",
            "official_api_access_used": True,
            "official_api_provider": "Reddit public JSON",
            "official_api_note": "Official public post content retrieved.",
            "audiovisual_content_analyzed": False,
            "visual_content_analyzed": True,
            "content_media_kind": "image",
            "content_analysis_provider": "Google Gemini image understanding (gemini-test)",
            "content_summary": "The image says the bridge reopened.",
            "extracted_claims": ["The bridge reopened on 30 September."],
            "visible_text": ["BRIDGE OPEN"],
            "content_analysis_notes": None,
            "content_analysis_error": None,
        }
        service = VerificationService(_FakeNewsService([]))
        with (
            patch(
                "backend.app.verification.resolve_social_url",
                AsyncMock(return_value=social_context),
            ),
            patch(
                "backend.app.verification.search_fact_checks",
                AsyncMock(return_value=([], [])),
            ),
        ):
            result = await service.verify(
                social_context["source_url"], input_type="text"
            )

        self.assertEqual(result["input_type"], "social")
        self.assertEqual(result["query"], "The bridge reopened on 30 September.")
        self.assertIn("public Reddit image and its visible text", result["summary"])
        self.assertTrue(
            any("attached-image" in item for item in result["checks_performed"])
        )

    async def test_uploaded_video_checks_main_claim_and_preserves_followups(self) -> None:
        claims = [
            "The bridge reopened on 30 September.",
            "The repair project cost ten million rupees.",
        ]
        media_context = {
            "kind": "uploaded_video",
            "filename": "bridge.mp4",
            "mime_type": "video/mp4",
            "audiovisual_content_analyzed": True,
            "content_analysis_provider": "Google Gemini video understanding (gemini-test)",
            "content_summary": "A speaker discusses a bridge project.",
            "extracted_claims": claims,
            "visible_text": ["BRIDGE OPEN"],
            "content_analysis_notes": None,
        }
        service = VerificationService(_FakeNewsService([]))
        with patch(
            "backend.app.verification.search_fact_checks",
            AsyncMock(return_value=([], [])),
        ):
            result = await service.verify(
                claims[0],
                input_type="video",
                extracted_text="\n".join(claims),
                extraction_method="Gemini video understanding",
                candidate_claims=claims,
                media_context=media_context,
            )

        self.assertEqual(result["input_type"], "video")
        self.assertEqual(result["query"], claims[0])
        self.assertEqual(result["extracted_claims"], claims)
        self.assertEqual(result["media_context"]["filename"], "bridge.mp4")
        self.assertIn("uploaded video's audio and frames", result["summary"])

    async def test_image_no_verdict_explains_ocr_succeeded(self) -> None:
        service = VerificationService(_FakeNewsService([]))
        with patch(
            "backend.app.verification.search_fact_checks",
            AsyncMock(return_value=([], [])),
        ):
            result = await service.verify(
                "Bridge reopened after safety inspection",
                input_type="image",
                extracted_text="Bridge reopened after safety inspection",
                extraction_method="Local PaddleOCR PP-OCRv5 multilingual mobile",
            )

        self.assertEqual(result["verdict"], "NO VERDICT — INSUFFICIENT EVIDENCE")
        self.assertIn("read the screenshot", result["summary"])
        self.assertIn("OCR completed successfully", result["real_context"])


if __name__ == "__main__":
    unittest.main()
