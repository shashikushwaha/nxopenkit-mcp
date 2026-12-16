import os
import subprocess

from mcp.server import MCPServer

mcp = MCPServer("NXOpenKit")

# env = os.environ.copy()

# nx_root = r"C:\Program Files\Siemens\NX2007"

# env["PYTHONPATH"] = (
#     rf"{nx_root}\NXBIN\python;"
#     + env.get("PYTHONPATH", "")
# )

# env["UGII_ENV_FILE"] = rf"{nx_root}\ugii_env.dat"

# env["PATH"] = (
#     rf"{nx_root}\NXBIN;"
#     + env.get("PATH", "")
# )

@mcp.tool()
def nx_version() -> str:
    """Get NXOpenKit version."""

    result = subprocess.run(
        [
            r"C:\Users\shash.DESKTOP-1PD653P\.conda\envs\test-nxopenkit\python.exe",
            "bridge_version.py"
        ],
        env=env,
        capture_output=True,
        text=True
    )

    return (
        f"stdout:\n{result.stdout}\n\n"
        f"stderr:\n{result.stderr}\n\n"
        f"returncode: {result.returncode}"
    )