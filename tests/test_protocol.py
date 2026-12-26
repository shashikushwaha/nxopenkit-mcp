import importlib.util
import json
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("protocol", ROOT / "src/nxopenkit_mcp/resources/bridge_protocol.py")
p = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p)


class ProtocolTests(unittest.TestCase):
    def test_save_paths_and_close(self):
        with tempfile.TemporaryDirectory() as directory:
            config = {"file_roots": [directory]}
            path = str(Path(directory) / "model.prt")
            work = SimpleNamespace(to_nx=SimpleNamespace(FullPath=path), components=Mock(return_value=[]))
            part = SimpleNamespace(work_part=lambda: work, save=Mock(), save_as=Mock(), save_and_close=Mock())
            with self.assertRaises(PermissionError):
                p.save_work_part(part, {}, config)
            p.save_work_part(part, {"file_path": path}, config)
            part.save_as.assert_called_once_with(path, deleteExistingFile=False)
            work.components.return_value = [SimpleNamespace(get_prototype_part=lambda: SimpleNamespace(
                to_nx=SimpleNamespace(FullPath=str(Path(directory).parent / "other.prt"))))]
            with self.assertRaises(PermissionError):
                p.save_work_part(part, {"overwrite": True}, config)
            part.save.assert_not_called()
            work.components.return_value = []
            p.save_work_part(part, {"overwrite": True}, config)
            part.save.assert_called_once_with()
            p.save_work_part(part, {"overwrite": True}, config, close=True)
            part.save_and_close.assert_called_once_with()

    def test_assembly_path_policy(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(PermissionError):
                p.check_policy("create_feature", {"feature_type": "assemble",
                    "arguments_json": json.dumps([str(Path(directory).parent / "outside.prt")])},
                    {"file_roots": [directory]})

    def test_dedup_and_status(self):
        registry = p.OperationRegistry()
        request = {"request_id": "a" * 32, "command": "create_point", "parameters": {"x": 1}}
        item, fresh = registry.submit(request)
        self.assertTrue(fresh)
        self.assertFalse(registry.submit(request)[1])
        registry.execute(item, lambda r: 42)
        registry.execute(item, lambda r: self.fail("Duplicate execution"))
        self.assertEqual(registry.status("a" * 32)["response"]["result"], 42)
        with self.assertRaises(ValueError):
            registry.submit(dict(request, command="create_block"))

    def test_authentication(self):
        req = dict(protocol_version=1, token="wrong", request_id="a"*32, command="create_point")
        with self.assertRaises(PermissionError):
            p.validate_request(req, "correct")

    def test_file_policy(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "part.prt"
            config = {"file_roots": [d]}
            p.check_policy("save_part", {"file_path": str(path)}, config)
            path.touch()
            with self.assertRaises(FileExistsError):
                p.check_policy("save_part", {"file_path": str(path)}, config)
            p.check_policy("save_part", {"file_path": str(path), "overwrite": True}, config)
            with self.assertRaises(PermissionError):
                p.check_policy("open_part", {"file_path": str(Path(d).parent / "outside.prt")}, config)
        with self.assertRaises(PermissionError):
            p.check_policy("create_point", {}, {"read_only": True})

    def test_journal_sync(self):
        journal = (ROOT / "src/nxopenkit_mcp/resources/interactive_nxopenkit.py").read_text(encoding="utf-8")
        block = journal.split("# BEGIN GENERATED PROTOCOL", 1)[1].split("# END GENERATED PROTOCOL", 1)[0]
        self.assertEqual(block.strip(), (ROOT / "src/nxopenkit_mcp/resources/bridge_protocol.py").read_text(encoding="utf-8-sig").strip())
