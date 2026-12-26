# NXOpenKit MCP User Guide

Author / Maintainer — Shashi Kant Singh

## Before you start

You need Windows, a licensed Siemens NX installation with NX Open Python
support, an NX-compatible Python environment containing NXOpenKit, and Python
3.11 or newer for the MCP server. The NX journal uses the Python version
supported by your NX installation. Keep the two environments separate.

## Install

From PowerShell with Conda installed, create environments if needed.

```powershell
conda create -n nxopenkit-env python=3.8
conda create -n nxopenkit-mcp python=3.11
conda run -n nxopenkit-env python -m pip install nxopenkit
conda activate nxopenkit-mcp
python -m pip install nxopenkit-mcp
```

For a source checkout, run `python -m pip install -e .` from the project
directory instead of installing the published MCP package. Match the NX
Python version to your NX installation if it differs from this NX 2007 example.

Installing nxopenkit-mcp also downloads NXOpenKit into the MCP environment. Keep the separate NX-compatible NXOpenKit installation shown above so the journal can load it. Feature availability depends on that installation.

## Configure the bridge

Set UGII_BASE_DIR to your NX installation first. Resolve the NX environment's
package directory and choose existing directories containing your CAD files.

```powershell
$nxSite = conda run --no-capture-output -n nxopenkit-env python -c "import sysconfig; print(sysconfig.get_path('purelib'))"
nxopenkit-mcp configure --nx-root "$env:UGII_BASE_DIR" --nxopenkit-site-packages "$nxSite" --file-root "$HOME\Documents\CAD"
nxopenkit-mcp show-config
nxopenkit-mcp journal
```

Repeat `--file-root` for each approved directory. Supplying roots replaces the
previous list. The directories must exist. Without approved roots, file access
is denied. Use `--read-only` to disable modifications and `--no-read-only` to
enable them again.

In NX, press Alt+F8 and play the journal printed by the last command. Leave NX
open. The interactive bridge normally listens on 127.0.0.1:9002. Restart the
journal after changing configuration or upgrading NXOpenKit.

## Connect your MCP client

Start NX with the launcher and play the interactive journal first. The MCP
server runs on the same Windows computer as NX. The examples assume the Conda
environment is named `nxopenkit-mcp`. Substitute your actual environment name.
Keep bridge credentials private.

### GitHub Copilot in VS Code

Create `.vscode/mcp.json` in your workspace.

```json
{
  "servers": {
    "nxopenkit": {
      "type": "stdio",
      "command": "conda.exe",
      "args": ["run", "--no-capture-output", "-n", "nxopenkit-mcp", "python", "-m", "nxopenkit_mcp"]
    }
  }
}
```

