# Bridge Configuration

## Bridge safety and operation status

The bridge uses a versioned, authenticated loopback protocol. Restart both the
MCP server and the NX journal after upgrading. The shared token is created in
`%APPDATA%\nxopenkit-mcp\bridge.token`. Set `NXOPENKIT_TOKEN_FILE` to use
another file on both sides. Restrict its Windows ACL to your account and
trusted administrators. Anyone with the token can control the bridge.

File access is denied until you configure approved directories. For example

```powershell
nxopenkit-mcp configure --file-root "$HOME\Documents\CAD" --timeout 120
```

Repeat `--file-root` for additional directories. Saving over an existing
file requires `overwrite=true`. STEP export accepts the corresponding
NXOpenKit overwrite keyword. Use `--read-only` to disable modifications and
`--no-read-only` to enable them again. The configuration is loaded when the
bridge starts.

Use `save_part(overwrite=true)` to save the active work part in place.
Use `save_and_close(overwrite=true)` to save and close it. Both operations
save components and require all component paths to be verifiable and inside
the configured roots. Reacquire object IDs after closing a part.
For a new destination, use `save_as(file_path=...)` or the existing
`save_part(file_path=...)`. An unsaved part needs a destination first.

Tool responses include success, operation, result, error, request ID and status.
If a request times out or disconnects, call `get_operation_status` with its
request ID before retrying. The operation may still be running. Request IDs
are retained until the bridge restarts. Restarting loses operation history.

`execute_transaction` accepts a JSON list of model creation commands and
optional equality checks with paths into the result list. It uses an NX undo
mark to roll back on failure. File writes are excluded from transactions.
`open_create_save` also attempts to undo its point on failure, although an
opened part or files already written can remain.

Developers must run `python scripts/sync_protocol.py` after editing
`bridge_protocol.py` to update the self-contained journal.

## Optional batch mode

Batch mode starts a separate NX-compatible Python process. Resolve the
executable from the NX environment or set `NXOPENKIT_PYTHON` in the MCP
server's environment. Batch mode leaves the visible NX window unchanged.

```powershell
$nxPython = conda run --no-capture-output -n nxopenkit-env python -c "import sys; print(sys.executable)"
nxopenkit-mcp configure `
  --mode batch `
  --nx-root "$env:UGII_BASE_DIR" `
  --python-executable "$nxPython" `
  --port 9000
```

Return to interactive mode with `nxopenkit-mcp configure --mode interactive_python --port 9002`.
