"""Read-only Kubernetes diagnostic tools."""

import re
import subprocess
from typing import Literal, Optional

Resource = Literal[
    "nodes", "namespaces", "pods", "deployments", "daemonsets", "statefulsets",
    "replicasets", "services", "endpoints", "ingresses", "jobs", "cronjobs",
    "events", "persistentvolumeclaims", "persistentvolumes",
    "horizontalpodautoscalers", "networkpolicies",
]

RESOURCES = {
    "nodes", "namespaces", "pods", "deployments", "daemonsets", "statefulsets",
    "replicasets", "services", "endpoints", "ingresses", "jobs", "cronjobs",
    "events", "persistentvolumeclaims", "persistentvolumes",
    "horizontalpodautoscalers", "networkpolicies",
}
CLUSTER_RESOURCES = {"nodes", "namespaces", "persistentvolumes"}
NAME_PATTERN = re.compile(r"[a-z0-9](?:[-a-z0-9.]*[a-z0-9])?\Z")
OUTPUT_LIMIT = 20000


def _validate_name(value: str, label: str) -> None:
    if len(value) > 253 or not NAME_PATTERN.fullmatch(value):
        raise ValueError(f"Invalid Kubernetes {label}: {value!r}")


def _validate_resource(resource: str, namespace: Optional[str]) -> None:
    if resource not in RESOURCES:
        raise ValueError(f"Unsupported Kubernetes resource: {resource!r}")
    if namespace is not None:
        _validate_name(namespace, "namespace")
        if resource in CLUSTER_RESOURCES:
            raise ValueError(f"{resource} is cluster-scoped; omit the namespace")


def _run_kubectl(args: list[str]) -> str:
    try:
        result = subprocess.run(
            ["kubectl", "--request-timeout=15s", *args],
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=20,
            check=False,
        )
    except FileNotFoundError:
        return "kubectl failed: executable not found. Install kubectl and check PATH."
    except subprocess.TimeoutExpired:
        return "kubectl failed: command timed out after 20 seconds."
    except OSError as exc:
        return f"kubectl failed to start: {exc}"

    output = result.stdout
    if result.stderr:
        output += ("\n" if output else "") + result.stderr
    if len(output) > OUTPUT_LIMIT:
        output = output[:OUTPUT_LIMIT] + "\n[Output truncated.]"
    if result.returncode:
        return f"kubectl failed (exit {result.returncode}):\n{output.strip()}"
    return output.strip() or "kubectl succeeded with no output."


def list_resources(resource: Resource, namespace: Optional[str] = None) -> str:
    """List Kubernetes resources. Omit namespace to list across all namespaces."""
    _validate_resource(resource, namespace)
    args = ["get", resource]
    if namespace is not None:
        args += ["--namespace", namespace]
    elif resource not in CLUSTER_RESOURCES:
        args.append("--all-namespaces")
    return _run_kubectl(args)


def describe_resource(
    resource: Resource, name: str, namespace: Optional[str] = None
) -> str:
    """Describe a named resource. For namespaced resources, provide its namespace."""
    _validate_resource(resource, namespace)
    _validate_name(name, "resource name")
    args = ["describe", resource, name]
    if namespace is not None:
        args += ["--namespace", namespace]
    return _run_kubectl(args)


def pod_logs(
    pod: str, namespace: str, container: Optional[str] = None, previous: bool = False
) -> str:
    """Get the last 100 log lines for a pod, optionally for a container or previous run."""
    _validate_name(pod, "pod name")
    _validate_name(namespace, "namespace")
    args = ["logs", pod, "--namespace", namespace, "--tail=100"]
    if container is not None:
        _validate_name(container, "container name")
        args += ["--container", container]
    if previous:
        args.append("--previous")
    return _run_kubectl(args)


def resource_usage(
    resource: Literal["nodes", "pods"], namespace: Optional[str] = None
) -> str:
    """Show node or pod CPU and memory usage; pod usage defaults to all namespaces."""
    if resource not in {"nodes", "pods"}:
        raise ValueError(f"Unsupported metrics resource: {resource!r}")
    _validate_resource(resource, namespace)
    args = ["top", resource]
    if namespace is not None:
        args += ["--namespace", namespace]
    elif resource == "pods":
        args.append("--all-namespaces")
    return _run_kubectl(args)