Ensure `conda.exe` is on PATH. Open the MCP server controls or Chat
Customizations in VS Code and start the server. Select its tools in the agent
session. See the [VS Code MCP guide](https://code.visualstudio.com/docs/agent-customization/mcp-servers).

### Claude Desktop

Open Claude Desktop settings and locate the local MCP configuration under
Developer or Desktop extensions, depending on your version. On Windows the
traditional configuration file is
`%APPDATA%\Claude\claude_desktop_config.json`. Merge this entry into the
existing `mcpServers` object.

```json
{
  "mcpServers": {
    "nxopenkit": {
      "command": "C:\\Example\\Conda\\envs\\nxopenkit-mcp\\python.exe",
      "args": ["-m", "nxopenkit_mcp"]
    }
  }
}
```

Replace the dummy executable path with the Python path in your MCP
environment. Find it by activating that environment and running
`python -c "import sys; print(sys.executable)"`. Fully quit and reopen Claude
Desktop. Check Connectors for the tools and the local MCP logs if startup
fails. See [Claude Desktop local MCP setup](https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop).

### Claude Code

From a terminal with Conda on PATH, register the server.

```powershell
claude mcp add --transport stdio --scope user nxopenkit -- conda.exe run --no-capture-output -n nxopenkit-mcp python -m nxopenkit_mcp
```

Run `/mcp` inside Claude Code to check the connection. See the
[Claude Code FAQ](https://support.claude.com/en/articles/14554922-claude-code-user-faq).

### ChatGPT and Claude web

These web clients connect to remote MCP endpoints. The packaged server uses
local stdio and cannot be connected by entering the NX bridge address or a
local executable path. The bridge port is a private NX protocol and must
remain on loopback.

A remote integration requires a separately configured, authenticated MCP
HTTP endpoint or supported secure tunnel that can reach the local MCP server.
This package does not provide that endpoint or tunnel. Review access controls
and tool permissions before enabling remote model changes. Never expose port
9002 directly to the internet.

In ChatGPT, use Plugins, then Add custom MCP server, and supply the HTTPS
endpoint or available Secure MCP Tunnel. Availability depends on your plan
and workspace permissions. See [OpenAI's connection guide](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt).

In Claude web, use the custom connector setup and provide the remote MCP
server URL and required authentication. Local Desktop configuration does
not transfer to the web client. See [Claude remote connectors](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp).

### Verify the connection

Ask the client to run `nx_bridge_diagnostics` and report the loaded
NXOpenKit version. If tools appear but the bridge is unavailable, check NX
journal startup and the configured host, port and token file.

## First commands

Open or create a disposable work part in NX. In the MCP client, try these
prompts one at a time.

- Check NX bridge diagnostics and report the loaded NXOpenKit version and path.
- Create a block at the origin, 100 by 60 by 20 in the part's units.
- Find the solid bodies in the active work part.
- Save the active part to an approved directory under a new filename.

Use feature_catalog with summary=true to see available feature factories.
Availability depends on the NXOpenKit version loaded by NX. Object IDs returned
by tools can be used in subsequent calls during the bridge session.

## Select and highlight

Ask the client to find bodies with find_entities. Supply the returned body ID
to inspect_top_face_edges with an explicit direction such as [0, 0, 1].
This direction uses model coordinates. For another orientation, supply the
appropriate direction. Use highlight_top_face_edges with the same inputs to
highlight the edges in NX. Use highlight_entities with clear=true and an empty
object_ids list to clear highlights.

## Assembly and WAVE links

Place the source part in an approved directory and make the destination the
active work part. Ask the client to

1. Insert the source using create_assemble and record the component ID.
2. Find its bodies using find_entities with entity_type=body and component_id.
3. Link a returned occurrence body using create_wave_link with
   method_name=create_by_bodies, geometry_ids containing the body ID,
   source_component_id set to the component ID, and associative=true.

Save the destination explicitly when satisfied. Component files may also be
saved by save_part with overwrite=true. Review the paths before overwriting.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Bridge not running | Play the installed journal in the active NX session and confirm the configured port. |
| Feature unavailable | Check nx_bridge_diagnostics and feature_catalog. Upgrade NXOpenKit in the NX environment and replay the journal. |
| Interpreter change detected | Keep NXOpen and NXOpenKit imports inside the NX-compatible interpreter. Restart the NX session if incompatible modules were already loaded. |
| File access denied | Configure an existing absolute directory with --file-root and restart the bridge. |
| Authentication failed | Ensure both processes use the same user account and NXOPENKIT_TOKEN_FILE setting. Protect the token file. |
| No upward planar face | Check the model coordinate direction and face normals. Specify the intended direction. |
| Request timed out | Check get_operation_status with the request ID before retrying. The operation may still be running. |

For assistance, collect the error message, bridge revision, package version
and relevant tool name. Remove private paths and never share the bridge token.

## Launch NX with environment variables

The installed package includes `launch_nx.bat` with example paths. In the MCP
environment, copy it into your current directory and edit it before launching.

```powershell
$launcher = nxopenkit-mcp launcher
Copy-Item -LiteralPath $launcher -Destination .\launch_nx.bat
notepad .\launch_nx.bat
```

Set `UGII_BASE_DIR` and `NX_PYTHON_DIR` to your local installation paths.
Save the file, then run it from PowerShell.

```powershell
.\launch_nx.bat
```

Locate the packaged launcher using the command below. Copy it and edit the example paths at
the top. Set `UGII_PYTHON_DLL` to the DLL matching the Python runtime
supported by your NX version. The example uses Python 3.8. Install NXOpenKit
in that environment first.

Run your edited batch file from Command Prompt or double-click it. Its variables
apply to the NX process it launches. The launcher checks the executable,
Python DLL and NXOpenKit package before starting NX. If your NX installation
uses a different executable location, adjust the executable path accordingly.

After NX opens, play the journal printed by `nxopenkit-mcp journal` with
Alt+F8. Ensure the MCP server uses the same bridge port, host and token file.
The launcher sets the interactive bridge port to 9002. Configure approved
file roots using the earlier configuration commands. NX licensing must
already be configured for your installation.


