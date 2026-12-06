from __future__ import annotations

import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from backend.app import social


class MetaPublicFallbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_yt_dlp_fallback_extracts_public_meta_video(self) -> None:
        captured: dict = {}

        class FakeYoutubeDL:
            def __init__(self, options):
                captured.update(options)

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def extract_info(self, url, download=False):
                self.url = url
                self.download = download
                return {
                    "description": "A public Reel says a bridge reopened today.",
                    "title": "Bridge update",
                    "uploader": "Public account",
                    "upload_date": "20260930",
                    "thumbnail": "https://cdn.example/thumb.jpg",
                    "url": "https://cdn.example/video.mp4?signature=short-lived",
                    "vcodec": "h264",
                    "ext": "mp4",
                }

        with patch.object(
            social, "yt_dlp", SimpleNamespace(YoutubeDL=FakeYoutubeDL)
        ):
            result = await social._meta_public_fallback(
                "https://www.instagram.com/reel/example/", "Instagram"
            )

        self.assertEqual(captured["format"], "best[ext=mp4]/best")
        self.assertTrue(captured["quiet"])
        self.assertTrue(captured["no_warnings"])
        self.assertTrue(captured["skip_download"])
        self.assertEqual(result["title"], "A public Reel says a bridge reopened today.")
        self.assertEqual(result["author"], "Public account")
        self.assertEqual(result["published_at"], "2026-09-30")
        self.assertEqual(
            result["_direct_video_url"],
            "https://cdn.example/video.mp4?signature=short-lived",
        )

    async def test_top_level_mp4_without_vcodec_is_still_a_video(self) -> None:
        class FakeYoutubeDL:
            def __init__(self, _options):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def extract_info(self, _url, download=False):
                self.download = download
                return {
                    "description": "A public Facebook Reel makes a test claim.",
                    "title": "Public Reel",
                    "uploader": "Public page",
                    "video_ext": "mp4",
                    "vcodec": None,
                    "url": "https://video.xx.fbcdn.net/top-level.mp4?token=expiring",
                    "http_headers": {
                        "User-Agent": "yt-dlp browser agent",
                        "Referer": "https://www.facebook.com/",
                    },
                }

        with patch.object(
            social, "yt_dlp", SimpleNamespace(YoutubeDL=FakeYoutubeDL)
        ):
            result = await social._meta_public_fallback(
                "https://www.facebook.com/reel/2240901683339550", "Facebook"
            )

        self.assertEqual(
            result["_direct_video_url"],
            "https://video.xx.fbcdn.net/top-level.mp4?token=expiring",
        )
        self.assertEqual(
            result["_direct_video_headers"]["Referer"],
            "https://www.facebook.com/",
        )

    async def test_video_format_is_used_when_top_level_has_no_stream(self) -> None:
        class FakeYoutubeDL:
            def __init__(self, _options):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def extract_info(self, _url, download=False):
                self.download = download
                return {
                    "description": "A Reel with a format-level media URL.",
                    "formats": [
                        {
                            "format_id": "sd",
                            "ext": "mp4",
                            "vcodec": None,
                            "acodec": "aac",
                            "url": "https://video.xx.fbcdn.net/format.mp4",
                            "http_headers": {"Referer": "https://www.facebook.com/"},
                        },
                        {
                            "format_id": "hd",
                            "ext": "mp4",
                            "video_ext": "mp4",
                            "vcodec": None,
                            "acodec": None,
                            "url": "https://video.xx.fbcdn.net/large-hd.mp4",
                        },
                    ],
                }

        with patch.object(
            social, "yt_dlp", SimpleNamespace(YoutubeDL=FakeYoutubeDL)
        ):
            result = await social._meta_public_fallback(
                "https://www.facebook.com/reel/2240901683339550", "Facebook"
            )

        self.assertEqual(
            result["_direct_video_url"],
            "https://video.xx.fbcdn.net/format.mp4",
        )
        self.assertEqual(
            result["_direct_video_headers"]["Referer"],
            "https://www.facebook.com/",
        )

    async def test_missing_meta_token_uses_public_fallback(self) -> None:
        fallback = social._result(
            "Facebook",
            "https://www.facebook.com/reel/1234567890",
            "Public video caption",
            "Public page",
            None,
            "2026-09-30",
            "test fallback",
        )
        with patch.object(
            social, "_meta_public_fallback", AsyncMock(return_value=fallback)
        ) as public_fallback:
            result = await social.resolve_social_url(
                "https://www.facebook.com/reel/1234567890",
                youtube_api_key="",
                gemini_api_key="",
                gemini_model="gemini-test",
                x_bearer_token="",
                meta_access_token="",
                meta_graph_version="v24.0",
                meta_instagram_account_id="",
                timeout=10,
            )
        public_fallback.assert_awaited_once()
        self.assertEqual(result["title"], "Public video caption")

    async def test_graph_failure_falls_back_to_public_extractor(self) -> None:
        fallback = social._result(
            "Instagram",
            "https://www.instagram.com/reel/example/",
            "Fallback caption",
            "Public creator",
            None,
            "2026-09-30",
            "test fallback",
        )
        with (
            patch.object(
                social,
                "_instagram_graph",
                AsyncMock(
                    side_effect=social.SocialContentUnavailableError("not authorized")
                ),
            ) as graph,
            patch.object(
                social, "_meta_public_fallback", AsyncMock(return_value=fallback)
            ) as public_fallback,
        ):
            result = await social.resolve_social_url(
                "https://www.instagram.com/reel/example/",
                youtube_api_key="",
                gemini_api_key="",
                gemini_model="gemini-test",
                x_bearer_token="",
                meta_access_token="configured-token",
                meta_graph_version="v24.0",
                meta_instagram_account_id="authorized-account",
                timeout=10,
            )
        graph.assert_awaited_once()
        public_fallback.assert_awaited_once()
        self.assertIn("yt-dlp", result["official_api_note"])

    async def test_captionless_reel_uses_gemini_upload_and_removes_cdn_url(self) -> None:
        fallback = social._result(
            "Instagram",
            "https://www.instagram.com/reel/example/",
            "",
            "Public creator",
            None,
            "2026-09-30",
            "test fallback",
        )
        fallback["_direct_video_url"] = "https://cdn.example/reel.mp4"
        fallback["_direct_video_headers"] = {
            "User-Agent": "yt-dlp browser agent",
            "Referer": "https://www.instagram.com/",
        }
        analysis = {
            "audiovisual_content_analyzed": True,
            "content_analysis_provider": "Google Gemini video understanding (gemini-test)",
            "content_summary": "The speaker claims the bridge reopened.",
            "extracted_claims": ["The bridge reopened on 30 September."],
            "visible_text": ["Bridge open"],
            "content_analysis_notes": None,
            "content_analysis_error": None,
        }
        with (
            patch.object(
                social, "_meta_public_fallback", AsyncMock(return_value=fallback)
            ),
            patch.object(
                social,
                "_download_public_video",
                AsyncMock(return_value=(b"video-bytes", "video/mp4")),
            ) as download,
            patch.object(
                social,
                "_upload_gemini_video",
                AsyncMock(
                    return_value={
                        "name": "files/truthscan-test",
                        "uri": "https://generativelanguage.googleapis.com/v1beta/files/truthscan-test",
                        "mime_type": "video/mp4",
                    }
                ),
            ) as upload,
            patch.object(
                social, "_gemini_video_analysis", AsyncMock(return_value=analysis)
            ) as analyze,
            patch.object(
                social, "_delete_gemini_file", AsyncMock(return_value=None)
            ) as delete,
        ):
            result = await social.resolve_social_url(
                "https://www.instagram.com/reel/example/",
                youtube_api_key="",
                gemini_api_key="gemini-key",
                gemini_model="gemini-test",
                x_bearer_token="",
                meta_access_token="",
                meta_graph_version="v24.0",
                meta_instagram_account_id="",
                timeout=10,
            )

        download.assert_awaited_once_with(
            "https://cdn.example/reel.mp4",
            10,
            {
                "User-Agent": "yt-dlp browser agent",
                "Referer": "https://www.instagram.com/",
            },
        )
        upload.assert_awaited_once_with(b"video-bytes", "gemini-key", "video/mp4")
        self.assertEqual(analyze.await_args.args[0], "https://generativelanguage.googleapis.com/v1beta/files/truthscan-test")
        delete.assert_awaited_once_with("files/truthscan-test", "gemini-key")
        self.assertTrue(result["audiovisual_content_analyzed"])
        self.assertNotIn("_direct_video_url", result)
        self.assertNotIn("_direct_video_headers", result)

    async def test_short_caption_without_analysis_is_rejected(self) -> None:
        fallback = social._result(
            "Facebook",
            "https://www.facebook.com/reel/1234567890",
            "Hi",
            None,
            None,
            None,
            "test fallback",
        )
        with patch.object(
            social, "_meta_public_fallback", AsyncMock(return_value=fallback)
        ):
            with self.assertRaises(social.SocialContentUnavailableError):
                await social.resolve_social_url(
                    "https://www.facebook.com/reel/1234567890",
                    youtube_api_key="",
                    gemini_api_key="",
                    gemini_model="gemini-test",
                    x_bearer_token="",
                    meta_access_token="",
                    meta_graph_version="v24.0",
                    meta_instagram_account_id="",
                    timeout=10,
                )


