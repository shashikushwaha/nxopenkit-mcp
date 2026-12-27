import importlib.util
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock, patch
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("protocol_model_test", ROOT / "src/nxopenkit_mcp/resources/bridge_protocol.py")
p = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p)

class ModelBridgeTests(unittest.TestCase):
    def test_read_only_policy(self):
        p.check_policy("model_operation", {"operation": "validate"}, {"read_only": True})
        with self.assertRaises(PermissionError):
            p.check_policy("model_operation", {"operation": "create"}, {"read_only": True})

    def test_transaction_references_and_rollback(self):
        session = Mock()
        session.SetUndoMark.return_value = 7
        nx = SimpleNamespace(Session=SimpleNamespace(GetSession=lambda: session,
                             MarkVisibility=SimpleNamespace(Invisible=0)))
        commands = [
            {"id": "F", "command": "create_feature", "parameters": {}},
            {"command": "model_operation", "parameters": {"operation": "commands",
             "arguments": {"commands": [{"target": {"$result": "F", "path": ["feature"]}}]}}}]
        def dispatch(entry):
            if entry["command"] == "create_feature":
                return {"feature": {"object_id": "handle"}}
            self.assertEqual(entry["parameters"]["arguments"]["commands"][0]["target"],
                             {"$ref": "handle"})
            raise ValueError("failed")
        with patch.dict(sys.modules, {"NXOpen": nx}):
            with self.assertRaisesRegex(ValueError, "failed"):
                p.run_transaction({"commands": commands}, dispatch)
        session.UndoToMark.assert_called_once_with(7, None)
        session.DeleteUndoMark.assert_called_once_with(7, None)

    def test_duplicate_ids_do_not_open_undo_mark(self):
        session = Mock()
        nx = SimpleNamespace(Session=SimpleNamespace(GetSession=lambda: session))
        with patch.dict(sys.modules, {"NXOpen": nx}):
            with self.assertRaisesRegex(ValueError, "unique"):
                p.run_transaction({"commands": [{"id": "A", "command": "create_point"}] * 2}, Mock())
        session.SetUndoMark.assert_not_called()


    def test_structured_feature_response(self):
        feature = Mock()
        feature.name = "F"
        body = object()
        feature.get_bodies.return_value = [body]
        package = SimpleNamespace(ModelDefinition=SimpleNamespace(
            describe_feature=lambda f: {"success": True, "feature": {"name": "F"}, "bodies": [{"name": "B"}]}))
        marshal = lambda obj: {"object_id": "feature" if obj is feature else "body"}
        result = p.describe_created_feature(package, feature, marshal)
        self.assertEqual(result["feature"]["object_id"], "feature")
        self.assertEqual(result["bodies"][0]["object_id"], "body")
        feature.naming.assert_called_once_with("F")
