# Release Guide

Build artifacts with:

```powershell
python -m pip install build twine
python -m build
python -m twine check dist\*
```

Before release, validate the package in a clean Python 3.11+ environment, then try a TestPyPI release. Configure PyPI Trusted Publishing for the protected release workflow rather than storing a long-lived upload token.

## Release and deployment

The wheel contains the MCP server and NX journals. NXOpenKit is installed
separately in the NX-compatible Python environment. Siemens NX and its license
remain external prerequisites. The MCP package declares NXOpenKit as a dependency.
Install NXOpenKit separately in the NX-compatible environment used by the journal.

## Local verification

```powershell
python -m pip install -e ".[dev]"
python -m pytest -q
python -m build
python -m twine check dist/*
python scripts/check_distribution.py
```

Use a clean Python 3.11+ environment to install the built wheel and check
`nxopenkit-mcp journal` and `nxopenkit-mcp show-config`. Configure the NX
environment as described in the [user guide](USER_GUIDE.md). In a licensed NX session, verify feature
creation, assembly insertion, WAVE linking and saving on disposable parts.
Check the loaded NXOpenKit path and file hash with `nx_bridge_diagnostics`.
A null build ID means the upstream NXOpenKit package did not supply one.

## Publishing

CI runs unit tests and builds distributions on Windows and Linux. NX integration
requires a licensed NX installation and remains a manual release check.
Before tagging, update the version in `pyproject.toml` and
`src/nxopenkit_mcp/__init__.py`. Configure PyPI Trusted Publishing for this
repository, the `publish.yml` workflow and the `pypi` environment. Configure
GitHub environment protection and release access as appropriate. A matching
`v<version>` tag triggers tests, distribution checks and publishing.
For a staging install, upload verified distributions to TestPyPI with Twine
using TestPyPI credentials, then install the exact version in a clean environment.

### Bridge security

Keep the bridge on loopback. The client and journal share a token file under
the user's configuration directory, configurable with `NXOPENKIT_TOKEN_FILE`.
Restrict access using Windows account permissions. Configure only intended
`file_roots` and enable `--read-only` when editing is unnecessary. Local
processes with access to the token can control NX. Use trusted MCP clients and
avoid sharing the token or configuration containing sensitive paths.
