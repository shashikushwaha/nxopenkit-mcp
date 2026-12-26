"""Verify that the built wheel includes the NX journal and its helpers."""
from pathlib import Path
from zipfile import ZipFile

wheels = list(Path("dist").glob("*.whl"))
if len(wheels) != 1:
    raise SystemExit("Expected exactly one wheel in dist/")
required = {
    "batch_bridge.py", "interactive_nxopenkit.py", "bridge_protocol.py",
    "entity_service.py", "extrude_support.py", "feature_service.py", "launch_nx.bat",
}
with ZipFile(wheels[0]) as wheel:
    missing = {"nxopenkit_mcp/resources/" + name for name in required} - set(wheel.namelist())
    if missing:
        raise SystemExit("Missing wheel resources: " + ", ".join(sorted(missing)))
print("Wheel resources verified")
