"""Registry-based access to named NXOpenKit entities."""

from fnmatch import fnmatchcase


class EntityAdapter:
    def __init__(self, class_name, collection_method):
        self.class_name = class_name
        self.collection_method = collection_method


# Add an adapter here, then sync the self-contained journal.
ENTITY_ADAPTERS = {
    "curve": EntityAdapter("Curve", "get_curves"),
    "face": EntityAdapter("Face", "get_faces"),
    "point": EntityAdapter("Point", "get_points"),
    "edge": EntityAdapter("Edge", "get_edges"),
    "body": EntityAdapter("Body", "get_bodies"),
    "datumplane": EntityAdapter("DatumPlane", "get_datum_planes"),
    "datumaxis": EntityAdapter("DatumAxis", "get_datum_axes"),
    "feature": EntityAdapter("Feature", "get_features"),
    "solidbody": EntityAdapter("Body", "get_solid_bodies"),
    "sheetbody": EntityAdapter("Body", "get_sheet_bodies"),
    "coordinatesystem": EntityAdapter("CoordinateSystem", "get_datum_csys"),
    "sketch": EntityAdapter("Sketch", None),
    "component": EntityAdapter("Component", "components"),
}


class EntityService:
    """Find and name entities through NXOpenKit, using the bridge's object handles."""

    def __init__(self, package, objects, marshal):
        self.package = package
        self.objects = objects
        self.marshal = marshal

    def _adapter(self, entity_type):
        key = entity_type.lower().replace("_", "").replace(" ", "")
        if key not in ENTITY_ADAPTERS:
            raise ValueError("Unknown entity type {}. Supported types: {}".format(
                entity_type, ", ".join(ENTITY_ADAPTERS)))
        return key, ENTITY_ADAPTERS[key]

    def _require_part(self):
        if self.package.Part.work_part() is None:
            raise RuntimeError("No work part is open")

    def _describe(self, entity, key):
        native = entity.to_nx
        handle = self.marshal(entity)
        return {
            "object_id": handle["object_id"],
            "entity_type": key,
            "name": entity.name or "",
            "nx_tag": int(native.Tag) if hasattr(native, "Tag") else None,
        }

    def _occurrences(self, component_id, key):
        component = self.objects.get(component_id)
        if not isinstance(component, getattr(self.package, "Component", ())):
            raise ValueError("component_id must reference a current assembly component")
        collections = {"body": "bodies", "face": "faces", "edge": "edges",
                       "curve": "curves", "point": "points"}
        if key not in collections and key not in ("datumaxis", "datumplane"):
            raise ValueError("Unsupported component geometry type: " + key)
        prototype = component.get_prototype_part()
        if prototype is None:
            raise ValueError("Load the component's prototype part before querying its geometry")
        if key in collections:
            entities = getattr(prototype, collections[key])()
        else:
            getter = "get_datum_axes" if key == "datumaxis" else "get_datum_planes"
            entities = [item for feature in prototype.features() for item in getattr(feature, getter)()]
        seen = set()
        for entity in entities:
            occurrence = component.find_occurrence(entity)
            if occurrence is not None and occurrence.tag not in seen:
                seen.add(occurrence.tag)
                yield occurrence

    def find(self, entity_type, name=None, wildcard=False, nx_tag=None, offset=0, limit=100,
             component_id=None):
        key, adapter = self._adapter(entity_type)
        if offset < 0 or not 1 <= limit <= 500:
            raise ValueError("offset must be nonnegative and limit must be between 1 and 500")
        self._require_part()
        if component_id is not None:
            getter = lambda: self._occurrences(component_id, key)
        elif key == "component":
            part = self.package.Part.work_part()
            if not callable(getattr(part, "components", None)):
                raise ValueError("This NXOpenKit version lacks Part.components")
            getter = lambda: part.components(recursive=True)
        elif adapter.collection_method is None:
            getter = lambda: [self.package.Sketch(obj) for obj in self.package.Part.work_part().to_nx.Sketches]
        else:
            getter = getattr(self.package.Part, adapter.collection_method, None)
            if getter is None:
                raise ValueError("This NXOpenKit version lacks Part.{}".format(adapter.collection_method))
        matches = []
        for entity in getter():
            entity_name = entity.name or ""
            if name is not None and not (fnmatchcase(entity_name, name) if wildcard else entity_name == name):
                continue
            if nx_tag is not None and getattr(entity.to_nx, "Tag", None) != nx_tag:
                continue
            matches.append(entity)
        return {
            "total": len(matches),
            "offset": offset,
            "entities": [self._describe(entity, key) for entity in matches[offset:offset + limit]],
        }

    def rename(self, object_id, new_name):
        if not new_name or not new_name.strip():
            raise ValueError("A non-empty name is required")
        self._require_part()
        try:
            entity = self.objects[object_id]
        except KeyError:
            raise ValueError("Unknown or expired NXOpenKit object id: {}".format(object_id))
        for key, adapter in ENTITY_ADAPTERS.items():
            entity_class = getattr(self.package, adapter.class_name, None)
            if isinstance(entity_class, type) and isinstance(entity, entity_class):
                entity.name = new_name
                return {"object_id": object_id, "entity_type": key, "name": entity.name}
        raise ValueError("Object is not a supported NXOpenKit entity")


