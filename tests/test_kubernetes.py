import subprocess
import unittest
from unittest.mock import patch

from orion.kubernetes import (
    describe_resource,
    list_resources,
    pod_logs,
    resource_usage,
)


class KubernetesToolsTests(unittest.TestCase):
    @patch("orion.kubernetes.subprocess.run")
    def test_list_namespaced_and_cluster_resources(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, "ok", "")
        self.assertEqual(list_resources("pods"), "ok")
        self.assertEqual(
            run.call_args.args[0],
            ["kubectl", "--request-timeout=15s", "get", "pods", "--all-namespaces"],
        )
        list_resources("nodes")
        self.assertEqual(
            run.call_args.args[0], ["kubectl", "--request-timeout=15s", "get", "nodes"]
        )

    @patch("orion.kubernetes.subprocess.run")
    def test_describe_logs_and_metrics(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, "ok", "")
        describe_resource("pods", "web-123", "home")
        self.assertEqual(
            run.call_args.args[0],
            ["kubectl", "--request-timeout=15s", "describe", "pods", "web-123",
             "--namespace", "home"],
        )
        pod_logs("web-123", "home", "web", True)
        self.assertEqual(
            run.call_args.args[0],
            ["kubectl", "--request-timeout=15s", "logs", "web-123",
             "--namespace", "home", "--tail=100", "--container", "web", "--previous"],
        )
        resource_usage("pods", "home")
        self.assertEqual(
            run.call_args.args[0],
            ["kubectl", "--request-timeout=15s", "top", "pods", "--namespace", "home"],
        )

    @patch("orion.kubernetes.subprocess.run")
    def test_rejects_unsafe_arguments_and_cluster_namespace(self, run):
        for action in (
            lambda: list_resources("secrets"),
            lambda: describe_resource("pods", "--all-namespaces", "home"),
            lambda: pod_logs("web", "home;echo bad"),
            lambda: resource_usage("nodes", "home"),
        ):
            with self.subTest(action=action), self.assertRaises(ValueError):
                action()
        run.assert_not_called()

    @patch("orion.kubernetes.subprocess.run")
    def test_errors_timeouts_and_truncation_are_explicit(self, run):
        run.return_value = subprocess.CompletedProcess([], 1, "", "forbidden")
        self.assertIn("failed (exit 1):\nforbidden", list_resources("nodes"))
        run.side_effect = subprocess.TimeoutExpired("kubectl", 20)
        self.assertIn("timed out", list_resources("nodes"))
        run.side_effect = FileNotFoundError()
        self.assertIn("not found", list_resources("nodes"))
        run.side_effect = None
        run.return_value = subprocess.CompletedProcess([], 0, "x" * 20001, "")
        self.assertTrue(list_resources("nodes").endswith("[Output truncated.]"))


if __name__ == "__main__":
    unittest.main()
