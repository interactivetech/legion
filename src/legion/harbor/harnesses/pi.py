"""Native Pi request settings and Hugging Face chat compatibility."""

import json
import shlex
from pathlib import Path

from harbor.trial.hooks import TrialEvent

# Harbor 0.25 writes models.json after AGENT_START and does not expose Pi's
# supportsDeveloperRole setting. Use Pi's native extension hook instead.
PI_CONFIG_DIR = "/tmp/harbor-pi-agent"
HF_CHAT_EXTENSION = """export default function (pi) {
  pi.on("before_provider_request", (event) => {
    const payload = event.payload;
    if (!Array.isArray(payload?.messages)) return;
    return {
      ...payload,
      messages: payload.messages.map((message) =>
        message.role === "developer" ? { ...message, role: "system" } : message
      ),
    };
  });
}
"""


def timeout_setup(seconds, directory=PI_CONFIG_DIR):
    """Merge Pi 1.5's HTTP idle and SDK request limits without discarding settings."""
    script = (
        'const fs = require("node:fs"); '
        f'const dir = {json.dumps(str(directory))}; '
        'fs.mkdirSync(dir, {recursive: true}); '
        'const path = dir + "/settings.json"; '
        'const settings = fs.existsSync(path) ? JSON.parse(fs.readFileSync(path, "utf8")) : {}; '
        f'settings.httpIdleTimeoutMs = {seconds * 1000}; '
        'settings.retry ??= {}; settings.retry.provider ??= {}; '
        f'settings.retry.provider.timeoutMs = {seconds * 1000}; '
        'fs.writeFileSync(path, JSON.stringify(settings), {mode: 0o600});'
    )
    # Harbor installs Node through NVM and sources it in Pi's launcher. AGENT_START
    # hooks run in a separate shell, before that launcher has initialized PATH.
    command = (
        'if [ -s "${NVM_DIR:-$HOME/.nvm}/nvm.sh" ]; then '
        '. "${NVM_DIR:-$HOME/.nvm}/nvm.sh" || exit; fi; '
        f"exec node -e {shlex.quote(script)}"
    )
    return f"bash -c {shlex.quote(command)}"


def attach_pi_setup(trial, inference):
    """`inference`: the agent's block (legion.models.Inference)."""
    hf_chat = inference.hf_router is not None and inference.reasoning_effort not in (None, "off")
    if not hf_chat and inference.request_timeout_seconds is None:
        return

    prepared = False

    async def prepare_pi(event):
        nonlocal prepared
        if prepared:
            return
        directory = f"{PI_CONFIG_DIR}/extensions"
        commands = []
        if hf_chat:
            commands.append(f"mkdir -p {directory} && printf %s {shlex.quote(HF_CHAT_EXTENSION)} "
                            f"> {directory}/legion-hf.js")
        if inference.request_timeout_seconds is not None:
            commands.append(timeout_setup(inference.request_timeout_seconds))
        await trial.agent.exec_as_agent(
            trial.agent_environment, " && ".join(commands), timeout_sec=30,
        )
        prepared = True

    trial.add_hook(TrialEvent.AGENT_START, prepare_pi)


def terminal_pi_error(path: Path, max_turns: int | None = None) -> str | None:
    """Read native Pi events without treating recovered errors as failures."""
    if not path.is_file():
        return None
    last = None
    completed_turns = 0
    turns_before_last = 0
    with path.open(encoding="utf-8", errors="replace") as stream:
        for line in stream:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            if event.get("type") == "turn_end":
                completed_turns += 1
            if event.get("type") != "message_end":
                continue
            message = event.get("message")
            if isinstance(message, dict) and message.get("role") == "assistant":
                last = message
                turns_before_last = completed_turns
    # Harbor's turn-budget extension aborts the next request after the last turn.
    if (
        last
        and max_turns is not None
        and turns_before_last >= max_turns
        and last.get("errorMessage") == "This operation was aborted"
        and not last.get("content")
    ):
        return None
    if last and (last.get("errorMessage") or last.get("stopReason") == "error"):
        return str(last.get("errorMessage") or "Pi ended with a provider error")
    return None
