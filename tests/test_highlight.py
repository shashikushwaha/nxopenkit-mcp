import importlib.util
import unittest
from pathlib import Path
from types import SimpleNamespace

path = Path(__file__).resolve().parents[1] / "src/nxopenkit_mcp/resources/entity_service.py"
spec = importlib.util.spec_from_file_location("entities", path)
e = importlib.util.module_from_spec(spec)
spec.loader.exec_module(e)


class HighlightTests(unittest.TestCase):
    def test_highest_faces_and_deduplication(self):
        class Body:
            pass
        def face(z, edges):
            return SimpleNamespace(tag=z + 1, is_planar=lambda: True, get_face_type=lambda: "planar",
                get_normal=lambda: SimpleNamespace(x=0, y=0, z=1),
                get_point_at_uv=lambda u, v: SimpleNamespace(x=0, y=0, z=z),
                get_bounding_box=lambda: (SimpleNamespace(z=z), SimpleNamespace(z=z)),
                get_center=lambda: self.fail("Planar faces do not support get_center"),
                get_edges=lambda: edges)
        edge = SimpleNamespace(tag=1)
        body = Body()
        body.get_faces = [face(0, []), face(5, [edge]), face(5, [edge])]
        faces, edges, z = e.top_face_edges(SimpleNamespace(Body=Body), "body", {"body": body})
        self.assertEqual((len(faces), len(edges), z), (2, 1, 5))

    def test_highlight_and_clear(self):
        calls = []
        native = SimpleNamespace(Tag=3, Highlight=lambda: calls.append("on"),
                                 Unhighlight=lambda: calls.append("off"))
        objects = {"edge": SimpleNamespace(to_nx=native)}
        highlighted = {}
        self.assertEqual(e.highlight_entities(objects, ["edge"], highlighted)["highlighted_count"], 1)
        e.highlight_entities(objects, [], highlighted, True)
        self.assertEqual(calls, ["on", "off"])

    def test_custom_direction_and_no_match_diagnostics(self):
        class Body:
            pass
        face = SimpleNamespace(tag=3, get_face_type=lambda: "planar",
            get_normal=lambda: SimpleNamespace(x=0, y=1, z=0),
            get_point_at_uv=lambda u, v: SimpleNamespace(x=0, y=12, z=0),
            get_edges=lambda: [])
        body = Body()
        body.get_faces = [face]
        package = SimpleNamespace(Body=Body)
        with self.assertRaisesRegex(ValueError, "Planar face normals"):
            e.top_face_edges(package, "b", {"b": body})
        faces, _, height = e.top_face_edges(package, "b", {"b": body}, direction=[0, 1, 0])
        self.assertEqual((len(faces), height), (1, 12))
