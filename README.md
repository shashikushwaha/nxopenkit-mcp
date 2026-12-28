# NXOpenKit MCP

Connect AI assistants to Siemens NX through the Model Context Protocol (MCP) and NXOpenKit. Inspect geometry, create features, work with assemblies and save parts from your NX session.

## Requirements

- Windows with a licensed Siemens NX installation and NX Open Python support.
- Python 3.11+ for the MCP server.
- NXOpenKit installed in the Python environment compatible with your NX release (the examples use Python 3.8 for NX 2007).

## Install

```powershell
conda create -n nxopenkit-env python=3.8
conda create -n nxopenkit-mcp python=3.11
conda run -n nxopenkit-env python -m pip install nxopenkit
conda activate nxopenkit-mcp
python -m pip install nxopenkit-mcp
```

For development, install from the repository root with `python -m pip install -e ".[dev]"`.

## Quick start

1. Set `UGII_BASE_DIR` to your NX installation directory. Configure the NX environment and replace the example CAD path with an existing directory.

```powershell
$nxSite = conda run --no-capture-output -n nxopenkit-env python -c "import sysconfig; print(sysconfig.get_path('purelib'))"
nxopenkit-mcp configure --nx-root "$env:UGII_BASE_DIR" --nxopenkit-site-packages "$nxSite" --file-root "$HOME\Documents\CAD"
nxopenkit-mcp journal
```

2. In NX, press **Alt+F8** and play the journal printed above. Keep NX open.
3. Configure your MCP client to run `python -m nxopenkit_mcp` in the MCP environment. Ask it to check NX bridge diagnostics, then try creating a block in a disposable part.

## Documentation

- [User guide](https://github.com/shashikushwaha/nxopenkit-mcp/blob/main/docs/USER_GUIDE.md) — setup, client configuration and troubleshooting
- [Tool reference](https://github.com/shashikushwaha/nxopenkit-mcp/blob/main/docs/TOOL_REFERENCE.md) — feature, sketch and assembly examples
- [Bridge configuration](https://github.com/shashikushwaha/nxopenkit-mcp/blob/main/docs/BRIDGE_CONFIGURATION.md) — security, file access and batch mode
- [Release guide](https://github.com/shashikushwaha/nxopenkit-mcp/blob/main/docs/RELEASING.md) — testing, packaging and publishing

## License

[MIT](https://github.com/shashikushwaha/nxopenkit-mcp/blob/main/LICENSE). This independent project is not affiliated with Siemens. Siemens NX and NX Open require their respective licenses.
