import time
import unittest
from unittest.mock import patch

from spotifyify.oauth2 import TokenInfo

NOW = 1_767_225_600


class TestTokenInfoExpired(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(time, "time", return_value=NOW))

    def test_past_expiry_is_expired(self):
        token = TokenInfo(access_token="token", expires_at=NOW - 100)

        self.assertTrue(token.expired)

    def test_future_expiry_is_not_expired(self):
        token = TokenInfo(access_token="token", expires_at=NOW + 3600)

        self.assertFalse(token.expired)

    def test_expiry_within_safety_margin_is_expired(self):
        token = TokenInfo(access_token="token", expires_at=NOW + 10)

        self.assertTrue(token.expired)

    def test_unknown_expiry_is_left_to_spotify(self):
        token = TokenInfo(access_token="token")

        self.assertFalse(token.expired)


class TestTokenInfoPermits(unittest.TestCase):
    def setUp(self):
        self.token = TokenInfo(
            access_token="token",
            scope="user-read-playback-state user-library-read",
        )

    def test_no_required_scope_is_permitted(self):
        self.assertTrue(self.token.permits(None))
        self.assertTrue(self.token.permits(""))

    def test_granted_subset_is_permitted(self):
        self.assertTrue(self.token.permits("user-read-playback-state"))

    def test_missing_scope_is_not_permitted(self):
        self.assertFalse(self.token.permits("user-modify-playback-state"))

    def test_unknown_granted_scope_is_left_to_spotify(self):
        token = TokenInfo(access_token="token")

        self.assertTrue(token.permits("user-modify-playback-state"))


class TestTokenInfoAuthType(unittest.TestCase):
    def test_refresh_token_marks_legacy_record_as_user_grant(self):
        token = TokenInfo.model_validate(
            {"access_token": "token", "refresh_token": "refresh"}
        )

        self.assertEqual(token.auth_type, "user")

    def test_record_without_refresh_token_has_unknown_type(self):
        token = TokenInfo.model_validate({"access_token": "token"})

        self.assertEqual(token.auth_type, "unknown")
