"""Start the sibling virtual services, run a suite and stop our own processes."""

import argparse
import os
import shutil
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent


def listening(port: int) -> bool:
    with socket.socket() as sock:
        sock.settimeout(0.3)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def wait_for_health(proc: subprocess.Popen[bytes], port: int, timeout: float = 30) -> bool:
    url = f"http://127.0.0.1:{port}/health"
    deadline = time.monotonic() + timeout
    with httpx.Client(trust_env=False) as client:
        while proc.poll() is None and (remaining := deadline - time.monotonic()) > 0:
            try:
                if client.get(url, timeout=min(1.0, remaining)).status_code == 200:
                    return True
            except httpx.RequestError:
                pass
            time.sleep(0.2)
    return False


@contextmanager
def service(name: str, config: str, port: int) -> Iterator[None]:
    exe = shutil.which(name)
    if not exe:
        raise RuntimeError(f"{name} missing from PATH")
    path = (ROOT.parent / config).resolve(strict=True)
    logfile = ROOT / "artifacts" / f"{name}.log"
    logfile.parent.mkdir(exist_ok=True)
    with logfile.open("w") as log:
        proc = subprocess.Popen(
            [exe, "serve", "--config", str(path)],
            cwd=ROOT,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            if not wait_for_health(proc, port):
                raise RuntimeError(f"{name} failed to start, see {logfile}")
            yield
        finally:
            if proc.poll() is None:
                if os.name == "nt":
                    subprocess.run(
                        ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        check=False,
                    )
                else:
                    proc.terminate()
                proc.wait(timeout=10)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", default="standard")
    args = parser.parse_args()
    for port in (8760, 8761, 8770):
        if listening(port):
            raise RuntimeError(
                f"Port {port} already in use. Stop the service or run loom-eval directly."
            )
    with ExitStack() as stack:
        stack.enter_context(
            service("virtual-loom", "virtual-loom-3d/config/virtual_rack.yaml", 8770)
        )
        stack.enter_context(
            service("loom-gateway", "loom-gateway/config/presets/virtual.yaml", 8760)
        )
        with httpx.Client(trust_env=False) as client:
            status = (
                client.get("http://127.0.0.1:8760/api/v1/racks/rack_01/status")
                .raise_for_status()
                .json()
            )
        if status.get("driver") != "virtual" or status.get("state") != "idle":
            raise RuntimeError(f"Expected idle virtual rack, received {status}")
        print("rack_01 · virtual · idle", flush=True)
        return subprocess.call(
            [
                sys.executable,
                "-c",
                "from loom_eval.cli import app; app()",
                "run",
                "--preset",
                "virtual",
                "--suite",
                args.suite,
            ],
            cwd=ROOT,
        )


if __name__ == "__main__":
    sys.exit(main())
