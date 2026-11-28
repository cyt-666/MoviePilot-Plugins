import asyncio
import json
import unittest
from unittest.mock import Mock, patch

from test_traktsync import _load_plugin_module


class TraktSyncRatingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.module = _load_plugin_module("v3")

    def setUp(self):
        self.plugin = self.module.TraktSync()
        self.plugin._client_id = "test-client"
        self.plugin._confirmed_write_account = Mock(return_value={"uuid": "fixture"})
        self.plugin._trakt_request = Mock()
        tool_type = next(tool for tool in self.plugin.get_agent_tools() if tool.name == "set_trakt_rating")
        self.tool = tool_type("test-session", "test-user")

    def call(self, *, admin=True, media_type="movie", trakt_id=99, rating=8):
        self.tool._agent_context["is_admin"] = admin
        return json.loads(asyncio.run(self.tool.run(media_type, trakt_id, rating)))

    def test_registered_admin_only(self):
        self.assertTrue(self.tool.require_admin)
        self.assertEqual({"admin", "write", "media"}, set(self.tool.tags))
        self.assertEqual(self.call(admin=False)["meta"]["error"]["code"], "admin_required")
        self.plugin._confirmed_write_account.assert_not_called()
        self.plugin._trakt_request.assert_not_called()

    def test_set_and_change_for_each_media_type(self):
        for media_type in ("movie", "show", "season", "episode"):
            resource = f"{media_type}s"
            self.plugin._trakt_request.return_value = {
                "status_code": 201, "data": {"added": {resource: 1}, "not_found": {resource: None}},
            }
            for score in (1, 10):
                with self.subTest(media_type=media_type, score=score):
                    got = self.call(media_type=media_type, rating=score)
                    self.assertTrue(got["success"])
                    self.assertEqual(got["data"], {"media_type": media_type, "trakt_id": 99, "rating": score})
                    self.plugin._trakt_request.assert_called_with(
                        "/sync/ratings", method="POST", requires_auth=True,
                        json_body={resource: [{"ids": {"trakt": 99}, "rating": score}]},
                    )
        self.assertEqual(self.plugin._trakt_request.call_count, 8)

    def test_invalid_inputs_never_touch_account_or_network(self):
        for args in (
            {"media_type": "list"}, {"trakt_id": 0}, {"trakt_id": True}, {"trakt_id": "99"},
            {"rating": 0}, {"rating": 11}, {"rating": 8.5}, {"rating": "8"}, {"rating": True},
        ):
            with self.subTest(args=args):
                self.assertEqual(self.call(**args)["meta"]["error"]["code"], "invalid_parameters")
        self.plugin._confirmed_write_account.assert_not_called()
        self.plugin._trakt_request.assert_not_called()

    def test_missing_target_is_not_success_even_on_http_201(self):
        self.plugin._trakt_request.return_value = {
            "status_code": 201,
            "data": {"added": {"movies": 0}, "not_found": {"movies": [{"ids": {"trakt": 99}, "rating": 8}]}},
        }
        self.assertEqual(self.call()["meta"]["error"]["code"], "not_found")

    def test_missing_receipt_or_timeout_is_not_claimed_success(self):
        self.plugin._trakt_request.return_value = {
            "status_code": 201, "data": {"added": {"movies": 0}, "not_found": {"movies": []}},
        }
        self.assertEqual(self.call()["meta"]["error"]["code"], "write_unconfirmed")
        self.plugin._trakt_request.reset_mock()
        self.plugin._trakt_request.side_effect = self.module.TraktRequestError("timeout")
        self.assertEqual(self.call()["meta"]["error"]["code"], "write_unconfirmed")
        self.plugin._trakt_request.assert_called_once()

    def test_failed_account_check_prevents_write(self):
        self.plugin._confirmed_write_account.side_effect = self.module.TraktRequestError("expired", 401)
        self.assertEqual(self.call()["meta"]["error"]["code"], "oauth_required")
        self.plugin._trakt_request.assert_not_called()

    def test_http_wrapper_posts_with_oauth_and_disables_redirects(self):
        del self.plugin._trakt_request
        self.plugin._get_valid_trakt_token = Mock(return_value={"access_token": "fixture"})
        response = Mock(status_code=201, headers={})
        response.text = json.dumps({"added": {"movies": 1}, "not_found": {}})
        with patch.object(self.module.requests, "post", return_value=response, create=True) as post:
            self.assertTrue(self.call()["success"])
        post.assert_called_once()
        args, kwargs = post.call_args
        self.assertEqual(args[0], "https://api.trakt.tv/sync/ratings")
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer fixture")
        self.assertFalse(kwargs["allow_redirects"])


if __name__ == "__main__":
    unittest.main()