def top_face_edges(package, body_id, objects, tolerance=0.001, direction=None):
    """Return edges of the highest planar faces facing the supplied direction."""
    import math
    if isinstance(tolerance, bool) or not math.isfinite(tolerance) or tolerance <= 0:
        raise ValueError("tolerance must be finite and positive")
    direction = [0, 0, 1] if direction is None else direction
    if (not isinstance(direction, (list, tuple)) or len(direction) != 3 or
            any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)
                for v in direction)):
        raise ValueError("direction must contain three finite numbers")
    length = math.sqrt(sum(v*v for v in direction))
    if length == 0:
        raise ValueError("direction must be nonzero")
    axis = [v / length for v in direction]
    body = objects.get(body_id)
    if not isinstance(body, package.Body):
        raise ValueError("body_id must reference a body")
    candidates = []
    observed = []
    face_types = {}
    for face in body.get_faces:
        face_type = face.get_face_type()
        face_types[face_type] = face_types.get(face_type, 0) + 1
        if face_type != "planar":
            continue
        normal = face.get_normal()
        n = [normal.x, normal.y, normal.z]
        magnitude = math.sqrt(sum(v*v for v in n))
        cosine = sum(a*b for a, b in zip(n, axis)) / magnitude if magnitude else 0
        observed.append({"tag": int(face.tag), "normal": n, "alignment": cosine})
        if cosine >= 1 - min(tolerance, 0.01):
            point = face.get_point_at_uv(0.5, 0.5)
            height = sum(a*b for a, b in zip((point.x, point.y, point.z), axis))
            candidates.append((height, face))
    if not candidates:
        raise ValueError("No planar faces aligned with direction {}. Face types: {}. Planar face normals: {}".format(
            axis, face_types, observed))
    height = max(z for z, _ in candidates)
    faces = [face for z, face in candidates if abs(z - height) <= tolerance]
    edges = {}
    for face in faces:
        for edge in face.get_edges():
            edges[edge.tag] = edge
    return faces, list(edges.values()), height


def highlight_entities(objects, ids, highlighted, clear=False):
    """Highlight native displayable objects in the interactive NX window."""
    if clear:
        for native in list(highlighted.values()):
            try:
                native.Unhighlight()
            except Exception:
                pass
        highlighted.clear()
    if not isinstance(ids, list):
        raise ValueError("object_ids must be a list")
    natives = []
    for oid in ids:
        obj = objects.get(oid)
        native = getattr(obj, "to_nx", None)
        if not callable(getattr(native, "Highlight", None)):
            raise ValueError("Object cannot be highlighted: " + str(oid))
        natives.append(native)
    for native in natives:
        native.Highlight()
        highlighted[int(native.Tag)] = native
    return {"highlighted_count": len(highlighted)}
