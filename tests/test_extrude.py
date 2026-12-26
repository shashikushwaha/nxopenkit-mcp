import ast
import importlib.util
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


RESOURCES = Path(__file__).resolve().parents[1] / "src/nxopenkit_mcp/resources"
spec = importlib.util.spec_from_file_location("extrude_support", RESOURCES / "extrude_support.py")
support = importlib.util.module_from_spec(spec)
spec.loader.exec_module(support)


class ExtrudeTests(unittest.TestCase):
    def setUp(self):
        self.builder = Mock()
        self.builder.commit_feature.return_value = SimpleNamespace(name="Extrude(1)")
        self.package = SimpleNamespace(
            Part=SimpleNamespace(work_part=lambda: object(),
                                 get_curves=lambda name: ["curve"],
                                 get_bodies=lambda name: ["body"]),
            Vector3d=Mock(return_value="vector"),
            ExtrudeFeature=SimpleNamespace(create_extrude=Mock(return_value=self.builder)),
        )

    def test_full_configuration(self):
        parameters = dict(start_distance=0, end_distance=50, profile_name="PROFILE*",
                          direction=[0, 1, 0], body_style="Solid", tolerance=0.01,
                          offset_type="NonsymmetricOffset", end_offset=2, start_offset=1,
                          boolean_type="Subtract", target_name="BODY*",
                          draft_type="SimpleFromProfile", draft_angle=5, draft_option="Option")
        with patch.object(support, "_enum", side_effect=lambda path, member: member):
            result = support.create_extrude(self.package, parameters, {})
        self.assertIn("Extrude(1)", result)
        self.package.ExtrudeFeature.create_extrude.assert_called_once_with(
            ["curve"], start_distance=0, end_distance=50, direction="vector")
        self.builder.settings.assert_called_once_with(body_type="Solid", tolerance=0.01)
        self.builder.offset.assert_called_once_with("NonsymmetricOffset", 2, 1)
        self.builder.boolean.assert_called_once_with("Subtract", ["body"])
        self.builder.draft.assert_called_once_with("SimpleFromProfile", 5, "Option")
        self.builder.commit_feature.assert_called_once()

    def test_profile_ids_and_validation(self):
        parameters = dict(start_distance=0, end_distance=10, profile_ids=["curve-id"])
        support.create_extrude(self.package, parameters, {"curve-id": "curve"})
        with self.assertRaises(ValueError):
            support.create_extrude(self.package, dict(parameters, direction=[0, 0, 0]),
                                   {"curve-id": "curve"})
        with self.assertRaises(ValueError):
            support.create_extrude(self.package, parameters, {})
        with self.assertRaises(ValueError):
            support.create_extrude(self.package, dict(parameters, boolean_type="Subtract"),
                                   {"curve-id": "curve"})

    def test_selected_and_through_all_limits(self):
        start = SimpleNamespace()
        end = SimpleNamespace()
        self.builder.nx_builder.Limits = SimpleNamespace(StartExtend=start, EndExtend=end)
        parameters = dict(start_distance=0, profile_name="PROFILE*",
                          start_limit_type="UntilSelected", start_limit_target_id="face",
                          end_limit_type="ThroughAll")
        with patch.object(support, "_enum", side_effect=lambda path, member: member):
            support.create_extrude(self.package, parameters, {"face": SimpleNamespace(to_nx="native face")})
        self.assertEqual(start.TrimType, "UntilSelected")
        self.assertEqual(start.Target, "native face")
        self.assertEqual(end.TrimType, "ThroughAll")

    def test_journal_has_same_self_contained_helpers(self):
        def helpers(path):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            return {node.name: ast.dump(node, include_attributes=False)
                    for node in tree.body if isinstance(node, ast.FunctionDef)
                    and node.name in ("_enum", "create_extrude")}
        self.assertEqual(helpers(RESOURCES / "extrude_support.py"),
                         helpers(RESOURCES / "interactive_nxopenkit.py"))


if __name__ == "__main__":
    unittest.main()
