from __future__ import annotations

import unittest
from pathlib import Path


PROJECT_DIR = Path(__file__).resolve().parents[2]


class VerificationLoadingInterfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.javascript = (PROJECT_DIR / "app.js").read_text(encoding="utf-8")
        cls.styles = (PROJECT_DIR / "styles.css").read_text(encoding="utf-8")
        cls.main = (PROJECT_DIR / "backend" / "app" / "main.py").read_text(
            encoding="utf-8"
        )

    def test_each_verification_input_has_its_own_check_path(self) -> None:
        expected_copy = (
            "CLAIM VERIFICATION",
            "PUBLIC LINK VERIFICATION",
            "SCREENSHOT VERIFICATION",
            "ARTICLE CROSS-CHECK",
            "VIDEO CLAIM VERIFICATION",
            "Search current publisher reporting",
            "Retrieve the public page or post",
            "Read visible multilingual text",
            "Load the selected article record",
            "Analyze audio and visible frames",
        )
        for text in expected_copy:
            with self.subTest(text=text):
                self.assertIn(text, self.javascript)

        for input_type in ("text", "link", "image", "video", "article"):
            with self.subTest(input_type=input_type):
                self.assertIn(f"{input_type}:{{", self.javascript)
                self.assertIn(f"visual-{input_type}", self.javascript)

    def test_handlers_select_the_correct_loading_profile(self) -> None:
        self.assertIn("isLink?'link':'text'", self.javascript)
        self.assertIn("`Live article · ${article.source}`,'article'", self.javascript)
        self.assertIn("`Screenshot · ${file.name}`,'image'", self.javascript)
        self.assertIn("inputType,stage:verificationStartStage(inputType)", self.javascript)

    def test_loading_animation_is_responsive_and_accessible(self) -> None:
        expected_styles = (
            ".claim-sheet",
            ".browser-frame",
            ".image-corners",
            ".news-sheet",
            ".verification-path-grid",
            "@media(prefers-reduced-motion:reduce)",
        )
        for selector in expected_styles:
            with self.subTest(selector=selector):
                self.assertIn(selector, self.styles)
        self.assertIn('role="status" aria-live="polite"', self.javascript)
        self.assertIn("Animated items are in progress, not completion indicators.", self.javascript)

    def test_report_claim_card_does_not_inherit_loading_lens_positioning(self) -> None:
        self.assertIn(".visual-text .claim-focus{position:absolute", self.styles)
        self.assertNotIn("\n.claim-focus{position:absolute", self.styles)
        self.assertIn("overflow-wrap:anywhere", self.styles)

    def test_direct_video_upload_and_followup_claim_actions_are_wired(self) -> None:
        self.assertIn("/api/v1/verify/video", self.javascript)
        self.assertIn("verifyVideoInput(this)", self.javascript)
        self.assertIn("verifyAdditionalClaim", self.javascript)
        self.assertIn("OTHER CLAIMS FOUND", self.javascript)
        self.assertIn('@app.post("/api/v1/verify/video"', self.main)
        self.assertIn("analyze_uploaded_video(", self.main)
        self.assertIn("candidate_claims=candidate_claims", self.main)

    def test_public_x_access_is_not_presented_as_a_token_failure(self) -> None:
        self.assertNotIn("API FALLBACK DISCLOSED", self.javascript)
        self.assertIn("OFFICIAL PLATFORM ACCESS USED", self.javascript)
        self.assertIn("OFFICIAL PUBLIC POST TEXT RETRIEVED", self.javascript)

    def test_reddit_attached_image_analysis_is_visible_in_reports(self) -> None:
        self.assertIn("ACTUAL ATTACHED IMAGE ANALYZED", self.javascript)
        self.assertIn("Reddit", self.javascript)
        self.assertIn("visual_content_analyzed", self.javascript)


if __name__ == "__main__":
    unittest.main()
