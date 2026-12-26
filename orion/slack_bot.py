"""Slack Socket Mode bot entry point for Orion."""

from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import logging
import os
import re
import threading
from typing import Any, Callable, Optional

from langgraph.checkpoint.memory import InMemorySaver

from .agent import create_orion

logger = logging.getLogger(__name__)

MENTION_PATTERN = re.compile(r"<@[A-Z0-9]+>")
SLACK_CHUNK_LIMIT = 3800
MAX_THREAD_LOCKS = 512


def strip_mentions(text: str) -> str:
    """Remove Slack user mention tokens and normalize outer whitespace."""
    cleaned = MENTION_PATTERN.sub("", text or "")
    return re.sub(r"[ \t]+", " ", cleaned).strip()


def parse_allowlist(raw: Optional[str]) -> Optional[set[str]]:
    """Parse a comma-separated allowlist env var into a set, or None if unset."""
    if not raw or not raw.strip():
        return None
    values = {item.strip() for item in raw.split(",") if item.strip()}
    return values or None


def split_slack_message(text: str, limit: int = SLACK_CHUNK_LIMIT) -> list[str]:
    """Split a long response into Slack-safe chunks, preferring newline boundaries."""
    content = (text or "").strip()
    if not content:
        return ["(No response produced.)"]
    if len(content) <= limit:
        return [content]

    chunks: list[str] = []
    remaining = content
    while len(remaining) > limit:
        split_at = remaining.rfind("\n", 0, limit + 1)
        if split_at <= 0:
            split_at = remaining.rfind(" ", 0, limit + 1)
        if split_at <= 0:
            split_at = limit
        chunk = remaining[:split_at].rstrip()
        if chunk:
            chunks.append(chunk)
        remaining = remaining[split_at:].lstrip("\n")
    if remaining:
        chunks.append(remaining)
    return chunks


def extract_reply_text(result: dict[str, Any]) -> str:
    """Extract the final assistant text from a Deep Agent invocation result."""
    messages = result.get("messages") or []
    if not messages:
        return ""
    last_message = messages[-1]
    text = getattr(last_message, "text", None)
    if isinstance(text, str) and text.strip():
        return text.strip()
    content = getattr(last_message, "content", "")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = [
            block.get("text", "")
            for block in content
            if isinstance(block, dict) and isinstance(block.get("text"), str)
        ]
        return "\n".join(part for part in parts if part).strip()
    return str(content).strip()


class OrionSlackResponder:
    """Handles Slack @orion mentions using a persistent per-thread Orion agent."""

    def __init__(
        self,
        agent: Any,
        *,
        allowed_users: Optional[set[str]] = None,
        allowed_channels: Optional[set[str]] = None,
    ) -> None:
        self.agent = agent
        self.allowed_users = allowed_users
        self.allowed_channels = allowed_channels
        self._locks_guard = threading.Lock()
        self._thread_locks: OrderedDict[str, threading.Lock] = OrderedDict()

    def _get_thread_lock(self, thread_id: str) -> threading.Lock:
        with self._locks_guard:
            lock = self._thread_locks.get(thread_id)
            if lock is None:
                lock = threading.Lock()
                self._thread_locks[thread_id] = lock
                if len(self._thread_locks) > MAX_THREAD_LOCKS:
                    self._thread_locks.popitem(last=False)
            else:
                self._thread_locks.move_to_end(thread_id)
            return lock

    def _is_authorized(self, user: Optional[str], channel: Optional[str]) -> bool:
        if self.allowed_users is not None and user not in self.allowed_users:
            return False
        if self.allowed_channels is not None and channel not in self.allowed_channels:
            return False
        return True

    @staticmethod
    def _try_reaction(
        client: Any,
        method: str,
        channel: str,
        timestamp: str,
        name: str,
    ) -> None:
        if client is None:
            return
        fn = getattr(client, method, None)
        if fn is None:
            return
        try:
            fn(channel=channel, timestamp=timestamp, name=name)
        except Exception as exc:  # pragma: no cover - best-effort UI polish
            logger.debug("Ignoring Slack %s(%s) failure: %s", method, name, exc)

    def handle_app_mention(
        self,
        event: dict[str, Any],
        say: Callable[..., Any],
        client: Any = None,
    ) -> None:
        """Process an incoming Slack app_mention event."""
        channel = event.get("channel")
        message_ts = event.get("ts")
        thread_ts = event.get("thread_ts") or message_ts
        user = event.get("user")

        if not channel or not thread_ts:
            logger.warning("Ignoring malformed app_mention event: %s", event)
            return

        if not self._is_authorized(user, channel):
            logger.info(
                "Ignored unauthorized mention from user=%s in channel=%s",
                user,
                channel,
            )
            return

        prompt = strip_mentions(event.get("text", ""))
        if not prompt:
            say(
                text=(
                    "Mention me with a question about your cluster, e.g. "
                    "`@orion check cluster health`."
                ),
                thread_ts=thread_ts,
            )
            return

        if message_ts:
            self._try_reaction(client, "reactions_add", channel, message_ts, "eyes")

        thread_id = f"{channel}:{thread_ts}"
        lock = self._get_thread_lock(thread_id)
        try:
            with lock:
                result = self.agent.invoke(
                    {"messages": [{"role": "user", "content": prompt}]},
                    config={"configurable": {"thread_id": thread_id}},
                )
            reply = extract_reply_text(result)
            for chunk in split_slack_message(reply):
                say(text=chunk, thread_ts=thread_ts)
            if message_ts:
                self._try_reaction(
                    client, "reactions_remove", channel, message_ts, "eyes"
                )
                self._try_reaction(
                    client, "reactions_add", channel, message_ts, "white_check_mark"
                )
        except Exception:
            logger.exception("Failed handling app_mention for thread %s", thread_id)
            if message_ts:
                self._try_reaction(
                    client, "reactions_remove", channel, message_ts, "eyes"
                )
                self._try_reaction(client, "reactions_add", channel, message_ts, "x")
            say(
                text=(
                    "Sorry, I ran into an error while investigating that request. "
                    "Check the Orion pod logs for details."
                ),
                thread_ts=thread_ts,
            )


