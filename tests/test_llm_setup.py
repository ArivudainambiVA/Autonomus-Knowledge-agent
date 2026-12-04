"""LLM setup: the model is optional, so the system runs (with template replies) when no API key is configured."""
import os
import unittest
from unittest import mock

from langchain_openai import ChatOpenAI

from agentic.agents.resolution_agent import build_llm


class LlmSetupTests(unittest.TestCase):
    def test_no_api_key_means_template_replies_only(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("OPENAI_API_KEY", None)
            self.assertIsNone(build_llm())

    def test_api_key_builds_the_configured_chat_model_without_a_network_call(self):
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test-not-a-real-key"}):
            llm = build_llm()
        self.assertIsInstance(llm, ChatOpenAI)
        self.assertEqual(llm.temperature, 0)
