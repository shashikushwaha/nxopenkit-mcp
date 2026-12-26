import importlib.util
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sync_spec = importlib.util.spec_from_file_location("sync_entity_service", ROOT / "scripts/sync_entity_service.py")
sync = importlib.util.module_from_spec(sync_spec)
sync_spec.loader.exec_module(sync)

RESOURCE = ROOT / "src/nxopenkit_mcp/resources/entity_service.py"
spec = importlib.util.spec_from_file_location("entity_service", RESOURCE)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class Entity:
    def __init__(self, name, tag):
        self.name = name
        self.to_nx = SimpleNamespace(Tag=tag)


class EntityTests(unittest.TestCase):
    def setUp(self):
        self.objects = {}
        self.entities = [Entity("TOP", 10), Entity("TOP_2", 20), Entity("", 30)]
        self.package = SimpleNamespace(Part=SimpleNamespace(
            work_part=lambda: object(), get_faces=lambda: self.entities), Face=Entity)

        def marshal(entity):
            key = str(len(self.objects))
            self.objects[key] = entity
            return {"object_id": key}

        self.service = module.EntityService(self.package, self.objects, marshal)

    def test_find_and_rename(self):
        result = self.service.find("face", name="TOP", wildcard=True)
        self.assertEqual(result["total"], 1)
        result = self.service.find("face", name="TOP*", wildcard=True, limit=1)
        self.assertEqual(result["total"], 2)
        entity = result["entities"][0]
        self.assertEqual(entity["nx_tag"], 10)
        self.service.rename(entity["object_id"], "MOUNT")
        self.assertEqual(self.entities[0].name, "MOUNT")
        self.assertEqual(self.service.find("face", nx_tag=30)["entities"][0]["name"], "")

    def test_validation(self):
        with self.assertRaises(ValueError):
            self.service.find("unknown")
        with self.assertRaises(ValueError):
            self.service.find("face", limit=501)
        with self.assertRaises(ValueError):
            self.service.rename("missing", "NAME")
        with self.assertRaises(ValueError):
            self.service.rename("missing", " ")

    def test_component_geometry_returns_occurrences(self):
        prototype = SimpleNamespace(faces=lambda: self.entities)
        occurrence = Entity("TOP", 77)
        occurrence.tag = 77
        component = SimpleNamespace(get_prototype_part=lambda: prototype,
                                    find_occurrence=lambda face: occurrence if face.name else None)
        self.package.Component = SimpleNamespace
        self.objects["component"] = component
        result = self.service.find("face", component_id="component")
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["entities"][0]["nx_tag"], 77)
        self.assertIs(self.objects[result["entities"][0]["object_id"]], occurrence)

    def test_journal_service_is_synced(self):
        journal = sync.JOURNAL.read_text(encoding="utf-8")
        generated = journal.split(sync.BEGIN, 1)[1].split(sync.END, 1)[0].strip()
        self.assertEqual(generated, sync.service_block())

    def test_all_requested_types_registered(self):
        self.assertEqual(set(module.ENTITY_ADAPTERS), {
            "curve", "face", "point", "edge", "body", "datumplane", "datumaxis", "feature",
            "solidbody", "sheetbody", "coordinatesystem", "sketch", "component",
        })


if __name__ == "__main__":
    unittest.main()
