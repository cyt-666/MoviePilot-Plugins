import asyncio
import json
import unittest
from unittest.mock import Mock

from test_traktsync import _load_plugin_module


class TraktSyncCommentTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.module = _load_plugin_module("v3")

    def setUp(self):
        self.plugin = self.module.TraktSync()
        self.plugin._client_id = "test-client"
        self.plugin._confirmed_write_account = Mock(return_value={"uuid": "private"})
        self.plugin._trakt_request = Mock(return_value={
            "data": {"id": 42, "comment": "测试用，不会发出去。", "email": "private"},
            "status_code": 201,
            "pagination": {"page": 1},
        })
        self.tools = {entry.name: entry("test-session", "test-user")
                      for entry in self.plugin.get_agent_tools()}

    def call_tool(self, name, admin=False, **kwargs):
        tool = self.tools[name]
        tool._agent_context["is_admin"] = admin
        return json.loads(asyncio.run(tool.run(**kwargs)))

    def test_public_read_and_replies_pagination(self):
        got = self.call_tool("get_trakt_comment", comment_id=42)
        self.assertTrue(got["success"])
        self.assertEqual(42, got["data"]["id"])
        self.assertNotIn("email", got["data"])
        self.plugin._trakt_request.assert_called_once_with("/comments/42", params=None)
        self.plugin._trakt_request.reset_mock()
        self.plugin._trakt_request.return_value["data"] = [{"id": 43, "spoiler": True}]
        got = self.call_tool("get_trakt_comment", comment_id=42, mode="replies", page=2, limit=5)
        self.assertTrue(got["data"][0]["spoiler"])
        self.plugin._trakt_request.assert_called_once_with(
            "/comments/42/replies", params={"page": 2, "limit": 5},
        )
        self.plugin._confirmed_write_account.assert_not_called()

    def test_public_post_requires_admin_and_uses_requested_media(self):
        for name in ["post_trakt_comment", "reply_trakt_comment"]:
            self.assertTrue(self.tools[name].require_admin)
            self.assertEqual({"admin", "write", "media"}, set(self.tools[name].tags))
        args = {"media_type": "episode", "trakt_id": 777, "comment": "我喜欢本集的反转。", "spoiler": True}
        denied = self.call_tool("post_trakt_comment", **args)
        self.assertEqual("admin_required", denied["meta"]["error"]["code"])
        self.plugin._trakt_request.assert_not_called()

        got = self.call_tool("post_trakt_comment", admin=True, **args)
        self.assertEqual(42, got["meta"]["comment_id"])
        self.plugin._confirmed_write_account.assert_called_once_with()
        self.plugin._trakt_request.assert_called_once_with(
            "/comments", method="POST", requires_auth=True,
            json_body={"episode": {"ids": {"trakt": 777}}, "comment": args["comment"],
                       "spoiler": True, "sharing": {"twitter": False, "tumblr": False, "medium": False}},
        )

    def test_reply_and_invalid_target_never_interpolate_path(self):
        bad = self.call_tool("reply_trakt_comment", admin=True, comment_id="../users/9", comment="测试")
        self.assertEqual("invalid_parameters", bad["meta"]["error"]["code"])
        self.plugin._trakt_request.assert_not_called()
        got = self.call_tool("reply_trakt_comment", admin=True, comment_id=42, comment="测试回复。")
        self.assertTrue(got["success"])
        self.plugin._trakt_request.assert_called_once_with(
            "/comments/42/replies", method="POST", requires_auth=True,
            json_body={"comment": "测试回复。", "spoiler": False},
        )

    def test_http_write_uses_oauth_and_never_follows_redirects(self):
        del self.plugin._trakt_request  # Exercise the plugin's real HTTP wrapper.
        self.plugin._get_valid_trakt_token = Mock(return_value={"access_token": "local-fake"})
        redirect = Mock(status_code=302, headers={"Location": "https://example.invalid/"})
        redirect.json.return_value = {}
        self.module.requests.post = Mock(return_value=redirect)
        result = self.call_tool("reply_trakt_comment", admin=True, comment_id=42, comment="测试回复。")
        self.assertEqual("write_unconfirmed", result["meta"]["error"]["code"])
        self.module.requests.post.assert_called_once()
        args, kwargs = self.module.requests.post.call_args
        self.assertEqual("https://api.trakt.tv/comments/42/replies", args[0])
        self.assertFalse(kwargs["allow_redirects"])
        self.assertEqual("Bearer local-fake", kwargs["headers"]["Authorization"])

    def test_uncertain_write_is_not_reposted(self):
        self.plugin._trakt_request.side_effect = self.module.TraktRequestError("timeout")
        got = self.call_tool("reply_trakt_comment", admin=True, comment_id=42, comment="测试回复。")
        self.assertEqual("write_unconfirmed", got["meta"]["error"]["code"])
        self.plugin._trakt_request.assert_called_once()
        self.plugin._trakt_request.reset_mock()
        self.plugin._trakt_request.side_effect = None
        self.plugin._confirmed_write_account.side_effect = self.module.TraktRequestError("expired", 401)
        got = self.call_tool("reply_trakt_comment", admin=True, comment_id=42, comment="测试回复。")
        self.assertEqual("oauth_required", got["meta"]["error"]["code"])
        self.plugin._trakt_request.assert_not_called()


if __name__ == "__main__":
    unittest.main()
