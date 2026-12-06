import os
import unittest
from unittest.mock import patch

# Keep the application isolated from live Render/Supabase services in tests.
os.environ.setdefault("FLASK_SECRET_KEY", "test-only-secret-key-that-is-not-used-in-production")
os.environ.pop("SUPABASE_URL", None)
os.environ.pop("SUPABASE_ANON_KEY", None)

import app as application
from flask import session
from werkzeug.exceptions import BadRequest


class SessionSecurityTests(unittest.TestCase):
    def setUp(self):
        self.context = application.app.test_request_context("/")
        self.context.push()
        session.clear()

    def tearDown(self):
        self.context.pop()

    def test_access_token_is_encrypted_in_session(self):
        application.store_access_token("supabase-access-token")
        self.assertNotIn("access_token", session)
        self.assertIn("access_token_enc", session)
        self.assertNotIn("supabase-access-token", session["access_token_enc"])
        self.assertEqual(application.get_access_token(), "supabase-access-token")

    def test_legacy_plaintext_token_is_rejected(self):
        session["access_token"] = "legacy-plaintext-token"
        self.assertIsNone(application.get_access_token())
        self.assertNotIn("access_token", session)

    def test_csrf_token_is_generated_and_stable_for_session(self):
        first = application.csrf_token()
        self.assertGreaterEqual(len(first), 32)
        self.assertEqual(application.csrf_token(), first)

    def test_post_without_csrf_token_is_rejected(self):
        with self.assertRaises(BadRequest):
            application.protect_state_changing_requests()

    def test_post_with_valid_csrf_token_is_accepted(self):
        token = "test-csrf-token"
        session["_csrf_token"] = token
        # The request context in setUp is GET; create a POST context for this check.
        self.context.pop()
        with application.app.test_request_context("/", method="POST", data={"_csrf_token": token}):
            application.protect_state_changing_requests()


if __name__ == "__main__":
    unittest.main()
