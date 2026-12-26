# Orion

Orion is a Python Deep Agent that delegates Kubernetes health checks and
troubleshooting to a Kubernetes engineer subagent. Its tools use `kubectl` and
are read-only: they can list and describe common resources, inspect recent pod
logs, and query node or pod metrics. They cannot execute arbitrary commands or
modify the cluster.

Orion can run either as a one-shot CLI tool or as a long-running Slack bot in
Socket Mode (`@orion` in a channel).

## CLI Setup

Requirements: Python 3.11 or newer, `kubectl` configured for your homelab, and
a Gemini API key.

```sh
python3.11 -m venv .venv  # Or another Python version >= 3.11
source .venv/bin/activate
pip install -r requirements.txt
export GOOGLE_API_KEY="your-gemini-api-key"
kubectl config current-context
python -m orion "Check the health of my cluster"
```

Orion defaults to `google_genai:gemini-2.5-flash`. Set `ORION_MODEL` to another
tool-calling Gemini model using the `google_genai:model-name` format if desired.
Each CLI invocation is a separate conversation.

If Homebrew Python on macOS reports a `pyexpat` missing-symbol error or a
`platform.mac_ver()`/truststore error, its Python and system Expat libraries may
be incompatible. On this machine, the installed Homebrew Expat can be used
for setup and execution with:

```sh
export DYLD_LIBRARY_PATH="/opt/homebrew/opt/expat/lib${DYLD_LIBRARY_PATH:+:$DYLD_LIBRARY_PATH}"
```

Examples:

```sh
python -m orion "Why is the web pod in namespace home restarting?"
python -m orion "Check recent warning events and node resource usage"
```

## Slack Bot (Socket Mode)

Orion listens for `@orion` mentions (`app_mention`) in channels and replies in
the message thread, keeping conversation memory per Slack thread via an
in-memory LangGraph checkpointer.

### Slack App Configuration

Create an app at <https://api.slack.com/apps> and configure:

1. **Socket Mode** → Enable Socket Mode, then generate an **App-Level Token**
   (`xapp-...`) with the `connections:write` scope (`SLACK_APP_TOKEN`).
2. **OAuth & Permissions** → Add Bot Token Scopes:
   - `app_mentions:read`
   - `chat:write`
   - `reactions:write` (optional, for `:eyes:` / `:white_check_mark:` status reactions)
3. **Event Subscriptions** → Enable Events → **Subscribe to bot events** → add
   `app_mention`.
4. **Install App** to your workspace, copy the **Bot User OAuth Token**
   (`xoxb-...`, `SLACK_BOT_TOKEN`), and invite `@orion` into your channel
   (`/invite @orion`).

### Environment Variables

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `GOOGLE_API_KEY` | Yes | — | Gemini API key |
| `SLACK_BOT_TOKEN` | Yes (Slack) | — | Slack Bot User OAuth Token (`xoxb-...`) |
| `SLACK_APP_TOKEN` | Yes (Slack) | — | Slack App-Level Token (`xapp-...`) for Socket Mode |
| `ORION_MODEL` | No | `google_genai:gemini-2.5-flash` | LangChain model identifier |
| `SLACK_ALLOWED_USER_IDS` | No | unset (any user) | Comma-separated Slack user IDs allowed to invoke Orion |
| `SLACK_ALLOWED_CHANNEL_IDS` | No | unset (any channel) | Comma-separated Slack channel IDs allowed to invoke Orion |
| `ORION_HEALTH_PORT` | No | `8080` | Port for `/healthz` and `/readyz` probes (`0` disables) |
| `ORION_LOG_LEVEL` | No | `INFO` | Python log level |

Run locally in Socket Mode:

```sh
export GOOGLE_API_KEY="your-gemini-api-key"
export SLACK_BOT_TOKEN="xoxb-..."
export SLACK_APP_TOKEN="xapp-..."
python -m orion.slack_bot
```

## Container & CI/CD

The `Dockerfile` packages Orion with a matching `amd64`/`arm64` `kubectl` binary
running as non-root user `10001`. Pushing to `main` runs unit tests and pushes a
multi-arch image (`linux/amd64,linux/arm64`) to `ghcr.io/brar-karamjit/orion:latest`
via `.github/workflows/ci.yml`.

Kubernetes/Argo CD manifests (read-only RBAC, ExternalSecret, and `worker1`
Deployment) live in `devops_tools/argocd-apps/orion/`.

## Security and access

- Locally, Orion uses the current `kubectl` context. In Kubernetes, it uses its
  mounted read-only `ServiceAccount` (`orion-readonly` ClusterRole).
- Prompts and Kubernetes tool output, including pod logs, events, and resource
  descriptions, are sent to the configured model provider. These can contain
  sensitive information; only use Orion with data you are permitted to share.
  Secret and ConfigMap resources are intentionally excluded both in code and in
  RBAC.
- Node and pod metrics require a working Kubernetes Metrics API, typically
  provided by Metrics Server.
- Tool errors and timeouts are returned to the agent; unavailable metrics or
  denied access should not be interpreted as a healthy cluster.

Additional integrations can be added as tools to a dedicated subagent in
`orion/agent.py`.

## Tests

```sh
python -m unittest discover -s tests -v
```

The tests mock `kubectl` and Slack handlers and do not contact a cluster, Slack,
or model provider.
