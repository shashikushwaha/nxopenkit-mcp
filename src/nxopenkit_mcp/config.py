"""Configuration shared by the MCP sidecar and command line."""

import json
import os
from pathlib import Path
from typing import Any, Dict


DEFAULTS = {
    "mode": "interactive_python",
    "host": "127.0.0.1",
    "port": None,
    "nx_root": os.environ.get("UGII_BASE_DIR"),
    "nxopenkit_site_packages": None,
    "python_executable": None,
    "timeout": 120,
    "file_roots": [],
    "read_only": False,
}


def config_path() -> Path:
    configured = os.environ.get("NXOPENKIT_CONFIG")
    if configured:
        return Path(configured).expanduser()
    app_data = os.environ.get("APPDATA")
    if app_data:
        return Path(app_data) / "nxopenkit-mcp" / "config.json"
    return Path.home() / ".config" / "nxopenkit-mcp" / "config.json"


def load_config() -> Dict[str, Any]:
    path = config_path()
    values = dict(DEFAULTS)
    configured_port = False
    if path.is_file():
        with path.open("r", encoding="utf-8") as stream:
            loaded = json.load(stream)
        if not isinstance(loaded, dict):
            raise ValueError("Configuration must be a JSON object: {}".format(path))
        configured_port = "port" in loaded
        values.update(loaded)

    overrides = {
        "mode": "NXOPENKIT_MODE",
        "host": "NXOPENKIT_HOST",
        "port": "NXOPENKIT_PORT",
        "nx_root": "NXOPENKIT_NX_ROOT",
        "nxopenkit_site_packages": "NXOPENKIT_SITE_PACKAGES",
        "python_executable": "NXOPENKIT_PYTHON",
        "timeout": "NXOPENKIT_TIMEOUT",
    }
    for key, env_name in overrides.items():
        if env_name in os.environ:
            values[key] = os.environ[env_name]

    values["mode"] = str(values["mode"]).strip().lower()
    if values["mode"] not in ("interactive_python", "batch"):
        raise ValueError("Unsupported NXOPENKIT_MODE: {}".format(values["mode"]))
    if not configured_port and "NXOPENKIT_PORT" not in os.environ:
        values["port"] = {
            "batch": 9000,
            "interactive_python": 9002,
        }[values["mode"]]
    values["host"] = str(values["host"])
    values["port"] = int(values["port"])
    values["timeout"] = float(values["timeout"])
    if values["timeout"] <= 0:
        raise ValueError("Bridge timeout must be positive")
    if values["host"] not in ("127.0.0.1", "localhost"):
        raise ValueError("Bridge host must be loopback")
    if not isinstance(values["file_roots"], list):
        raise ValueError("file_roots must be a list of absolute directories")
    if not 1 <= values["port"] <= 65535:
        raise ValueError("Bridge port must be between 1 and 65535")
    return values


def save_config(values: Dict[str, Any]) -> Path:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    merged = dict(DEFAULTS)
    merged.update(values)
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        json.dump(merged, stream, indent=2)
        stream.write("\n")
    return path
