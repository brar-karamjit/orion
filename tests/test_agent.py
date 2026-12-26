import subprocess
import unittest
from unittest.mock import patch

from deepagents import create_deep_agent
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage

from orion.agent import create_orion


class ToolCallingFakeModel(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


class AgentTests(unittest.TestCase):
    @patch("orion.agent.create_deep_agent")
    def test_default_and_configured_models(self, create_agent):
        with patch.dict("os.environ", {}, clear=True):
            create_orion()
            self.assertEqual(
                create_agent.call_args.kwargs["model"], "google_genai:gemini-2.5-flash"
            )
        with patch.dict("os.environ", {"ORION_MODEL": "google_genai:custom-model"}):
            create_orion()
            self.assertEqual(
                create_agent.call_args.kwargs["model"], "google_genai:custom-model"
            )
            self.assertNotIn("checkpointer", create_agent.call_args.kwargs)

        marker = object()
        create_orion(checkpointer=marker)
        self.assertIs(create_agent.call_args.kwargs["checkpointer"], marker)

    @patch("orion.kubernetes.subprocess.run")
    def test_orion_delegates_to_kubernetes_engineer(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, "node-1 Ready", "")
        model = ToolCallingFakeModel(
            responses=[
                AIMessage(content="", tool_calls=[{
                    "name": "task",
                    "args": {
                        "description": "Check node health",
                        "subagent_type": "kubernetes-engineer",
                    },
                    "id": "delegate",
                }]),
                AIMessage(content="", tool_calls=[{
                    "name": "list_resources",
                    "args": {"resource": "nodes"},
                    "id": "check-nodes",
                }]),
                AIMessage(content="node-1 is Ready."),
                AIMessage(content="The node is Ready."),
            ]
        )

        def create_with_fake_model(**kwargs):
            kwargs["model"] = model
            return create_deep_agent(**kwargs)

        with patch("orion.agent.create_deep_agent", side_effect=create_with_fake_model):
            agent = create_orion()
            result = agent.invoke(
                {"messages": [{"role": "user", "content": "Check node health"}]}
            )

        self.assertEqual(result["messages"][-1].text, "The node is Ready.")
        self.assertEqual(
            run.call_args.args[0], ["kubectl", "--request-timeout=15s", "get", "nodes"]
        )


if __name__ == "__main__":
    unittest.main()
