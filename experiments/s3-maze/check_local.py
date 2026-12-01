"""Run pinned dataset checks with host port-collision recovery; no model calls."""

import importlib.util
import socket
import sys
from pathlib import Path


def free_port():
    # The checker probes loopback, while its child service binds every IPv4 address.
    with socket.socket() as listener:
        listener.bind(("0.0.0.0", 0))
        return listener.getsockname()[1]


def main(dataset):
    path = dataset.resolve() / "check.py"
    spec = importlib.util.spec_from_file_location("maze_dataset_check", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    module.free_port = free_port
    original_start = module.Service.start

    def start(service):
        # Port selection and subprocess bind cannot be atomic in this dataset API.
        # Retry only the child's explicit EADDRINUSE failure; retain all other errors.
        for attempt in range(5):
            try:
                original_start(service)
                return
            except RuntimeError as exc:
                if "[Errno 98] Address already in use" not in str(exc):
                    raise
                process = service.process
                if process.poll() is None:
                    process.terminate()
                process.wait(timeout=10)
                process.stderr.close()
                if attempt == 4:
                    raise
                service.port = free_port()
                service.url = f"http://127.0.0.1:{service.port}"
                service.env["MAZE_PORT"] = str(service.port)
                print(f"Dataset check: port collision; retry {attempt + 1}/4 "
                      f"on port {service.port}", flush=True)

    module.Service.start = start
    sys.argv = [str(path), "--env", "none"]
    return module.main()


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1])))
