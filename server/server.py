# server.py
import os
import subprocess
from pathlib import Path
import socket
import json
import time
from mcp.server import MCPServer

env = os.environ.copy()
mcp = MCPServer("NXOpenKit")

nx_root = r"C:\Program Files\Siemens\NX2007"

env["PYTHONPATH"] = (
    rf"{nx_root}\NXBIN\python;"
    + env.get("PYTHONPATH", "")
)

env["UGII_ENV_FILE"] = rf"{nx_root}\ugii_env.dat"

env["PATH"] = (
    rf"{nx_root}\NXBIN;"
    + env.get("PATH", "")
)

PYTHON38 = r"C:\Users\shash.DESKTOP-1PD653P\.conda\envs\test-nxopenkit\python.exe"
BRIDGE_DIR = Path(__file__).resolve().parent.parent / "bridge"

BRIDGE_PROCESS = None


def send_to_bridge(command: str, **kwargs) -> str:
    """Send a command to the NXOpenKit bridge."""

    request = {
        "command": command,
        "parameters": kwargs
    }

    try:
        startup_error = ensure_bridge_running()
        if startup_error:
            return "Error: " + startup_error

        with socket.create_connection(
            ("127.0.0.1", 9000),
            timeout=10
        ) as client:

            client.sendall(
                (json.dumps(request) + "\n").encode("utf-8")
            )

            with client.makefile("r", encoding="utf-8") as stream:
                line = stream.readline()
    except (ConnectionRefusedError, socket.timeout, TimeoutError, OSError) as exc:
        return "Error: Cannot connect to NX bridge on 127.0.0.1:9000: {}".format(exc)

    if not line:
        return "Error: NX bridge closed the connection without a response"

    try:
        response = json.loads(line)
    except json.JSONDecodeError as exc:
        return "Error: Invalid response from NX bridge: {}".format(exc)

    if not response.get("success"):
        return "Error: " + response.get(
            "error", "Unknown bridge error"
        )

    return response.get("result", "")

# @mcp.tool()
# def open_part(file_path: str) -> str:
#     """Open an existing Siemens NX part."""
#     return send_to_bridge(
#         "open_part",
#         file_path=file_path
#     )

@mcp.tool()
def create_point(
    x: float,
    y: float,
    z: float
) -> str:
    """Create a point in the current NX work part."""
    return send_to_bridge(
        "create_point",
        x=x,
        y=y,
        z=z
    )


@mcp.tool()
def save_part(file_path: str) -> str:
    """Save the current NX part to the specified location."""
    return send_to_bridge(
        "save_part",
        file_path=file_path
    )

@mcp.tool()
def open_part(file_path  : str) -> str :
    """open the nx part file"""
    result = subprocess.run(
        [
            PYTHON38,
            str(BRIDGE_DIR / "bridge.py"),
            file_path
        ],
        env=env,
        cwd=str(BRIDGE_DIR),
        capture_output=True,
        text=True,
        timeout=60,
    )

    if result.returncode != 0:
        return f"Failed to open part:\n{result.stderr}"

    return result.stdout.strip()

@mcp.tool()
def open_create_save(
    source_file: str,
    x: float,
    y: float,
    z: float,
    destination_file: str,
) -> str:
    """Open a part, create a point, and save it to a new part file."""
    result = subprocess.run(
        [
            PYTHON38,
            str(BRIDGE_DIR / "bridge.py"),
            source_file,
            str(x),
            str(y),
            str(z),
            destination_file,
        ],
        env=env,
        cwd=str(BRIDGE_DIR),
        capture_output=True,
        text=True,
        timeout=60,
    )

    if result.returncode != 0:
        return "Failed: {}".format(result.stderr.strip())

    return result.stdout.strip()


@mcp.tool()
def nxopenkit_version() -> str:
    """Get NXOpenKit version."""

    result = subprocess.run(
        [
            r"C:\Users\shash.DESKTOP-1PD653P\.conda\envs\test-nxopenkit\python.exe",
            "-c",
            "import nxopenkit; print(nxopenkit.__version__)"

        ],
        capture_output=True,
        text=True
    )

    return f"""
    stdout: {result.stdout}
    stderr: {result.stderr}
    returncode: {result.returncode}
    """

def ensure_bridge_running() -> str:
    """Verify that an NX batch session is listening on port 9000."""
    try:
        with socket.create_connection(("127.0.0.1", 9000), timeout=0.5):
            return ""
    except OSError:
        return (
            "NX batch bridge is not listening on 127.0.0.1:9000. "
            "Start bridge/bridge.py from the NX batch session that has NXOpenKit loaded."
        )

if __name__ == "__main__":
    print("Starting MCP server...")
    mcp.run()