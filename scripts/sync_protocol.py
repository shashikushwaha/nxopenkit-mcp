from pathlib import Path
root = Path(__file__).resolve().parents[1] / "src/nxopenkit_mcp/resources"
journal = root / "interactive_nxopenkit.py"
source = (root / "bridge_protocol.py").read_text(encoding="utf-8-sig")
text = journal.read_text(encoding="utf-8")
begin, end = "# BEGIN GENERATED PROTOCOL", "# END GENERATED PROTOCOL"
if begin not in text:
    text = text.replace("def _read_config():", begin + "\n" + end + "\n\n\ndef _read_config():", 1)
before, rest = text.split(begin, 1)
_, after = rest.split(end, 1)
journal.write_text(before + begin + "\n" + source + "\n" + end + after, encoding="utf-8")
