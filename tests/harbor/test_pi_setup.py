import json
import os
import shlex
import shutil
import subprocess
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from harbor.trial.hooks import TrialEvent

from legion.harbor.harnesses.pi import (
    HF_CHAT_EXTENSION,
    PI_CONFIG_DIR,
    attach_pi_setup,
    timeout_setup,
)
from legion.models import Inference


def make_trial():
    hooks = {}
    return SimpleNamespace(
        agent=SimpleNamespace(exec_as_agent=AsyncMock()),
        agent_environment=object(),
        add_hook=lambda event, callback: hooks.setdefault(event, callback),
        hooks=hooks,
    )


async def test_hf_reasoning_installs_extension_once():
    trial = make_trial()
    attach_pi_setup(trial, Inference(reasoning_effort="low"))
    prepare = trial.hooks[TrialEvent.AGENT_START]
    await prepare(None)
    await prepare(None)
    trial.agent.exec_as_agent.assert_awaited_once()
    args, kwargs = trial.agent.exec_as_agent.call_args
    assert args[0] is trial.agent_environment
    assert f"{PI_CONFIG_DIR}/extensions/legion-hf.js" in args[1]
    assert HF_CHAT_EXTENSION in args[1]
    assert kwargs["timeout_sec"] == 30


async def test_setup_failure_propagates():
    trial = make_trial()
    attach_pi_setup(trial, Inference(reasoning_effort="low"))
    trial.agent.exec_as_agent.side_effect = RuntimeError("setup failed")
    prepare = trial.hooks[TrialEvent.AGENT_START]
    with pytest.raises(RuntimeError, match="setup failed"):
        await prepare(None)
    trial.agent.exec_as_agent.assert_awaited_once()


@pytest.mark.parametrize(
    "overrides",
    [
        {"reasoning_effort": None},
        {"reasoning_effort": "off"},
        {"urls": ["https://api.example.com/v1"]},
        {"urls": ["https://router.huggingface.co.example.com/v1"]},
    ],
)
def test_other_connections_need_no_extension(overrides):
    trial = make_trial()
    inference = Inference(**{"reasoning_effort": "low", **overrides})
    attach_pi_setup(trial, inference)
    assert not trial.hooks


@pytest.mark.parametrize("recovered", [False, True])
def test_terminal_pi_error_ignores_noise_and_recovered_errors(tmp_path, recovered):
    from legion.harbor.harnesses.pi import terminal_pi_error

    path = tmp_path / "pi.txt"
    events = [
        {
            "type": "message_end",
            "message": {
                "role": "assistant",
                "stopReason": "error",
                "errorMessage": "Connection error.",
            },
        }
    ]
    if recovered:
        events.append(
            {
                "type": "message_end",
                "message": {"role": "assistant", "stopReason": "stop", "content": []},
            }
        )
    path.write_text("console noise\n[]\n" + "\n".join(map(json.dumps, events)))
    assert terminal_pi_error(path) == (None if recovered else "Connection error.")


@pytest.mark.parametrize(
    "completed,expected", [(1, "This operation was aborted"), (2, None)]
)
def test_only_expected_turn_budget_abort_is_normal(tmp_path, completed, expected):
    from legion.harbor.harnesses.pi import terminal_pi_error

    path = tmp_path / "pi.txt"
    events = [{"type": "turn_end"}] * completed + [
        {
            "type": "message_end",
            "message": {
                "role": "assistant",
                "content": [],
                "stopReason": "error",
                "errorMessage": "This operation was aborted",
            },
        }
    ]
    path.write_text("\n".join(map(json.dumps, events)))
    assert terminal_pi_error(path, max_turns=2) == expected
    assert terminal_pi_error(path) == "This operation was aborted"


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("nvm_only", [False, True])
def test_timeout_setup_preserves_existing_pi_settings(tmp_path, existing, nvm_only):
    path = tmp_path / "settings.json"
    original = {"theme": "dark", "retry": {"enabled": False, "provider": {"maxRetries": 1}}}
    if existing:
        path.write_text(json.dumps(original))
    env = dict(os.environ)
    if nvm_only:
        # Fake only the external NVM installation; run a real shell and real Node.
        shell_bin = tmp_path / "shell-bin"
        shell_bin.mkdir()
        (shell_bin / "bash").symlink_to(shutil.which("bash"))
        nvm_dir = tmp_path / "nvm"
        node_bin = nvm_dir / "bin"
        node_bin.mkdir(parents=True)
        (node_bin / "node").symlink_to(shutil.which("node"))
        (nvm_dir / "nvm.sh").write_text(f"export PATH={shlex.quote(str(node_bin))}:$PATH\n")
        env.update(PATH=str(shell_bin), NVM_DIR=str(nvm_dir))
        assert shutil.which("node", path=env["PATH"]) is None
    subprocess.run(shlex.split(timeout_setup(1200, tmp_path)), env=env, check=True, timeout=10)
    settings = json.loads(path.read_text())
    assert settings["httpIdleTimeoutMs"] == 1200000
    assert settings["retry"]["provider"]["timeoutMs"] == 1200000
    if existing:
        assert settings["theme"] == "dark"
        assert settings["retry"]["enabled"] is False
        assert settings["retry"]["provider"]["maxRetries"] == 1
