"""No-network checks for OpenAI-compatible providers, including Gemini."""
from __future__ import annotations

import base64
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent.llm import LLM


class FakeResponse:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return self.payload


class TestOpenAICompatibleBackend(unittest.TestCase):
    def fake_payload(self):
        return {"model": "gemini-4-hydrogen", "choices": [{"message": {"content": "ok"}}],
                "usage": {"prompt_tokens": 2, "completion_tokens": 1, "total_tokens": 3}}

    @patch.dict(os.environ, {
        "ORCHESTRATE_LLM_BACKEND": "openai",
        "LLM_API_KEY": "unit-test-placeholder",
        "LLM_BASE_URL": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "LLM_MODEL": "gemini-4-hydrogen",
    })
    @patch("agent.llm.urllib.request.urlopen")
    def test_gemini_chat_uses_compatible_endpoint_and_bearer_auth(self, mock_urlopen):
        mock_urlopen.return_value = FakeResponse(self.fake_payload())
        answer = LLM().chat("system", "question", tag="test")

        self.assertEqual(answer, "ok")
        request = mock_urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions")
        self.assertEqual(request.get_header("Authorization"), "Bearer unit-test-placeholder")
        body = json.loads(request.data.decode("utf-8"))
        self.assertEqual(body["model"], "gemini-4-hydrogen")
        self.assertEqual(body["messages"], [
            {"role": "system", "content": "system"},
            {"role": "user", "content": [{"type": "text", "text": "question"}]},
        ])
        mock_urlopen.assert_called_once()

    @patch.dict(os.environ, {
        "ORCHESTRATE_LLM_BACKEND": "openai",
        "LLM_API_KEY": "unit-test-placeholder",
        "LLM_BASE_URL": "https://generativelanguage.googleapis.com/v1beta/openai",
        "LLM_MODEL": "gemini-4-hydrogen",
    })
    @patch("agent.llm.urllib.request.urlopen")
    def test_gemini_image_payload_uses_data_url(self, mock_urlopen):
        mock_urlopen.return_value = FakeResponse(self.fake_payload())
        with tempfile.TemporaryDirectory() as temp:
            image = Path(temp) / "sample.jpg"
            image.write_bytes(b"image-bytes-for-test")
            answer = LLM().chat("inspect", "describe", images=(str(image),))

        self.assertEqual(answer, "ok")
        request = mock_urlopen.call_args.args[0]
        body = json.loads(request.data.decode("utf-8"))
        user_content = body["messages"][1]["content"]
        self.assertEqual(user_content[0], {"type": "text", "text": "describe"})
        image_url = user_content[1]["image_url"]["url"]
        encoded = base64.b64encode(b"image-bytes-for-test").decode("ascii")
        self.assertEqual(image_url, f"data:image/jpeg;base64,{encoded}")
        mock_urlopen.assert_called_once()


if __name__ == "__main__":
    unittest.main()
