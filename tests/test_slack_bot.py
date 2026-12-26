import unittest
from unittest.mock import MagicMock

from langchain_core.messages import AIMessage

from orion.slack_bot import (
    OrionSlackResponder,
    extract_reply_text,
    health_response,
    parse_allowlist,
    split_slack_message,
    strip_mentions,
)


class SlackHelpersTests(unittest.TestCase):
    def test_strip_mentions(self):
        self.assertEqual(
            strip_mentions("<@U12345ABC>  check   pods in home "),
            "check pods in home",
        )
        self.assertEqual(strip_mentions("<@U12345ABC>"), "")

    def test_parse_allowlist(self):
        self.assertIsNone(parse_allowlist(None))
        self.assertIsNone(parse_allowlist("   "))
        self.assertEqual(parse_allowlist("U1, U2 ,"), {"U1", "U2"})

    def test_split_slack_message(self):
        self.assertEqual(split_slack_message(""), ["(No response produced.)"])
        self.assertEqual(split_slack_message("hello", limit=10), ["hello"])
        chunks = split_slack_message("line1\nline2\nline3", limit=11)
        self.assertEqual(chunks, ["line1\nline2", "line3"])

    def test_extract_reply_text(self):
        self.assertEqual(
            extract_reply_text({"messages": [AIMessage(content="Cluster is healthy.")]}),
            "Cluster is healthy.",
        )


class OrionSlackResponderTests(unittest.TestCase):
    def test_handles_mention_and_replies_in_thread(self):
        agent = MagicMock()
        agent.invoke.return_value = {"messages": [AIMessage(content="All nodes Ready.")]}
        say = MagicMock()
        client = MagicMock()

        responder = OrionSlackResponder(agent)
        responder.handle_app_mention(
            {
                "channel": "C123",
                "ts": "1700.1",
                "user": "U1",
                "text": "<@UBOT> check cluster health",
            },
            say,
            client,
        )

        agent.invoke.assert_called_once_with(
            {"messages": [{"role": "user", "content": "check cluster health"}]},
            config={"configurable": {"thread_id": "C123:1700.1"}},
        )
        say.assert_called_once_with(text="All nodes Ready.", thread_ts="1700.1")
        client.reactions_add.assert_any_call(
            channel="C123", timestamp="1700.1", name="eyes"
        )
        client.reactions_add.assert_any_call(
            channel="C123", timestamp="1700.1", name="white_check_mark"
        )

    def test_uses_existing_thread_ts_for_followups(self):
        agent = MagicMock()
        agent.invoke.return_value = {"messages": [AIMessage(content="Pod logs look ok.")]}
        say = MagicMock()

        responder = OrionSlackResponder(agent)
        responder.handle_app_mention(
            {
                "channel": "C123",
                "ts": "1700.2",
                "thread_ts": "1700.1",
                "user": "U1",
                "text": "<@UBOT> check logs for home pod",
            },
            say,
        )

        agent.invoke.assert_called_once_with(
            {"messages": [{"role": "user", "content": "check logs for home pod"}]},
            config={"configurable": {"thread_id": "C123:1700.1"}},
        )
        say.assert_called_once_with(text="Pod logs look ok.", thread_ts="1700.1")

    def test_empty_mention_returns_usage_hint(self):
        agent = MagicMock()
        say = MagicMock()
        responder = OrionSlackResponder(agent)
        responder.handle_app_mention(
            {"channel": "C123", "ts": "1700.1", "user": "U1", "text": "<@UBOT>"},
            say,
        )
        agent.invoke.assert_not_called()
        self.assertIn("@orion", say.call_args.kwargs["text"])

    def test_respects_user_and_channel_allowlists(self):
        agent = MagicMock()
        say = MagicMock()
        responder = OrionSlackResponder(
            agent, allowed_users={"U_ME"}, allowed_channels={"C_OPS"}
        )
        responder.handle_app_mention(
            {"channel": "C_OPS", "ts": "1.0", "user": "U_OTHER", "text": "<@UBOT> hi"},
            say,
        )
        responder.handle_app_mention(
            {"channel": "C_RANDOM", "ts": "1.0", "user": "U_ME", "text": "<@UBOT> hi"},
            say,
        )
        agent.invoke.assert_not_called()
        say.assert_not_called()

    def test_reports_safe_error_message_on_failure(self):
        agent = MagicMock()
        agent.invoke.side_effect = RuntimeError("boom")
        say = MagicMock()
        client = MagicMock()

        responder = OrionSlackResponder(agent)
        with self.assertLogs("orion.slack_bot", level="ERROR"):
            responder.handle_app_mention(
                {"channel": "C123", "ts": "1700.1", "user": "U1", "text": "<@UBOT> status"},
                say,
                client,
            )

        say.assert_called_once()
        self.assertIn("error", say.call_args.kwargs["text"].lower())
        self.assertNotIn("boom", say.call_args.kwargs["text"])
        client.reactions_add.assert_any_call(
            channel="C123", timestamp="1700.1", name="x"
        )


class HealthServerTests(unittest.TestCase):
    def test_healthz_and_readyz(self):
        self.assertEqual(health_response("/healthz", lambda: False), (200, b"ok\n"))
        self.assertEqual(health_response("/readyz", lambda: False), (503, b"not ready\n"))
        self.assertEqual(health_response("/readyz", lambda: True), (200, b"ready\n"))
        self.assertEqual(health_response("/other", lambda: True), (404, b"not found\n"))


if __name__ == "__main__":
    unittest.main()
