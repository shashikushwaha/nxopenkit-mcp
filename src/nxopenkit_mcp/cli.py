"""Command-line entry point for the NXOpenKit MCP server."""

import argparse
import json
from pathlib import Path
from typing import Optional, Sequence

from .config import config_path, load_config, save_config


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="nxopenkit-mcp")
    subparsers = parser.add_subparsers(dest="command")

    configure = subparsers.add_parser("configure", help="write local NX bridge settings")
    configure.add_argument("--nx-root", help="NX installation root, e.g. NXBIN's parent")
    configure.add_argument(
        "--nxopenkit-site-packages",
        help="Python 3.8 site-packages directory containing nxopenkit",
    )
    configure.add_argument(
        "--mode",
        choices=("interactive_python", "batch"),
        help="bridge mode (default: interactive_python)",
    )
    configure.add_argument("--port", type=int, help="loopback bridge port")
    configure.add_argument(
        "--python-executable",
        help="NX-compatible Python executable, required for batch mode",
    )
    configure.add_argument("--timeout", type=float, help="Operation wait timeout in seconds")
    configure.add_argument("--file-root", action="append", help="Approved absolute file directory, repeatable")
    configure.add_argument("--read-only", action=argparse.BooleanOptionalAction, default=None)

    subparsers.add_parser("journal", help="print the NX journal path to play")
    subparsers.add_parser("launcher", help="print the packaged NX batch launcher path")
    subparsers.add_parser("show-config", help="print the effective local configuration")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "configure":
        values = load_config()
        if args.nx_root:
            values["nx_root"] = str(Path(args.nx_root).expanduser())
        if args.nxopenkit_site_packages:
            values["nxopenkit_site_packages"] = str(
                Path(args.nxopenkit_site_packages).expanduser()
            )
        if args.mode:
            values["mode"] = args.mode
            if args.port is None and args.mode != load_config()["mode"]:
                values["port"] = {
                    "interactive_python": 9002,
                    "batch": 9000,
                }[args.mode]
        if args.port is not None:
            values["port"] = args.port
        if args.python_executable:
            values["python_executable"] = str(Path(args.python_executable).expanduser())
        if args.timeout is not None:
            if args.timeout <= 0:
                raise ValueError("Timeout must be positive")
            values["timeout"] = args.timeout
        if args.file_root is not None:
            roots = [Path(root).expanduser() for root in args.file_root]
            if not all(root.is_absolute() and root.is_dir() for root in roots):
                raise ValueError("File roots must be existing absolute directories")
            values["file_roots"] = [str(root.resolve()) for root in roots]
        if args.read_only is not None:
            values["read_only"] = args.read_only
        path = save_config(values)
        print("Saved configuration to {}".format(path))
        return 0

    if args.command == "launcher":
        from importlib.resources import files

        print(files("nxopenkit_mcp").joinpath("resources/launch_nx.bat"))
        return 0

    if args.command == "journal":
        from importlib.resources import files

        print(files("nxopenkit_mcp").joinpath("resources/interactive_nxopenkit.py"))
        return 0

    if args.command == "show-config":
        print(json.dumps(load_config(), indent=2))
        print("Configuration file: {}".format(config_path()))
        return 0

    from .server import main as run_server

    run_server()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
