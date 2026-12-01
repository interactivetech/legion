"""Optional native Pi regression: LEGION_PI_CLI points to its installed CLI JS."""

import json
import os
import shlex
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from legion.harbor.harnesses.pi import HF_CHAT_EXTENSION, timeout_setup


@pytest.mark.skipif(
    not os.environ.get("LEGION_PI_CLI"), reason="native Pi not configured"
)
@pytest.mark.parametrize(
    "extension, expected_role", [(False, "developer"), (True, "system")]
)
@pytest.mark.parametrize("effort", ["minimal", "low"])
def test_native_pi_reasoning_request(tmp_path, extension, expected_role, effort):
    requests = []
    headers = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            headers.append(self.headers)
            requests.append(
                json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            chunk = {
                "id": "test",
                "object": "chat.completion.chunk",
                "created": 0,
                "model": "test-model",
                "choices": [
                    {
                        "index": 0,
                        "delta": {"role": "assistant", "content": "OK"},
                        "finish_reason": "stop",
                    }
                ],
            }
            self.wfile.write(f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n".encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        config = tmp_path / "config"
        config.mkdir()
        (config / "models.json").write_text(
            json.dumps(
                {
                    "providers": {
                        "harbor-endpoint": {
                            "baseUrl": f"http://127.0.0.1:{server.server_port}/v1",
                            "apiKey": "fake-key",
                            "api": "openai-completions",
                            "models": [{"id": "test-model", "reasoning": True,
                                        "contextWindow": 262144, "maxTokens": 32768}],
                        }
                    }
                }
            )
        )
        if extension:
            extensions = config / "extensions"
            extensions.mkdir()
            (extensions / "legion-hf.js").write_text(HF_CHAT_EXTENSION)
        subprocess.run(shlex.split(timeout_setup(1200, config)), check=True, timeout=10)
        result = subprocess.run(
            [
                "node",
                os.environ["LEGION_PI_CLI"],
                "--print",
                "--mode",
                "json",
                "--no-session",
                "--no-tools",
                "--provider",
                "harbor-endpoint",
                "--model",
                "test-model",
                "--thinking",
                effort,
                "Reply OK.",
            ],
            cwd=tmp_path,
            env={
                "PATH": os.environ["PATH"],
                "HOME": str(tmp_path),
                "PI_CODING_AGENT_DIR": str(config),
            },
            capture_output=True,
            text=True,
            timeout=45,
        )
        assert result.returncode == 0, result.stderr + result.stdout
        assert len(requests) == 1
        assert headers[0]["X-Stainless-Timeout"] == "1200"
        payload = requests[0]
        assert payload["messages"][0]["role"] == expected_role
        assert payload["messages"][-1] == {
            "role": "user",
            "content": [{"type": "text", "text": "Reply OK."}],
        }
        assert payload["reasoning_effort"] == effort
        assert payload.get("max_completion_tokens", payload.get("max_tokens")) == 32768
        events = [
            json.loads(line)
            for line in result.stdout.splitlines()
            if line.startswith("{")
        ]
        messages = [
            event["message"] for event in events if event["type"] == "message_end"
        ]
        assert messages[-1]["content"] == [{"type": "text", "text": "OK"}]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
