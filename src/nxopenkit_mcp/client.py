"""Loopback client for the resident NX bridge."""

import json
import os
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Optional

from .config import load_config


class BridgeClient:
    def __init__(self) -> None:
        self.config = load_config()
        self._process: Optional[subprocess.Popen] = None
        self._lock = threading.Lock()

    def _is_ready(self) -> bool:
        try:
            with socket.create_connection(
                (self.config["host"], self.config["port"]), timeout=0.25
            ):
                return True
        except OSError:
            return False

    def _journal_path(self) -> Path:
        return Path(__file__).parent / "resources" / "interactive_nxopenkit.py"

    def _batch_bridge_path(self) -> Path:
        return Path(__file__).parent / "resources" / "batch_bridge.py"

    def ensure_running(self) -> str:
        with self._lock:
            if self._is_ready():
                return ""

            mode = self.config["mode"]
            if mode == "interactive_python":
                return (
                    "NXOpenKit interactive bridge is not running on {host}:{port}. "
                    "In NX, use Tools > Journal > Play (Alt+F8) and run {journal}."
                ).format(
                    host=self.config["host"],
                    port=self.config["port"],
                    journal=self._journal_path(),
                )
            if mode in ("interactive", "csharp_gui"):
                return (
                    "Interactive NX bridge is not running on {host}:{port}. "
                    "Load your configured NX Open .NET bridge in NX."
                ).format(host=self.config["host"], port=self.config["port"])
            if mode != "batch":
                return "Unsupported bridge mode: {}".format(mode)

            executable = self.config.get("python_executable")
            nx_root = self.config.get("nx_root")
            if not executable:
                return (
                    "Batch mode requires NXOPENKIT_PYTHON or python_executable "
                    "in {}. Set it to a Python executable compatible with NXOpen."
                ).format(os.environ.get("NXOPENKIT_CONFIG", "the config file"))
            if not nx_root:
                return "Batch mode requires nx_root in the NXOpenKit MCP config."

            env = os.environ.copy()
            nx_root = str(nx_root)
            env["UGII_BASE_DIR"] = nx_root
            env["UGII_ENV_FILE"] = os.path.join(nx_root, "ugii_env.dat")
            nx_python_path = os.path.join(nx_root, "NXBIN", "python")
            search_paths = [self.config.get("nxopenkit_site_packages"), nx_python_path,
                            env.get("PYTHONPATH")]
            env["PYTHONPATH"] = os.pathsep.join(path for path in search_paths if path)
            env["PATH"] = os.path.join(nx_root, "NXBIN") + os.pathsep + env.get("PATH", "")
            env["NXOPENKIT_HOST"] = self.config["host"]
            env["NXOPENKIT_PORT"] = str(self.config["port"])

            try:
                if self._process is None or self._process.poll() is not None:
                    self._process = subprocess.Popen(
                        [str(executable), str(self._batch_bridge_path())],
                        cwd=str(self._batch_bridge_path().parent),
                        env=env,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
            except OSError as exc:
                return "Could not start the NX batch bridge: {}".format(exc)

            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                if self._is_ready():
                    return ""
                if self._process.poll() is not None:
                    return "NX batch bridge exited during startup (code {}).".format(
                        self._process.returncode
                    )
                time.sleep(0.25)
            return "NX batch bridge did not start on {}:{} within 15 seconds".format(
                self.config["host"], self.config["port"]
            )

    def send(self, command: str, rpc_id=None, **parameters: Any) -> str:
        import uuid
        from .resources.bridge_protocol import bridge_token, read_message, PROTOCOL_VERSION
        rid = rpc_id or uuid.uuid4().hex
        error = self.ensure_running()
        if error:
            raise RuntimeError(error)
        request = dict(protocol_version=PROTOCOL_VERSION, token=bridge_token(),
                       request_id=rid, command=command, parameters=parameters)
        try:
            with socket.create_connection((self.config["host"], self.config["port"]), timeout=10) as client:
                client.settimeout(self.config["timeout"] + 10)
                client.sendall((json.dumps(request) + "\n").encode("utf-8"))
                response = read_message(client, max_bytes=16 * 1024 * 1024)
        except (OSError, ValueError) as exc:
            raise RuntimeError(json.dumps({"success": False, "operation": command,
                "request_id": rid, "status": "unknown", "error": {
                "code": "transport_error", "message": "Check operation status before retrying: " + str(exc)}})) from exc
        if not response.get("success"):
            raise RuntimeError(json.dumps(response))
        return json.dumps(response, ensure_ascii=False, indent=2)