class RedditPublicTests(unittest.IsolatedAsyncioTestCase):
    async def test_public_json_extracts_post_body_and_reddit_image(self) -> None:
        payload = [{
            "data": {
                "children": [{
                    "data": {
                        "title": "A circulating image makes a public claim",
                        "selftext": "Reddit post context for the claim.",
                        "author": "example_user",
                        "subreddit_name_prefixed": "r/factcheck",
                        "created_utc": 1790784000,
                        "thumbnail": "https://preview.redd.it/thumb.jpg",
                        "url_overridden_by_dest": "https://i.redd.it/claim-image.jpg",
                    }
                }]
            }
        }]

        class FakeResponse:
            url = "https://www.reddit.com/r/factcheck/comments/example/post.json"

            def raise_for_status(self):
                return None

            def json(self):
                return payload

        client = SimpleNamespace(get=AsyncMock(return_value=FakeResponse()))
        result = await social._reddit_json(
            client,
            "https://www.reddit.com/r/factcheck/comments/example/post/",
        )

        self.assertEqual(result["title"], "A circulating image makes a public claim")
        self.assertIn("u/example_user", result["author"])
        self.assertIn("r/factcheck", result["author"])
        self.assertEqual(result["official_api_provider"], "Reddit public JSON")
        self.assertEqual(result["_direct_image_url"], "https://i.redd.it/claim-image.jpg")
        self.assertEqual(result["content_media_kind"], "image")

    async def test_reddit_image_claims_feed_verification_and_internal_url_is_removed(self) -> None:
        reddit = social._result(
            "Reddit",
            "https://www.reddit.com/r/factcheck/comments/example/post/",
            "A circulating image makes a claim",
            "u/example_user · r/factcheck",
            None,
            "2026-09-30T00:00:00+00:00",
            "Reddit public JSON (official live post content)",
        )
        reddit.update({
            "official_api_access_used": True,
            "official_api_provider": "Reddit public JSON",
            "official_api_note": "Official public post content retrieved.",
            "_direct_image_url": "https://i.redd.it/claim-image.jpg",
            "content_media_kind": "image",
        })
        analysis = {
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
        with (
            patch.object(social, "_reddit", AsyncMock(return_value=reddit)),
            patch.object(
                social,
                "_download_public_image",
                AsyncMock(return_value=(b"image-bytes", "image/jpeg")),
            ) as download,
            patch.object(
                social,
                "_gemini_image_claim_analysis",
                AsyncMock(return_value=analysis),
            ) as analyze,
        ):
            result = await social.resolve_social_url(
                reddit["source_url"],
                youtube_api_key="",
                gemini_api_key="gemini-key",
                gemini_model="gemini-test",
                x_bearer_token="",
                meta_access_token="",
                meta_graph_version="v26.0",
                meta_instagram_account_id="",
                timeout=10,
            )

        download.assert_awaited_once_with("https://i.redd.it/claim-image.jpg", 10)
        analyze.assert_awaited_once_with(
            b"image-bytes", "image/jpeg", "gemini-key", "gemini-test"
        )
        self.assertTrue(result["visual_content_analyzed"])
        self.assertEqual(result["extracted_claims"][0], "The bridge reopened on 30 September.")
        self.assertNotIn("_direct_image_url", result)

    async def test_reddit_image_uses_local_ocr_when_cloud_analysis_is_unavailable(self) -> None:
        reddit = social._result(
            "Reddit",
            "https://i.redd.it/claim-image.jpg",
            "Image hosted on Reddit",
            None,
            None,
            None,
            "Direct Reddit-hosted public image",
        )
        reddit.update({
            "official_api_access_used": True,
            "official_api_provider": "Reddit media CDN",
            "official_api_note": "Direct public Reddit image.",
            "_direct_image_url": "https://i.redd.it/claim-image.jpg",
            "content_media_kind": "image",
        })
        with (
            patch.object(social, "_reddit", AsyncMock(return_value=reddit)),
            patch.object(
                social,
                "_download_public_image",
                AsyncMock(return_value=(b"image-bytes", "image/jpeg")),
            ),
            patch(
                "backend.app.verification.image_ocr",
                AsyncMock(
                    return_value=(
                        "The bridge reopened on 30 September.\nThe project cost ten million rupees.",
                        "Local PaddleOCR PP-OCRv5 multilingual mobile",
                    )
                ),
            ),
            patch(
                "backend.app.verification.claim_candidates",
                return_value=[
                    "The bridge reopened on 30 September.",
                    "The project cost ten million rupees.",
                ],
            ),
        ):
            result = await social.resolve_social_url(
                reddit["source_url"],
                youtube_api_key="",
                gemini_api_key="",
                gemini_model="gemini-test",
                x_bearer_token="",
                meta_access_token="",
                meta_graph_version="v26.0",
                meta_instagram_account_id="",
                timeout=10,
            )

        self.assertTrue(result["visual_content_analyzed"])
        self.assertEqual(len(result["extracted_claims"]), 2)
        self.assertIn("PaddleOCR", result["content_analysis_provider"])
        self.assertIsNone(result["content_analysis_error"])
        self.assertNotIn("_direct_image_url", result)


class UploadedVideoAnalysisTests(unittest.IsolatedAsyncioTestCase):
    async def test_uploaded_video_is_analyzed_and_temporary_file_is_deleted(self) -> None:
        analysis = {
            "audiovisual_content_analyzed": True,
            "content_analysis_provider": "Google Gemini video understanding (gemini-test)",
            "content_summary": "A speaker makes two claims.",
            "extracted_claims": ["The bridge reopened today."],
            "visible_text": ["BRIDGE OPEN"],
            "content_analysis_notes": None,
            "content_analysis_error": None,
        }
        with (
            patch.object(
                social,
                "_upload_gemini_video",
                AsyncMock(
                    return_value={
                        "name": "files/uploaded-test",
                        "uri": "https://generativelanguage.googleapis.com/v1beta/files/uploaded-test",
                        "mime_type": "video/mp4",
                    }
                ),
            ) as upload,
            patch.object(
                social, "_gemini_video_analysis", AsyncMock(return_value=analysis)
            ) as analyze,
            patch.object(
                social, "_delete_gemini_file", AsyncMock(return_value=None)
            ) as delete,
        ):
            result = await social.analyze_uploaded_video(
                b"video-bytes",
                "news clip.mp4",
                "video/mp4",
                "gemini-key",
                "gemini-test",
            )

        upload.assert_awaited_once_with(
            b"video-bytes",
            "gemini-key",
            "video/mp4",
            "truthscan-news-clip.mp4",
        )
        analyze.assert_awaited_once()
        delete.assert_awaited_once_with("files/uploaded-test", "gemini-key")
        self.assertEqual(result["extracted_claims"], ["The bridge reopened today."])

    async def test_oversized_uploaded_video_is_rejected_before_upload(self) -> None:
        with (
            patch.object(social, "PUBLIC_VIDEO_MAX_BYTES", 8),
            patch.object(social, "_upload_gemini_video", AsyncMock()) as upload,
        ):
            with self.assertRaises(social.VideoAnalysisUnavailableError):
                await social.analyze_uploaded_video(
                    b"x" * 9,
                    "large.mp4",
                    "video/mp4",
                    "gemini-key",
                    "gemini-test",
                )
        upload.assert_not_awaited()


class XPublicAccessTests(unittest.IsolatedAsyncioTestCase):
    async def test_missing_bearer_token_is_successful_official_public_access(self) -> None:
        public = social._result(
            "X",
            "https://x.com/example/status/123456789",
            "A public post makes a checkable claim.",
            "Public author",
            None,
            None,
            "X oEmbed (official live public post)",
        )
        public.update({
            "official_api_access_used": True,
            "official_api_provider": "X oEmbed",
            "official_api_note": "X supplied this public post through its official oEmbed service. No developer bearer token was required for the public text.",
        })
        with (
            patch.object(social, "_x_oembed", AsyncMock(return_value=public)),
            patch.object(
                social,
                "_meta_public_fallback",
                AsyncMock(
                    side_effect=social.SocialContentUnavailableError("no public media")
                ),
            ),
        ):
            result = await social._x(
                SimpleNamespace(),
                "https://x.com/example/status/123456789",
                "",
            )

        self.assertTrue(result["official_api_access_used"])
        self.assertEqual(result["official_api_provider"], "X oEmbed")
        self.assertNotIn("X_BEARER_TOKEN", result["official_api_note"])

    async def test_public_x_video_is_enriched_without_a_bearer_token(self) -> None:
        public = social._result(
            "X",
            "https://x.com/example/status/123456789",
            "A public video post. pic.twitter.com/example",
            "Public author",
            None,
            None,
            "X oEmbed (official live public post)",
        )
        public.update({
            "official_api_access_used": True,
            "official_api_provider": "X oEmbed",
            "official_api_note": "Official public post text retrieved.",
        })
        media = social._result(
            "X",
            public["source_url"],
            "A public video post.",
            "Public author",
            None,
            None,
            "yt-dlp public X extraction",
        )
        media["_direct_video_url"] = "https://video.twimg.com/public-video.mp4"
        media["_direct_video_headers"] = {"Referer": "https://x.com/"}
        with (
            patch.object(social, "_x_oembed", AsyncMock(return_value=public)),
            patch.object(
                social, "_meta_public_fallback", AsyncMock(return_value=media)
            ),
        ):
            result = await social._x(
                SimpleNamespace(),
                public["source_url"],
                "",
            )

        self.assertEqual(
            result["_direct_video_url"],
            "https://video.twimg.com/public-video.mp4",
        )
        self.assertIn("public media extraction", result["resolver"])
        self.assertTrue(result["official_api_access_used"])


class VideoAnalysisParsingTests(unittest.TestCase):
    def test_context_notes_are_preserved(self) -> None:
        parsed = social._parsed_video_analysis(
            '{"summary":"A speaker makes a claim.","claims":["The road reopened."],"visible_text":[],"context_notes":"Audio is clipped."}',
            "gemini-test",
        )
        self.assertEqual(parsed["content_analysis_notes"], "Audio is clipped.")

    def test_object_shaped_claims_are_normalized_to_searchable_text(self) -> None:
        parsed = social._parsed_video_analysis(
            '{"summary":"A ceremony is shown.","claims":[{"claim":"The sports festival opened in 2026.","evidence_frame_indices":["00:19"]}],"visible_text":[{"text":"SPORTS FESTIVAL 2026","timestamp":"00:20"}],"context_notes":""}',
            "gemini-test",
        )
        self.assertEqual(
            parsed["extracted_claims"],
            ["The sports festival opened in 2026."],
        )
        self.assertEqual(parsed["visible_text"], ["SPORTS FESTIVAL 2026"])

    def test_requirement_includes_yt_dlp(self) -> None:
        requirements = (
            Path(__file__).resolve().parents[1] / "requirements.txt"
        ).read_text(encoding="utf-8")
        self.assertIn("yt-dlp>=2025.1.0", requirements)


if __name__ == "__main__":
    unittest.main()
