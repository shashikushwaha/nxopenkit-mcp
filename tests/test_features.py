import importlib.util
import json
import unittest
from enum import Enum
from functools import wraps
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock


ROOT = Path(__file__).resolve().parents[1]


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


service = load_module("feature_service", ROOT / "src/nxopenkit_mcp/resources/feature_service.py")
sync = load_module("sync_feature_service", ROOT / "scripts/sync_feature_service.py")


class FeatureTests(unittest.TestCase):
    def setUp(self):
        self.builder = Mock()
        self.builder.commit_feature.return_value = "committed"
        self.factory = Mock(return_value=self.builder)
        self.package = SimpleNamespace(
            Part=SimpleNamespace(work_part=lambda: object()),
            SphereFeature=SimpleNamespace(create_by_center_point_diameter=self.factory,
                                          settings=self.builder.settings),
            Vector3d=lambda x, y, z: (x, y, z),
        )
        self.resolve = Mock(side_effect=lambda value: "resolved:" + str(value))
        self.service = service.FeatureService(self.package, self.resolve, lambda value: {"result": value})

    def test_create_configures_and_commits(self):
        result = self.service.create(
            "sphere", "create_by_center_point_diameter",
            '[{"$ref":"point-id"}, 20]',
            options_json='[{"method":"settings","kwargs":{"associate_origin":true}}]',
        )
        self.assertEqual(result, {"result": "committed"})
        self.factory.assert_called_once_with("resolved:{'$ref': 'point-id'}", 20)
        self.builder.settings.assert_called_once_with(associate_origin=True)
        self.builder.commit_feature.assert_called_once()

    def test_typed_values(self):
        self.assertEqual(self.service._value({"$value": "Vector3d", "args": [0, 0, 1]}), (0, 0, 1))
        with self.assertRaises(ValueError):
            self.service._value({"$value": "Unknown", "args": []})

    def test_invalid_requests_do_not_create_builder(self):
        with self.assertRaises(ValueError):
            self.service.create("sphere", "create_by_center_point_diameter",
                                options_json='[{"method":"commit_feature"}]')
        with self.assertRaises(ValueError):
            self.service.create("sphere", "not_a_factory")
        self.factory.assert_not_called()

    def test_catalog_and_coverage(self):
        catalog = self.service.catalog()
        self.assertEqual(set(catalog) - set(service.ADDITIONAL_FEATURES), {
            "block", "boolean", "composite_curve", "cylinder", "datum_axis", "datum_csys",
            "datum_plane", "extrude", "point", "revolve", "sphere",
            "hole", "trim_body", "edge_blend", "face_blend", "chamfer", "pattern",
            "sketch", "step_export",
        })
        self.assertEqual(len(service.ADDITIONAL_FEATURES), 84)
        self.assertEqual(catalog["assemble"]["operations"], ["settings"])
        self.assertEqual(len(catalog["wave_link"]["factories"]), 5)
        self.assertEqual(catalog["spline"]["factories"], ["create_by_poles", "create_through_points"])
        self.assertIn("assembly_cut", catalog)
        self.assertFalse(catalog["shell"]["available"])
        self.assertEqual(catalog["thread"]["factories"], ["create_by_diameters", "create_by_standard"])
        self.assertTrue(catalog["sphere"]["methods"]["create_by_center_point_diameter"]["available"])
        self.assertFalse(catalog["sphere"]["methods"]["create_by_arc"]["available"])

    def test_journal_service_is_synced(self):
        journal = sync.JOURNAL.read_text(encoding="utf-8")
        generated = journal.split(sync.BEGIN, 1)[1].split(sync.END, 1)[0].strip()
        self.assertEqual(generated, sync.service_block())

    def test_enum_type_and_mapping_tokens(self):
        class Choice(Enum):
            FIRST = "first"
        self.package.__all__ = ["Choice", "Vector3d"]
        self.package.Choice = Choice
        self.assertIs(self.service._value({"$kit_enum": "Choice", "name": "FIRST"}), Choice.FIRST)
        self.assertIs(self.service._value({"$type": "Choice"}), Choice)
        mapping = self.service._value({"$map": [[{"$kit_enum": "Choice", "name": "FIRST"}, [1, 2]]]})
        self.assertEqual(mapping, {Choice.FIRST: [1, 2]})
        with self.assertRaises(ValueError):
            self.service._value({"$kit_enum": "Choice.__dict__", "name": "FIRST"})

    def test_result_record_serialization(self):
        @dataclass
        class Result:
            distance: float
        handled, result = service.marshal_kit_value(Result(3.5), lambda value: value)
        self.assertTrue(handled)
        self.assertEqual(result, {"distance": 3.5})

    def test_sketch_commit_and_edit(self):
        sketch = Mock()
        sketch.is_active.return_value = False
        sketch.create_line.return_value = "line"
        self.package.Sketch = type(sketch)
        self.package.Session = SimpleNamespace(session=lambda: SimpleNamespace(ActiveSketch=None))
        self.package.SketchFeature = SimpleNamespace(create_by_plane=self.factory)
        self.builder.commit_sketch.return_value = "sketch"
        self.assertEqual(self.service.create("sketch", "create_by_plane"), {"result": "sketch"})
        self.builder.commit_sketch.assert_called_once()
        editor = service.SketchService(self.package, lambda value: sketch, lambda value: value)
        self.assertEqual(editor.call("id", "create_line"), "line")
        sketch.activate.assert_called_once_with(reorient=False)
        sketch.deactivate.assert_called_once_with(reorient=False)

    def test_step_export_uses_constructor_and_commit(self):
        class Export:
            export = object()
        builder = Mock()
        class ExportBuilder:
            export = staticmethod(lambda *args: None)
            data_export = builder.data_export
            def __new__(cls, *args, **kwargs):
                return builder
        self.package.ExportStepFeature = ExportBuilder
        builder.commit.return_value = None
        result = self.service.create("step_export", "export", '["out.stp", 1]',
                                     options_json='[{"method":"data_export","kwargs":{"solids":true}}]')
        self.assertEqual(result, {"status": "completed"})
        builder.data_export.assert_called_once_with(solids=True)
        builder.commit.assert_called_once()
        builder.destroy.assert_called_once()

    def test_constructor_and_nested_references(self):
        builder = self.builder
        class MirrorBodyFeature:
            def __new__(cls, bodies, plane, *, associative=True):
                self.assertEqual(bodies, ["resolved:{'$ref': 'body'}"])
                self.assertEqual(plane, "resolved:{'$ref': 'plane'}")
                self.assertFalse(associative)
                return builder
        self.package.MirrorBodyFeature = MirrorBodyFeature
        self.assertTrue(self.service.catalog("mirror_body")["mirror_body"]["available"])
        self.service.create("mirror_body", "create", '[[{"$ref":"body"}],{"$ref":"plane"}]',
                            '{"associative":false}')
        builder.commit_feature.assert_called_once()
        builder.destroy.assert_called_once()

    def test_inherited_factory_and_failed_option_cleanup(self):
        class SplitFaceFeature:
            create_by_tools = self.factory
            projection = self.builder.projection
        class DivideFaceFeature(SplitFaceFeature):
            pass
        self.package.DivideFaceFeature = DivideFaceFeature
        self.builder.projection.side_effect = ValueError("projection failed")
        with self.assertRaisesRegex(ValueError, "projection failed"):
            self.service.create("divide_face", "create_by_tools",
                                options_json='[{"method":"projection"}]')
        self.builder.commit_feature.assert_not_called()
        self.builder.destroy.assert_called_once()

    def test_future_builder_discovery_excludes_lifecycle_methods(self):
        class FeatureBuilder:
            pass
        class FutureFeature(FeatureBuilder):
            @classmethod
            def create_by_path(cls, path):
                return cls()
            @wraps(lambda self: None)
            def settings(self):
                pass
            def destroy(self):
                pass
            @property
            def nx_builder(self):
                raise AssertionError("Native properties must not be evaluated")
        self.package.FeatureBuilder = FeatureBuilder
        self.package.FutureFeature = FutureFeature
        self.package.__all__ = ["FutureFeature"]
        dispatcher = service.FeatureService(self.package, self.resolve, lambda value: value)
        item = dispatcher.catalog("future")["future"]
        self.assertEqual(item["factories"], ["create_by_path"])
        self.assertEqual(item["operations"], ["settings"])

    def test_inspect_and_preview_before_commit(self):
        self.package.Feature = type("Feature", (), {})
        feature = self.package.Feature()
        self.resolve.side_effect = None
        self.resolve.return_value = feature
        self.package.ShellFeature = Mock()
        cls = self.package.ShellFeature
        cls.get_properties.return_value = {"properties": {}}
        cls.get_schema.return_value = {"type": "object"}
        report = self.service.inspect_feature("shell", "id")["result"]
        self.assertEqual(report["schema"], {"type": "object"})
        patch = '{"settings":{"outward":true}}'
        self.service.update_feature("shell", "id", patch)
        cls.preview_changes.assert_called_once_with(feature, json.loads(patch), replace_formulas=False)
        cls.update_properties.assert_not_called()
        self.service.update_feature("shell", "id", patch, preview=False)
        cls.update_properties.assert_called_once_with(feature, json.loads(patch), replace_formulas=False)


if __name__ == "__main__":
    unittest.main()