def health_response(path: str, is_ready: Callable[[], bool]) -> tuple[int, bytes]:
    """Return HTTP status code and response body for probe endpoints."""
    if path == "/healthz":
        return 200, b"ok\n"
    if path == "/readyz":
        if is_ready():
            return 200, b"ready\n"
        return 503, b"not ready\n"
    return 404, b"not found\n"


def start_health_server(
    port: int, is_ready: Callable[[], bool]
) -> ThreadingHTTPServer:
    """Start a lightweight HTTP probe server for Kubernetes /healthz and /readyz."""

    class HealthHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            code, body = health_response(self.path, is_ready)
            self._send(code, body)

        def _send(self, code: int, body: bytes) -> None:
            self.send_response(code)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:
            return

    server = ThreadingHTTPServer(("0.0.0.0", port), HealthHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def _require_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def create_slack_app(responder: OrionSlackResponder):
    """Build a slack_bolt App wired to the given OrionSlackResponder."""
    from slack_bolt import App

    bot_token = _require_env("SLACK_BOT_TOKEN")
    app = App(token=bot_token)

    @app.event("app_mention")
    def on_app_mention(event, say, client):
        responder.handle_app_mention(event, say, client)

    return app


def main() -> None:
    """Start Orion as a Slack Socket Mode bot."""
    log_level = os.environ.get("ORION_LOG_LEVEL", "INFO").upper()
    logging.basicConfig(
        level=getattr(logging, log_level, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    _require_env("GOOGLE_API_KEY")
    _require_env("SLACK_BOT_TOKEN")
    app_token = _require_env("SLACK_APP_TOKEN")

    from slack_bolt.adapter.socket_mode import SocketModeHandler

    agent = create_orion(checkpointer=InMemorySaver())
    responder = OrionSlackResponder(
        agent,
        allowed_users=parse_allowlist(os.environ.get("SLACK_ALLOWED_USER_IDS")),
        allowed_channels=parse_allowlist(os.environ.get("SLACK_ALLOWED_CHANNEL_IDS")),
    )
    app = create_slack_app(responder)
    handler = SocketModeHandler(app, app_token)

    health_port = int(os.environ.get("ORION_HEALTH_PORT", "8080"))
    health_server: Optional[ThreadingHTTPServer] = None
    if health_port > 0:
        def _is_ready() -> bool:
            client = getattr(handler, "client", None)
            if client is None:
                return False
            is_connected = getattr(client, "is_connected", None)
            if callable(is_connected):
                try:
                    return bool(is_connected())
                except Exception:
                    return False
            return True

        health_server = start_health_server(health_port, _is_ready)
        logger.info("Health probe server listening on :%d", health_port)

    logger.info("Starting Orion Slack bot in Socket Mode...")
    try:
        handler.start()
    finally:
        if health_server is not None:
            health_server.shutdown()


if __name__ == "__main__":
    main()
