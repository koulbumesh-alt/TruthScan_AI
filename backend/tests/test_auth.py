from __future__ import annotations

import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from backend.app import main
from backend.app.database import NewsRepository
from backend.app.mailer import email_delivery_configured, send_plain_email


class AuthenticationFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.repository = NewsRepository(Path(self.directory.name) / "auth-test.db")
        self.repository_patch = patch.object(main, "repository", self.repository)
        self.repository_patch.start()
        self.client = TestClient(main.app)

    def tearDown(self) -> None:
        self.client.close()
        self.repository_patch.stop()
        self.directory.cleanup()

    def test_signup_session_logout_and_login_flow(self) -> None:
        signup = self.client.post(
            "/api/v1/auth/signup",
            json={
                "name": "Test Reader",
                "email": "Reader.Example@Example.com",
                "password": "SecurePass9!",
            },
        )
        self.assertEqual(signup.status_code, 200, signup.text)
        signup_payload = signup.json()
        self.assertEqual(signup_payload["user"]["name"], "Test Reader")
        self.assertEqual(signup_payload["user"]["email"], "reader.example@example.com")
        self.assertIn("truthscan_session", self.client.cookies)

        stored = self.repository.user_by_email("reader.example@example.com")
        self.assertIsNotNone(stored)
        assert stored is not None
        self.assertNotEqual(stored["password_hash"], "SecurePass9!")
        self.assertTrue(str(stored["password_hash"]).startswith("pbkdf2_sha256$600000$"))

        current = self.client.get("/api/v1/auth/me")
        self.assertEqual(current.status_code, 200)
        self.assertEqual(current.json()["email"], "reader.example@example.com")

        duplicate = self.client.post(
            "/api/v1/auth/signup",
            json={
                "name": "Duplicate Reader",
                "email": "reader.example@example.com",
                "password": "SecurePass9!",
            },
        )
        self.assertEqual(duplicate.status_code, 409)

        logout = self.client.post("/api/v1/auth/logout")
        self.assertEqual(logout.status_code, 200)
        self.assertEqual(self.client.get("/api/v1/auth/me").status_code, 401)

        wrong_password = self.client.post(
            "/api/v1/auth/login",
            json={"email": "reader.example@example.com", "password": "WrongPass9!"},
        )
        self.assertEqual(wrong_password.status_code, 401)

        login = self.client.post(
            "/api/v1/auth/login",
            json={"email": "READER.EXAMPLE@EXAMPLE.COM", "password": "SecurePass9!"},
        )
        self.assertEqual(login.status_code, 200, login.text)
        self.assertIn("truthscan_session", self.client.cookies)
        self.assertEqual(self.client.get("/api/v1/auth/me").status_code, 200)

    def test_email_verification_and_password_recovery_complete_end_to_end(self) -> None:
        providers = self.client.get("/api/v1/auth/providers")
        self.assertEqual(providers.status_code, 200)
        provider_payload = providers.json()
        self.assertTrue(provider_payload["password_login"]["enabled"])
        self.assertTrue(provider_payload["email_verification"]["enabled"])
        self.assertTrue(provider_payload["development_links"])
        self.assertTrue(provider_payload["production_ready"])

        signup = self.client.post(
            "/api/v1/auth/signup",
            json={
                "name": "Verified Reader",
                "email": "verified.reader@example.com",
                "password": "SecurePass9!",
            },
        )
        self.assertEqual(signup.status_code, 200, signup.text)
        signup_payload = signup.json()
        self.assertFalse(signup_payload["user"]["email_verified"])
        verification_url = signup_payload["action_url"]
        self.assertIsNotNone(verification_url)
        verification_token = parse_qs(urlparse(verification_url).query)["verify_email"][0]

        verified = self.client.post(
            "/api/v1/auth/verify-email", json={"token": verification_token}
        )
        self.assertEqual(verified.status_code, 200, verified.text)
        self.assertTrue(verified.json()["user"]["email_verified"])
        self.assertFalse(verified.json()["requires_email_verification"])

        reused = self.client.post(
            "/api/v1/auth/verify-email", json={"token": verification_token}
        )
        self.assertEqual(reused.status_code, 400)

        recovery = self.client.post(
            "/api/v1/auth/forgot-password",
            json={"email": "verified.reader@example.com"},
        )
        self.assertEqual(recovery.status_code, 200, recovery.text)
        reset_url = recovery.json()["action_url"]
        self.assertIsNotNone(reset_url)
        reset_token = parse_qs(urlparse(reset_url).query)["reset_password"][0]
        reset = self.client.post(
            "/api/v1/auth/reset-password",
            json={"token": reset_token, "password": "NewSecurePass10!"},
        )
        self.assertEqual(reset.status_code, 200, reset.text)
        self.assertEqual(self.client.get("/api/v1/auth/me").status_code, 401)

        old_login = self.client.post(
            "/api/v1/auth/login",
            json={"email": "verified.reader@example.com", "password": "SecurePass9!"},
        )
        self.assertEqual(old_login.status_code, 401)
        new_login = self.client.post(
            "/api/v1/auth/login",
            json={"email": "verified.reader@example.com", "password": "NewSecurePass10!"},
        )
        self.assertEqual(new_login.status_code, 200, new_login.text)
        self.assertTrue(new_login.json()["user"]["email_verified"])

    def test_production_never_exposes_verification_links_without_smtp(self) -> None:
        production_settings = replace(
            main.settings,
            environment="production",
            smtp_host="",
            smtp_username="",
            smtp_password="",
            smtp_from_email="",
        )
        with patch.object(main, "settings", production_settings):
            providers = self.client.get("/api/v1/auth/providers")
            self.assertEqual(providers.status_code, 200)
            self.assertFalse(providers.json()["development_links"])
            self.assertFalse(providers.json()["production_ready"])

            signup = self.client.post(
                "/api/v1/auth/signup",
                json={
                    "name": "Production Reader",
                    "email": "production.reader@example.com",
                    "password": "SecurePass9!",
                },
            )
        self.assertEqual(signup.status_code, 200, signup.text)
        self.assertIsNone(signup.json()["action_url"])
        self.assertTrue(signup.json()["requires_email_verification"])
        self.assertIn("could not be delivered", signup.json()["message"])

    def test_configured_smtp_sends_verification_mail_with_tls(self) -> None:
        smtp_settings = replace(
            main.settings,
            smtp_host="smtp.example.com",
            smtp_port=587,
            smtp_username="mailer",
            smtp_password="secret",
            smtp_from_email="verify@example.com",
            smtp_use_tls=True,
        )
        self.assertTrue(email_delivery_configured(smtp_settings))
        smtp_context = MagicMock()
        smtp_client = smtp_context.__enter__.return_value
        with patch("backend.app.mailer.smtplib.SMTP", return_value=smtp_context) as smtp:
            sent = send_plain_email(
                smtp_settings,
                "reader@example.com",
                "Verify your email",
                "Open the one-time verification link.",
            )
        self.assertTrue(sent)
        smtp.assert_called_once_with("smtp.example.com", 587, timeout=20)
        smtp_client.starttls.assert_called_once()
        smtp_client.login.assert_called_once_with("mailer", "secret")
        message = smtp_client.send_message.call_args.args[0]
        self.assertEqual(message["From"], "verify@example.com")
        self.assertEqual(message["To"], "reader@example.com")

    def test_signup_validation_rejects_bad_input(self) -> None:
        invalid_email = self.client.post(
            "/api/v1/auth/signup",
            json={"name": "Reader", "email": "not-an-email", "password": "SecurePass9!"},
        )
        self.assertEqual(invalid_email.status_code, 400)

        short_password = self.client.post(
            "/api/v1/auth/signup",
            json={"name": "Reader", "email": "reader@example.com", "password": "short"},
        )
        self.assertEqual(short_password.status_code, 422)


if __name__ == "__main__":
    unittest.main()
