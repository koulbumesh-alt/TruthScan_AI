from __future__ import annotations

import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import AsyncMock, patch

from PIL import Image

from backend.app import verification


PROJECT_DIR = Path(__file__).resolve().parents[2]


def sample_image_bytes() -> bytes:
    image = Image.new("RGB", (640, 240), "white")
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


class HybridOCRTests(unittest.IsolatedAsyncioTestCase):
    async def test_strong_local_paddle_result_does_not_send_image_to_gemini(self) -> None:
        local = {
            "text": "Government publishes the new transport timetable",
            "method": "Local PaddleOCR PP-OCRv5 multilingual mobile (96% mean line confidence)",
            "confidence": 0.96,
            "weak": False,
            "engine": "paddle",
        }
        with (
            patch.object(verification, "_local_multilingual_ocr", return_value=local),
            patch.object(
                verification, "_gemini_image_ocr", AsyncMock()
            ) as cloud_ocr,
        ):
            text, method = await verification.image_ocr(
                sample_image_bytes(),
                "news.png",
                gemini_api_key="configured-key",
                gemini_model="gemini-test",
            )
        cloud_ocr.assert_not_awaited()
        self.assertEqual(text, local["text"])
        self.assertIn("PaddleOCR", method)

    async def test_weak_local_result_uses_multilingual_gemini_fallback(self) -> None:
        local = {
            "text": "blurry text",
            "method": "Local PaddleOCR PP-OCRv5 multilingual mobile (54% mean line confidence)",
            "confidence": 0.54,
            "weak": True,
            "engine": "paddle",
        }
        with (
            patch.object(verification, "_local_multilingual_ocr", return_value=local),
            patch.object(
                verification,
                "_gemini_image_ocr",
                AsyncMock(
                    return_value=(
                        "ਪੰਜਾਬ ਸਰਕਾਰ ਨੇ ਨਵੀਂ ਯੋਜਨਾ ਦਾ ਐਲਾਨ ਕੀਤਾ",
                        "Google Gemini Vision multilingual OCR (gemini-test; Punjabi)",
                    )
                ),
            ) as cloud_ocr,
        ):
            text, method = await verification.image_ocr(
                sample_image_bytes(),
                "punjabi-news.png",
                gemini_api_key="configured-key",
                gemini_model="gemini-test",
            )
        cloud_ocr.assert_awaited_once()
        self.assertIn("ਪੰਜਾਬ", text)
        self.assertIn("Gemini Vision", method)
        self.assertIn("local fallback", method)

    async def test_failed_cloud_fallback_keeps_usable_local_text(self) -> None:
        local = {
            "text": "Short but readable headline",
            "method": "Local PaddleOCR PP-OCRv5 multilingual mobile (61% mean line confidence)",
            "confidence": 0.61,
            "weak": True,
            "engine": "paddle",
        }
        with (
            patch.object(verification, "_local_multilingual_ocr", return_value=local),
            patch.object(
                verification,
                "_gemini_image_ocr",
                AsyncMock(side_effect=ValueError("bad cloud response")),
            ),
        ):
            text, method = await verification.image_ocr(
                sample_image_bytes(),
                "news.png",
                gemini_api_key="configured-key",
                gemini_model="gemini-test",
            )
        self.assertEqual(text, local["text"])
        self.assertIn("Gemini Vision fallback was unavailable", method)

    def test_devanagari_hint_selects_local_devanagari_model(self) -> None:
        self.assertTrue(verification._contains_devanagari("भारत में नई योजना शुरू"))
        self.assertFalse(verification._contains_devanagari("A new plan begins today"))

    def test_screenshot_text_preserves_additional_checkable_claims(self) -> None:
        claims = verification.claim_candidates(
            "The bridge reopened on 30 September.\n"
            "The repair project cost ten million rupees.\n"
            "Share"
        )
        self.assertEqual(claims[0], "The repair project cost ten million rupees.")
        self.assertIn("The bridge reopened on 30 September.", claims)
        self.assertNotIn("Share", claims)

    def test_dependencies_and_endpoint_use_async_hybrid_ocr(self) -> None:
        requirements = (PROJECT_DIR / "backend" / "requirements.txt").read_text(
            encoding="utf-8"
        )
        main = (PROJECT_DIR / "backend" / "app" / "main.py").read_text(
            encoding="utf-8"
        )
        self.assertIn("paddleocr>=3.8,<4", requirements)
        self.assertIn("paddlepaddle>=3.3,<4", requirements)
        self.assertIn("extracted, method = await image_ocr(", main)


if __name__ == "__main__":
    unittest.main()
