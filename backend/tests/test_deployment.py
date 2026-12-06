from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app import main
from backend.app.config import _app_base_url, _cors_origins


class DeploymentReadinessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.root = Path(__file__).resolve().parents[2]
        cls.client = TestClient(main.app)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client.close()

    def test_lightweight_readiness_endpoint(self) -> None:
        response = self.client.get("/api/v1/ready")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ready")
        self.assertEqual(response.json()["version"], "1.27.1")

    def test_versioned_assets_are_cached_but_shell_is_not(self) -> None:
        versioned = self.client.get("/app.js?v=1.27.1")
        unversioned = self.client.get("/app.js")
        shell = self.client.get("/")
        self.assertEqual(versioned.status_code, 200)
        self.assertIn("immutable", versioned.headers.get("cache-control", ""))
        self.assertIn("no-store", unversioned.headers.get("cache-control", ""))
        self.assertIn("no-store", shell.headers.get("cache-control", ""))
        self.assertEqual(shell.headers.get("x-content-type-options"), "nosniff")
        self.assertIn("camera=()", shell.headers.get("permissions-policy", ""))

    def test_large_frontend_assets_support_gzip(self) -> None:
        response = self.client.get(
            "/app.js?v=1.27.1", headers={"Accept-Encoding": "gzip"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers.get("content-encoding"), "gzip")

    def test_render_origin_is_detected_without_hardcoding_service_name(self) -> None:
        with patch.dict(
            os.environ,
            {"RENDER_EXTERNAL_URL": "https://example-service.onrender.com"},
            clear=False,
        ):
            os.environ.pop("TRUTHSCAN_APP_BASE_URL", None)
            os.environ.pop("TRUTHSCAN_CORS_ORIGINS", None)
            self.assertEqual(
                _app_base_url(), "https://example-service.onrender.com"
            )
            self.assertIn(
                "https://example-service.onrender.com", _cors_origins()
            )

    def test_render_blueprint_and_docker_runtime_are_production_safe(self) -> None:
        blueprint = (self.root / "render.yaml").read_text(encoding="utf-8")
        dockerfile = (self.root / "Dockerfile").read_text(encoding="utf-8")
        workflow = (self.root / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        for expected in (
            "runtime: docker",
            "plan: 1c-2g",
            "numInstances: 1",
            "healthCheckPath: /api/v1/ready",
            "mountPath: /var/data",
            "TRUTHSCAN_DATABASE_PATH",
            "key: SMTP_HOST",
            "key: SMTP_PASSWORD",
            "key: SMTP_FROM_EMAIL",
            "sync: false",
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, blueprint)
        self.assertNotIn("TRUTHSCAN_APP_BASE_URL", blueprint)
        self.assertIn("bash scripts/validate_release.sh", workflow)
        self.assertIn("docker build --tag truthscan", workflow)
        for expected in (
            "--host 0.0.0.0",
            "--port ${PORT:-8000}",
            "--workers 1",
            "ffmpeg",
            "python -m compileall",
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, dockerfile)

    def test_frontend_has_responsive_navigation_and_safe_date_fallback(self) -> None:
        script = (self.root / "app.js").read_text(encoding="utf-8")
        styles = (self.root / "styles.css").read_text(encoding="utf-8")
        html = (self.root / "index.html").read_text(encoding="utf-8")
        self.assertIn("if(!Number.isFinite(timestamp))", script)
        self.assertIn("aria-expanded", html)
        self.assertIn("EMAIL VERIFICATION READY", script)
        self.assertIn("EMAIL DELIVERY REQUIRES SETUP", script)
        self.assertIn("email verification pending", script)
        self.assertIn("@media(max-width:900px)", styles)
        self.assertIn(".hamburger{display:grid}", styles)


if __name__ == "__main__":
    unittest.main()
