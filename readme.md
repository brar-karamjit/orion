# Orion

Orion is a Python Deep Agent that delegates Kubernetes health checks and
troubleshooting to a Kubernetes engineer subagent. Its tools use `kubectl` and
are read-only: they can list and describe common resources, inspect recent pod
logs, and query node or pod metrics. They cannot execute arbitrary commands or
modify the cluster.

## Setup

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
Each invocation is a separate conversation.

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

## Security and access

- Orion uses the current `kubectl` context and credentials. Confirm the
  context before running it and use Kubernetes RBAC to limit its access.
  Depending on your RBAC configuration, some checks may be denied.
- Prompts and Kubernetes tool output, including pod logs, events, and resource
  descriptions, are sent to the configured model provider. These can contain
  sensitive information; only use Orion with data you are permitted to share.
  Secret and ConfigMap resources are intentionally not exposed by the tools.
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

The tests mock `kubectl` and do not contact a cluster or model provider.
