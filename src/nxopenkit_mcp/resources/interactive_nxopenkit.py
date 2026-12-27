# nx: threaded
"""Resident NX journal bridge that runs NXOpenKit calls on NX's UI thread."""

import builtins
import ctypes
import importlib
import inspect
import json
import math
import os
import queue
import socket
import sys
import threading
import traceback
import uuid
import warnings
from ctypes import wintypes
from dataclasses import fields, is_dataclass
from enum import Enum
from fnmatch import fnmatchcase


HOST = "127.0.0.1"
MAX_REQUEST_BYTES = 1024 * 1024
MAX_OBJECT_HANDLES = 4096
TIMER_INTERVAL_MS = 50
STATE_NAME = "_nxopenkit_interactive_bridge_state"


# Keep this journal self-contained for NX's Play Journal command.
# The batch equivalent is in extrude_support.py.
def _enum(path, member):
    value = importlib.import_module("NXOpen.GeometricUtilities")
    for component in path.split("."):
        value = getattr(value, component)
    try:
        return getattr(value, member)
    except AttributeError:
        raise ValueError("Unknown NX enum member {}.{}".format(path, member))


def create_extrude(package, parameters, objects, return_feature=False):
    part = package.Part
    if part.work_part() is None:
        raise RuntimeError("No work part is open")

    def select(name_key, ids_key, getter):
        name = parameters.get(name_key) or ""
        ids = parameters.get(ids_key) or []
        if name and ids:
            raise ValueError("Use either {} or {}".format(name_key, ids_key))
        if ids:
            try:
                return [objects[object_id] for object_id in ids]
            except KeyError as exc:
                raise ValueError("Unknown or expired NXOpenKit object id: {}".format(exc.args[0]))
        return getter(name) if name else []

    curves = select("profile_name", "profile_ids", part.get_curves)
    if not curves:
        raise ValueError("Provide a profile_name or profile_ids matching existing curves")
    targets = select("target_name", "target_ids", part.get_bodies)
    boolean_type = parameters.get("boolean_type") or ""
    if boolean_type and boolean_type != "Create" and not targets:
        raise ValueError("A non-Create boolean operation requires target bodies")
    if targets and (not boolean_type or boolean_type == "Create"):
        raise ValueError("Target bodies require a non-Create boolean operation")

    direction = parameters.get("direction")
    if direction is None:
        direction = [0, 0, 1]
    if len(direction) != 3 or not all(math.isfinite(float(v)) for v in direction):
        raise ValueError("Direction must contain three finite numbers")
    if not any(float(v) != 0 for v in direction):
        raise ValueError("Direction must be nonzero")

    style = parameters.get("body_style") or ""
    tolerance = parameters.get("tolerance")
    offset_type = parameters.get("offset_type") or ""
    draft_type = parameters.get("draft_type") or ""
    draft_option = parameters.get("draft_option") or ""
    if draft_option and not draft_type:
        raise ValueError("draft_option requires draft_type")

    # Resolve enum names before creating the NX builder.
    body_enum = _enum("FeatureOptions.BodyStyle", style) if style else None
    offset_enum = _enum("Type", offset_type) if offset_type else None
    boolean_enum = _enum("BooleanOperation.BooleanType", boolean_type) if boolean_type else None
    draft_enum = _enum("SimpleDraft.SimpleDraftType", draft_type) if draft_type else None
    angle_enum = _enum("MultiDraft.AngleOption", draft_option) if draft_option else None
    limits = []
    for side in ("start", "end"):
        limit_type = parameters.get(side + "_limit_type") or ""
        target_id = parameters.get(side + "_limit_target_id") or ""
        if target_id and not limit_type:
            raise ValueError("{} limit target requires a limit type".format(side))
        if target_id and target_id not in objects:
            raise ValueError("Unknown or expired NXOpenKit object id: {}".format(target_id))
        target = objects[target_id].to_nx if target_id else None
        limits.append((_enum("Extend.ExtendType", limit_type) if limit_type else None, target))

    builder = package.ExtrudeFeature.create_extrude(
        curves,
        start_distance=parameters["start_distance"],
        end_distance=parameters.get("end_distance"),
        direction=package.Vector3d(*direction),
    )
    for side, (limit_type, target) in zip(("StartExtend", "EndExtend"), limits):
        if limit_type is not None:
            limit = getattr(builder.nx_builder.Limits, side)
            limit.TrimType = limit_type
            if target is not None:
                limit.Target = target
    if style:
        if tolerance is None:
            builder.settings(body_type=body_enum)
        else:
            builder.settings(body_type=body_enum, tolerance=tolerance)
    elif tolerance is not None:
        builder.settings(tolerance=tolerance)
    if offset_type:
        builder.offset(offset_enum, parameters.get("end_offset", 0), parameters.get("start_offset"))
    if boolean_type:
        builder.boolean(boolean_enum, targets)
    if draft_type:
        if draft_option:
            builder.draft(draft_enum, parameters.get("draft_angle", 0), angle_enum)
        else:
            builder.draft(draft_enum, parameters.get("draft_angle", 0))
    feature = builder.commit_feature()
    return feature if return_feature else "Created extrude feature: {}".format(getattr(feature, "name", "Extrude"))



# BEGIN GENERATED ENTITY SERVICE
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
# END GENERATED ENTITY SERVICE


# BEGIN GENERATED FEATURE SERVICE
class FeatureSpec:
    def __init__(self, class_name, factories, operations=(), direct=(),
                 commit_method="commit_feature", construct=False):
        self.class_name = class_name
        self.factories = factories
        self.operations = operations
        self.direct = direct
        self.commit_method = commit_method
        self.construct = construct


def public_symbols(package):
    """Include public NXOpenKit classes omitted from older __all__ lists."""
    names = set(getattr(package, "__all__", ()))
    for name in dir(package):
        value = getattr(package, name, None)
        if not name.startswith("_") and isinstance(value, type) and getattr(value, "__module__", "").startswith("nxopenkit"):
            names.add(name)
    return sorted(name for name in names if not name.startswith("_") and hasattr(package, name))


def resolve_kit_token(package, value, resolve):
    """Decode explicitly typed NXOpenKit values, enums, classes and mappings."""
    if set(value) == {"$kit_enum", "name"}:
        parts = value["$kit_enum"].split(".")
        if not parts or parts[0] not in public_symbols(package) or any(p.startswith("_") for p in parts):
            raise ValueError("Invalid NXOpenKit enum path")
        enum_type = getattr(package, parts[0])
        for part in parts[1:]:
            enum_type = getattr(enum_type, part)
        if not isinstance(enum_type, type) or not issubclass(enum_type, Enum):
            raise ValueError("Expected an NXOpenKit enum")
        return enum_type[value["name"]]
    if set(value) == {"$type"}:
        if value["$type"] not in public_symbols(package):
            raise ValueError("Unknown NXOpenKit type")
        return getattr(package, value["$type"])
    if "$value" in value and not set(value) - {"$value", "args"}:
        kind = value["$value"]
        counts = {"Vector3d": 3, "Point3d": 3, "Matrix3X3": 9}
        args = resolve(value.get("args", []))
        if kind not in counts or not isinstance(args, list) or len(args) != counts[kind]:
            raise ValueError("Invalid NXOpenKit value constructor")
        return getattr(package, kind)(*args)
    if set(value) == {"$map"}:
        return {resolve(key): resolve(item) for key, item in value["$map"]}
    raise ValueError("Invalid NXOpenKit value token")


def marshal_kit_value(value, marshal):
    """Serialize NXOpenKit result records and reusable value objects."""
    if isinstance(value, Enum):
        return True, {"enum_type": type(value).__name__, "name": value.name, "value": value.value}
    if is_dataclass(value) and not isinstance(value, type):
        return True, {field.name: marshal(getattr(value, field.name)) for field in fields(value)}
    kind = type(value).__name__
    if getattr(type(value), "__module__", "").startswith("nxopenkit.maths"):
        if kind in ("Point3d", "Vector3d"):
            return True, {"$value": kind, "args": [value.x, value.y, value.z]}
        if kind == "Matrix3X3":
            return True, {"$value": kind, "args": [getattr(value, key) for key in
                         ("Xx", "Xy", "Xz", "Yx", "Yy", "Yz", "Zx", "Zy", "Zz")]}
    return False, None


# The registry is the extension point for NXOpenKit feature families.
FEATURES = {
    "block": FeatureSpec("BlockFeature", (
        "create_by_origin_lengths", "create_by_two_points_height",
        "create_by_two_diagonal_points"), ("boolean", "settings")),
    "boolean": FeatureSpec("BooleanFeature", (
        "create_unit", "create_subtract", "create_intersect"), ("settings",)),
    "composite_curve": FeatureSpec("CompositeCurveFeature", (
        "create_by_curves", "create_by_connected_curves", "create_by_tangent_curves",
        "create_by_connected_edges", "create_by_tangent_edges"),
        ("settings", "join_curve", "advance_curve_fit")),
    "cylinder": FeatureSpec("CylinderFeature", (
        "create_by_arc_height", "create_by_axis_diameter_height"), ("boolean", "settings")),
    "datum_axis": FeatureSpec("DatumAxisFeature", (
        "create_by_intersection", "create_on_curve_or_face_axis", "create_by_point_direction",
        "create_on_curves_vector", "create_along_x_direction", "create_along_y_direction",
        "create_along_z_direction"), ("axis_orientation", "settings", "resize")),
    "datum_csys": FeatureSpec("DatumCsysFeature", (
        "create_by_xy_vector", "create_by_xz_dir", "create_by_yz_dir",
        "create_by_plane_y_dir", "create_by_plane_x_dir", "create_by_three_planes"),
        ("settings",)),
    "datum_plane": FeatureSpec("DatumPlaneFeature", (
        "create_by_through_object", "create_at_distance", "create_at_angle", "create_by_bisector",
        "create_by_curve_point", "create_by_one_point", "create_by_two_points",
        "create_by_three_points", "create_by_point_direction", "create_by_face_point",
        "create_by_tangent_one_face", "create_by_tangent_through_line",
        "create_by_tangent_two_faces", "create_by_tangent_angle_to_plane", "create_on_curves",
        "create_by_two_lines", "create_along_yz_plane", "create_along_xy_plane",
        "create_along_zx_plane", "create_along_vector"),
        ("plane_orientation", "offset", "settings", "set_plane_corner")),
    "extrude": FeatureSpec("ExtrudeFeature", ("create_extrude",),
                           ("settings", "offset", "boolean", "draft")),
    "point": FeatureSpec("PointFeature", (
        "create_from_point3d", "create_from_coordinates", "create_from_array", "create_on_curve",
        "create_on_face", "create_between_points", "create_at_center",
        "create_at_curves_intersection", "create_offset_point",
        "create_at_faces_curves_intersection", "create_at_plane_curves_intersection")),
    "revolve": FeatureSpec("RevolveFeature", ("create_revolve",),
                           ("settings", "boolean", "offset")),
    "sphere": FeatureSpec("SphereFeature", (
        "create_by_arc", "create_by_center_point_diameter"), ("boolean", "settings")),
    "hole": FeatureSpec("HoleFeature", ("create_simple", "create_counterbore", "create_countersink"),
                        ("boolean", "settings")),
    "trim_body": FeatureSpec("TrimBodyFeature", ("create_by_face", "create_by_datum_plane",
                            "create_by_plane"), ("settings",)),
    "edge_blend": FeatureSpec("EdgeBlendFeature", ("create_by_edges", "create_by_variable_radius",
                              "create_from_selection", "create_from_selection_mm", "apply_to_selection_mm"),
                              ("add_edge_set", "add_variable_radius", "settings"),
                              direct=("apply_to_selection_mm",)),
    "face_blend": FeatureSpec("FaceBlendFeature", ("create_by_faces", "create_by_three_faces",
                              "create_by_edges"), ("cross_section", "width_limits", "trim",
                              "settings", "help_point", "spine")),
    "chamfer": FeatureSpec("ChamferFeature", ("create_by_edges", "create_by_two_offsets",
                           "create_by_offset_and_angle"), ("settings",)),
    "pattern": FeatureSpec("PatternFeature", ("create_by_linear", "create_by_circular",
                           "create_by_along_path")),
    "sketch": FeatureSpec("SketchFeature", ("create_by_plane", "create_by_face",
                          "create_by_datumplane"), commit_method="commit_sketch"),
    "step_export": FeatureSpec("ExportStepFeature", ("export",), ("data_export", "advanced"),
                               commit_method="commit", construct=True),
}

# Dedicated MCP tools use these stable names even when NX loads an older kit.
ADDITIONAL_FEATURES = {
    "assemble": FeatureSpec("AssembleFeature", ("create_by_part",), ("settings",)),
    "assembly_cut": FeatureSpec("AssemblyCutFeature", ("create_by_bodies",), ("settings",)),
    "spline": FeatureSpec("SplineFeature", ("create_by_poles", "create_through_points")),
    "wave_link": FeatureSpec("WaveLinkFeature", (
        "create_by_bodies", "create_by_faces", "create_by_curves", "create_by_points",
        "create_by_datums"), ("settings",)),
    "bounded_plane": FeatureSpec("BoundedPlaneFeature", ("create_by_curves",)),
    "bridge_curve": FeatureSpec("BridgeCurveFeature",
        ("create_by_curves",), ("connectivity", "continuity", "endpoint_directions", "constraint_faces", "radius_constraint", "shape_control", "settings")),
    "bridge_surface": FeatureSpec("BridgeSurfaceFeature", ("create_by_edges",), ("settings",)),
    "circular_blend_curve": FeatureSpec("CircularBlendCurveFeature",
        ("create_by_radius",), ("settings",)),
    "combined_projection": FeatureSpec("CombinedProjectionFeature", ("create_by_curves",)),
    "cone": FeatureSpec("ConeFeature",
        ("create_by_diameters_and_height", "create_by_diameters_and_half_angle", "create_by_base_diameter_height_and_half_angle", "create_by_top_diameter_height_and_half_angle", "create_by_two_coaxial_arcs"), ("boolean", "settings")),
    "copy_face": FeatureSpec("CopyFaceFeature", ("create_by_direction",), ("paste",)),
    "curve_on_surface": FeatureSpec("CurveOnSurfaceFeature", ("create_by_points",)),
    "delete_body": FeatureSpec("DeleteBodyFeature", ("create_by_bodies",), ("settings",)),
    "delete_edge": FeatureSpec("DeleteEdgeFeature", ("create_by_edges",)),
    "delete_face": FeatureSpec("DeleteFaceFeature",
        ("create_by_faces",), ("settings", "blend_limits", "hole_limit")),
    "divide_face": FeatureSpec("DivideFaceFeature", ("create_by_tools",), ("settings", "projection")),
    "draft": FeatureSpec("DraftFeature",
        ("create_by_faces", "create_by_edges", "create_by_tangent_faces", "create_by_parting_edges"), ("faces_to_draft", "edges_to_draft", "settings")),
    "emboss_body": FeatureSpec("EmbossBodyFeature", ("create_by_bodies",), ("settings",)),
    "emboss": FeatureSpec("EmbossFeature", ("create_by_curves",), ("settings",)),
    "extend_sheet": FeatureSpec("ExtendSheetFeature", ("create_by_edges",), ("settings",)),
    "extension": FeatureSpec("ExtensionFeature", ("create_by_length",), ("settings",)),
    "extract_geometry": FeatureSpec("ExtractGeometryFeature",
        ("create_by_faces", "create_by_bodies", "create_by_face_chain", "create_by_curves"), ("settings",)),
    "fit_curve": FeatureSpec("FitCurveFeature", ("create_by_points",), ("settings",)),
    "fit_surface": FeatureSpec("FitSurfaceFeature", ("create_by_targets",), ("settings",)),
    "flow_blend": FeatureSpec("FlowBlendFeature", ("create_by_edges",), ("settings",)),
    "helix": FeatureSpec("HelixFeature", ("create_by_pitch_and_turns",), ("settings",)),
    "intersection_curve": FeatureSpec("IntersectionCurveFeature", ("create_by_faces",), ("settings",)),
    "isoparametric_curve": FeatureSpec("IsoparametricCurveFeature", ("create_by_face",), ("settings",)),
    "join_curves": FeatureSpec("JoinCurvesFeature", ("create_by_curves",), ("settings",)),
    "law_curve": FeatureSpec("LawCurveFeature", ("create_by_coordinates",), ("linear_law",)),
    "law_extension": FeatureSpec("LawExtensionFeature", ("create_by_faces",), ("settings",)),
    "mid_surface": FeatureSpec("MidSurfaceFeature", ("create_by_body",), ("settings",)),
    "mirror_body": FeatureSpec("MirrorBodyFeature", ("create",), construct=True),
    "mirror_curve": FeatureSpec("MirrorCurveFeature", ("create_by_plane",)),
    "mirror_face": FeatureSpec("MirrorFaceFeature", ("create_by_plane",)),
    "mirror": FeatureSpec("MirrorFeature", ("create",), construct=True),
    "move_body": FeatureSpec("MoveBodyFeature", ("create_by_direction",)),
    "move_face": FeatureSpec("MoveFaceFeature", ("create_by_direction",), ("settings",)),
    "n_sided_surface": FeatureSpec("NSidedSurfaceFeature", ("create_by_boundary",), ("settings",)),
    "offset_curve": FeatureSpec("OffsetCurveFeature", ("create_by_distance",), ("settings",)),
    "offset_face": FeatureSpec("OffsetFaceFeature", ("create_by_faces",), ("settings",)),
    "offset_surface": FeatureSpec("OffsetSurfaceFeature",
        ("create_by_faces",), ("feature", "partial_result", "settings")),
    "patch": FeatureSpec("PatchFeature", ("create_by_bodies",), ("settings",)),
    "patch_openings": FeatureSpec("PatchOpeningsFeature", ("create_by_edges",), ("settings",)),
    "perpendicular": FeatureSpec("PerpendicularFeature", ("create_by_faces",), ("through_point",)),
    "point_set": FeatureSpec("PointSetFeature", ("create_by_curves",), ("settings",)),
    "project_curve": FeatureSpec("ProjectCurveFeature",
        ("create_by_faces",), ("project_along", "project_normal")),
    "radiate_face": FeatureSpec("RadiateFaceFeature", ("create_by_offset",), ("settings",)),
    "refit_face": FeatureSpec("RefitFaceFeature", ("create_by_face",), ("fit_to", "settings")),
    "replace_blend": FeatureSpec("ReplaceBlendFeature", ("create_by_faces",), ("settings",)),
    "replace_face": FeatureSpec("ReplaceFaceFeature", ("create_by_faces",), ("settings", "offset")),
    "replace": FeatureSpec("ReplaceFeature", ("create_by_features",), ("settings",)),
    "resize_blend": FeatureSpec("ResizeBlendFeature", ("create_by_faces",)),
    "resize_chamfer": FeatureSpec("ResizeChamferFeature",
        ("create_symmetric",), ("asymmetric", "offset_and_angle")),
    "resize_face": FeatureSpec("ResizeFaceFeature", ("create_by_diameter",)),
    "resize_hole": FeatureSpec("ResizeHoleFeature", ("create_simple",), ("settings",)),
    "resize_plane": FeatureSpec("ResizePlaneFeature", ("create_by_corners",), ("settings",)),
    "rib": FeatureSpec("RibFeature", ("create_by_profile",), ("walls", "cap", "draft")),
    "ribbon": FeatureSpec("RibbonFeature", ("create_by_offset",), ("settings",)),
    "ruled_surface": FeatureSpec("RuledSurfaceFeature", ("create_by_sections",), ("settings",)),
    "scale_body": FeatureSpec("ScaleBodyFeature",
        ("create_uniform",), ("uniform_scale", "general_scale", "axisymmetric_scale")),
    "section_curve": FeatureSpec("SectionCurveFeature", ("create_by_planes",), ("settings",)),
    "sew": FeatureSpec("SewFeature", ("create_by_sheets",), ("settings",)),
    "shell": FeatureSpec("ShellFeature", ("create_by_body",), ("settings",)),
    "snip_surface": FeatureSpec("SnipSurfaceFeature", ("create_by_plane",), ("region",)),
    "split_body": FeatureSpec("SplitBodyFeature", ("create",), construct=True),
    "split_face": FeatureSpec("SplitFaceFeature", ("create_by_tools",), ("settings", "projection")),
    "studio_surface": FeatureSpec("StudioSurfaceFeature", ("create_by_sections",), ("settings",)),
    "styled_sweep": FeatureSpec("StyledSweepFeature", ("create_by_sections",), ("settings",)),
    "swept": FeatureSpec("SweptFeature",
        ("create_by_profile_and_guide", "create_by_sections_and_guides"), ("settings",)),
    "tangent": FeatureSpec("TangentFeature", ("create_by_faces",), ("through_point",)),
    "text": FeatureSpec("TextFeature", ("create_planar",), ("settings",)),
    "thicken": FeatureSpec("ThickenFeature", ("create_by_faces",), ("settings",)),
    "thread": FeatureSpec("ThreadFeature", ("create_by_diameters", "create_by_standard"), ("settings",)),
    "through_curve_mesh": FeatureSpec("ThroughCurveMeshFeature",
        ("create_by_sections",), ("settings", "output")),
    "through_curves": FeatureSpec("ThroughCurvesFeature", ("create_by_sections",), ("settings",)),
    "trim_curve": FeatureSpec("TrimCurveFeature",
        ("create_by_boundary",), ("select_region", "settings")),
    "trim_sheet": FeatureSpec("TrimSheetFeature",
        ("create_by_curves",), ("settings", "project_along", "project_normal")),
    "tube": FeatureSpec("TubeFeature", ("create_by_path",), ("settings",)),
    "unsew": FeatureSpec("UnsewFeature", ("create_by_faces",), ("settings",)),
    "untrim": FeatureSpec("UntrimFeature", ("create_by_faces",), ("settings",)),
    "variable_offset_face": FeatureSpec("VariableOffsetFaceFeature",
        ("create_by_regions",), ("settings",)),
    "variable_sweep": FeatureSpec("VariableSweepFeature", ("create_by_sections",)),
    "wrap": FeatureSpec("WrapFeature", ("create_by_faces",), ("settings",)),
}
FEATURES.update(ADDITIONAL_FEATURES)


def _feature_key(name):
    return name.lower().replace("_", "").replace("-", "").replace(" ", "")


def _signature(method):
    try:
        return str(inspect.signature(method))
    except (TypeError, ValueError):
        return None


def feature_registry(package):
    """Extend the known registry with public builders in the loaded NXOpenKit."""
    import re
    registry = dict(FEATURES)
    base = getattr(package, "FeatureBuilder", None)
    if not isinstance(base, type):
        return registry
    known = {_feature_key(key) for key in registry}
    for name in public_symbols(package):
        if not name.endswith("Feature"):
            continue
        cls = getattr(package, name)
        if not isinstance(cls, type) or not issubclass(cls, base):
            continue
        key = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name[:-7]).lower()
        if _feature_key(key) in known:
            continue
        factories, operations = [], []
        for member in dir(cls):
            if member.startswith("_"):
                continue
            descriptor = inspect.getattr_static(cls, member)
            if member.startswith("create_") and isinstance(descriptor, classmethod):
                factories.append(member)
            elif (inspect.isroutine(descriptor) and hasattr(descriptor, "__wrapped__")
                  and member not in ("commit", "commit_feature", "destroy", "apply_changes", "edit")):
                # NXOpenKit's builder_operation decorator wraps fluent options.
                operations.append(member)
        if factories:
            registry[key] = FeatureSpec(name, tuple(factories), tuple(operations))
            known.add(_feature_key(key))
    return registry


def _builder_method(cls, spec, name):
    if cls is None:
        return None
    if spec.construct and name in spec.factories:
        return cls
    return getattr(cls, name, None)


class FeatureService:
    def __init__(self, package, resolve, marshal):
        self.package = package
        self.resolve = resolve
        self.marshal = marshal
        self.registry = feature_registry(package)

    def _spec(self, name):
        for key, spec in self.registry.items():
            if _feature_key(key) == _feature_key(name):
                return key, spec
        raise ValueError("Unknown feature type {}. Use feature_catalog for supported types.".format(name))

    def _value(self, value):
        if isinstance(value, list):
            return [self._value(item) for item in value]
        if isinstance(value, dict):
            if any(key in value for key in ("$value", "$kit_enum", "$type", "$map")):
                return resolve_kit_token(self.package, value, self._value)
            if "$ref" in value or "$enum" in value:
                return self.resolve(value)
            return {key: self._value(item) for key, item in value.items()}
        return value

    def catalog(self, feature_type="", summary=False):
        specs = [self._spec(feature_type)] if feature_type else self.registry.items()
        result = {}
        for key, spec in specs:
            cls = getattr(self.package, spec.class_name, None)
            if summary:
                result[key] = {"class_name": spec.class_name, "factories": [
                    name for name in spec.factories if callable(_builder_method(cls, spec, name))]}
                result[key]["available"] = bool(result[key]["factories"])
                continue
            methods = {}
            for name in spec.factories + spec.operations:
                method = _builder_method(cls, spec, name)
                methods[name] = {"available": callable(method), "signature": _signature(method) if callable(method) else None}
            result[key] = {"class_name": spec.class_name, "factories": list(spec.factories),
                           "operations": list(spec.operations), "methods": methods}
            result[key]["available"] = any(methods[name]["available"] for name in spec.factories)
            if cls:
                enums = {}
                for name in dir(cls):
                    if name.startswith("_"):
                        continue
                    member = inspect.getattr_static(cls, name)
                    if isinstance(member, type) and issubclass(member, Enum):
                        enums[name] = list(member.__members__)
                if enums:
                    result[key]["enums"] = enums
        return result

    def _existing(self, feature_type, object_id, method):
        key, spec = self._spec(feature_type)
        cls = getattr(self.package, spec.class_name, None)
        if key in ("assemble", "replace", "step_export") or not callable(getattr(cls, method, None)):
            raise ValueError("This NXOpenKit version does not support {} for {}".format(method, key))
        feature = self.resolve({"$ref": object_id})
        if not isinstance(feature, self.package.Feature):
            raise ValueError("object_id must reference a committed feature")
        return key, cls, feature

    def inspect_feature(self, feature_type, object_id):
        key, cls, feature = self._existing(feature_type, object_id, "get_properties")
        snapshot = cls.get_properties(feature)
        # Extrude has a fixed schema, while shared builders use the actual expressions.
        schema = cls.get_schema() if key == "extrude" else cls.get_schema(feature)
        return self.marshal({"snapshot": snapshot, "schema": schema})

    def update_feature(self, feature_type, object_id, changes_json, preview=True, replace_formulas=False):
        if type(preview) is not bool or type(replace_formulas) is not bool:
            raise ValueError("preview and replace_formulas must be booleans")
        changes = json.loads(changes_json)
        if not isinstance(changes, dict) or not changes:
            raise ValueError("changes_json must be a nonempty JSON object")
        method = "preview_changes" if preview else "update_properties"
        _, cls, feature = self._existing(feature_type, object_id, method)
        result = getattr(cls, method)(feature, self._value(changes), replace_formulas=replace_formulas)
        if preview:
            return {"preview": True, "committed": False}
        return self.marshal(result)

    def create(self, feature_type, method_name, arguments_json="[]",
               keyword_arguments_json="{}", options_json="[]"):
        key, spec = self._spec(feature_type)
        if method_name not in spec.factories:
            raise ValueError("Unsupported {} factory {}. Available: {}".format(
                key, method_name, ", ".join(spec.factories)))
        if self.package.Part.work_part() is None:
            raise RuntimeError("No work part is open")
        cls = getattr(self.package, spec.class_name, None)
        factory = _builder_method(cls, spec, method_name)
        if not callable(factory):
            raise ValueError("This NXOpenKit version lacks {}.{}".format(spec.class_name, method_name))
        args = json.loads(arguments_json)
        kwargs = json.loads(keyword_arguments_json)
        options = json.loads(options_json)
        if not isinstance(args, list) or not isinstance(kwargs, dict) or not isinstance(options, list):
            raise ValueError("Expected JSON array arguments, object keyword arguments and array options")
        prepared = []
        for option in options:
            if not isinstance(option, dict) or set(option) - {"method", "args", "kwargs"}:
                raise ValueError("Each option must contain method, args and/or kwargs")
            method = option.get("method")
            if method not in spec.operations:
                raise ValueError("Unsupported {} operation: {}".format(key, method))
            opt_args, opt_kwargs = option.get("args", []), option.get("kwargs", {})
            if not isinstance(opt_args, list) or not isinstance(opt_kwargs, dict):
                raise ValueError("Option args must be an array and kwargs an object")
            operation = getattr(cls, method, None)
            if not callable(operation):
                raise ValueError("This NXOpenKit version lacks {}.{}".format(spec.class_name, method))
            prepared.append((method, self._value(opt_args), self._value(opt_kwargs)))
        args, kwargs = self._value(args), self._value(kwargs)
        if method_name in spec.direct and prepared:
            raise ValueError("This factory returns an entity directly and accepts no builder operations")
        builder = factory(*args, **kwargs)
        if method_name in spec.direct:
            return self.marshal(builder)
        try:
            for method, opt_args, opt_kwargs in prepared:
                getattr(builder, method)(*opt_args, **opt_kwargs)
            result = getattr(builder, spec.commit_method)()
            return self.marshal(result) if result is not None else {"status": "completed"}
        finally:
            destroy = getattr(builder, "destroy", None)
            if callable(destroy):
                destroy()


SKETCH_METHODS = (
    "dimension_between", "dimension_length", "dimension_point_to_point", "dimension_perpendicular",
    "dimension_cylindrical", "dimension_horizontal", "dimension_vertical", "dimension_angle",
    "dimension_radius", "dimension_diameter", "dimension_perimeter",
    "constrain_horizontal", "constrain_vertical", "constrain_fixed", "constrain_fully_fixed",
    "constrain_parallel", "constrain_perpendicular", "constrain_collinear", "constrain_equal_length",
    "constrain_equal_radius", "constrain_concentric", "constrain_coincident", "constrain_tangent",
    "constrain_midpoint", "constrain_point_on_curve", "activate", "deactivate", "map_point",
    "is_fully_constrained", "degrees_of_freedom", "is_active", "local_update", "update",
    "update_geometry_display", "get_all_geometry", "get_geometry_by_name", "get_plane",
    "get_constraints", "get_dimensions", "get_constraint_status", "get_profile", "validate_profile",
    "is_closed", "get_profile_loops", "get_profile_perimeter", "get_profile_area", "add_geometry",
    "delete_constraints_on_geometries", "create_line", "create_point", "create_arc", "create_circle",
    "create_spline", "create_fillet", "chamfer", "trim", "extend", "corner", "include", "offset",
    "mirror", "pattern",
)

SKETCH_READ_ONLY = (
    "is_active", "map_point", "get_all_geometry", "get_geometry_by_name", "get_plane",
    "get_constraints", "get_dimensions", "get_profile", "validate_profile", "is_closed",
    "get_profile_loops", "get_profile_perimeter", "get_profile_area",
)


class SketchService:
    """Dispatch the NXOpenKit sketch editor while managing activation."""

    def __init__(self, package, resolve, marshal):
        self.package, self.resolve, self.marshal = package, resolve, marshal
        self.codec = FeatureService(package, resolve, marshal)

    def catalog(self):
        cls = self.package.Sketch
        return {name: {"available": callable(getattr(cls, name, None)),
                       "signature": _signature(getattr(cls, name, None))}
                for name in SKETCH_METHODS}

    def call(self, object_id, method_name, arguments_json="[]", keyword_arguments_json="{}"):
        if method_name not in SKETCH_METHODS:
            raise ValueError("Unsupported sketch operation: {}".format(method_name))
        sketch = self.resolve({"$ref": object_id})
        if not isinstance(sketch, self.package.Sketch):
            raise TypeError("object_id must reference an NXOpenKit Sketch")
        args, kwargs = json.loads(arguments_json), json.loads(keyword_arguments_json)
        if not isinstance(args, list) or not isinstance(kwargs, dict):
            raise ValueError("Expected JSON array arguments and object keyword arguments")
        args, kwargs = self.codec._value(args), self.codec._value(kwargs)
        method = getattr(sketch, method_name, None)
        if not callable(method):
            raise ValueError("This NXOpenKit version lacks Sketch.{}".format(method_name))
        manage = method_name not in SKETCH_READ_ONLY + ("activate", "deactivate")
        activated = manage and not sketch.is_active()
        if activated:
            session = self.package.Session.session()
            active = getattr(session, "ActiveSketch", None)
            if active is not None and active.Tag != sketch.to_nx.Tag:
                raise RuntimeError("Another sketch is active. Deactivate it before editing this sketch.")
            sketch.activate(reorient=False)
        try:
            return self.marshal(method(*args, **kwargs))
        finally:
            if activated:
                sketch.deactivate(reorient=False)
# END GENERATED FEATURE SERVICE


# BEGIN GENERATED PROTOCOL
"""Shared bridge protocol. Embedded in the NX journal by sync_protocol.py."""
import hashlib
import hmac
import json
import os
import secrets
import socket
import threading
import time
from collections import OrderedDict

PROTOCOL_VERSION = 1
MAX_MESSAGE_BYTES = 1024 * 1024
READ_COMMANDS = frozenset(("nxopenkit_api", "nxopenkit_version", "feature_catalog",
                           "sketch_catalog", "find_entities", "get_nx_selection",
                           "nxopenkit_get_property", "inspect_top_face_edges", "inspect_feature"))


def package_info(package):
    """Identify the installed files behind the package imported by this bridge."""
    from pathlib import Path
    path = Path(package.__file__).resolve()
    root = path.parent
    digest = hashlib.sha256()
    for file in sorted(root.rglob("*")):
        if file.suffix.lower() not in (".py", ".pyd", ".so") or not file.is_file():
            continue
        digest.update(file.relative_to(root).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(hashlib.sha256(file.read_bytes()).digest())
    return {"path": str(path), "version": getattr(package, "__version__", "unknown"),
            "build_id": getattr(package, "__build_id__", None),
            "files_sha256": digest.hexdigest()}


def token_file():
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    return os.environ.get("NXOPENKIT_TOKEN_FILE") or os.path.join(base, "nxopenkit-mcp", "bridge.token")


def bridge_token():
    path = token_file()
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(fd, "w", encoding="ascii") as stream:
            stream.write(secrets.token_hex(32))
    for _ in range(20):
        with open(path, "r", encoding="ascii") as stream:
            token = stream.read().strip()
        if len(token) >= 32:
            return token
        time.sleep(0.05)
    raise ValueError("Bridge token file is incomplete")


def read_message(connection, max_bytes=MAX_MESSAGE_BYTES):
    data = bytearray()
    while b"\n" not in data:
        chunk = connection.recv(4096)
        if not chunk:
            raise ValueError("Connection closed before a complete message")
        data.extend(chunk)
        if len(data) > max_bytes:
            raise ValueError("Message exceeds configured size limit")
    return json.loads(bytes(data).split(b"\n", 1)[0].decode("utf-8"))


def envelope(success, operation, result=None, error=None, request_id=None, status=None):
    return dict(protocol_version=PROTOCOL_VERSION, success=success, operation=operation,
                result=result, error=error, request_id=request_id, status=status)


def failure(operation, code, message, request_id=None, status="failed"):
    return envelope(False, operation, error={"code": code, "message": str(message)},
                    request_id=request_id, status=status)


def validate_request(request, token):
    if not isinstance(request, dict) or request.get("protocol_version") != PROTOCOL_VERSION:
        raise ValueError("Unsupported protocol version")
    supplied = request.get("token")
    if not isinstance(supplied, str) or not hmac.compare_digest(supplied, token):
        raise PermissionError("Bridge authentication failed")
    if not isinstance(request.get("command"), str) or not isinstance(request.get("parameters", {}), dict):
        raise ValueError("Invalid command or parameters")
    rid = request.get("request_id")
    if not isinstance(rid, str) or len(rid) != 32 or any(c not in "0123456789abcdef" for c in rid):
        raise ValueError("Invalid request ID")


class OperationRegistry:
    """Retain request IDs for the bridge lifetime to prevent accidental replay."""
    def __init__(self, limit=10000):
        self.lock = threading.Lock()
        self.items = OrderedDict()
        self.limit = limit

    def submit(self, request):
        rid = request["request_id"]
        digest = hashlib.sha256(json.dumps([request["command"], request.get("parameters", {})],
                                           sort_keys=True).encode("utf-8")).hexdigest()
        with self.lock:
            if rid in self.items:
                item = self.items[rid]
                if item["digest"] != digest:
                    raise ValueError("Request ID reused with different parameters")
                return item, False
            if len(self.items) >= self.limit:
                raise RuntimeError("Operation history full; restart bridge after checking pending operations")
            item = {"digest": digest, "status": "queued", "done": threading.Event(),
                    "request": request, "response": None}
            self.items[rid] = item
            return item, True

    def status(self, rid):
        with self.lock:
            item = self.items.get(rid)
            return {"status": item["status"], "response": item["response"]} if item else {"status": "unknown"}

    def execute(self, item, dispatch):
        request = item["request"]
        rid, command = request["request_id"], request["command"]
        with self.lock:
            if item["status"] != "queued":
                return
            item["status"] = "running"
        try:
            result = dispatch(request)
            response = envelope(True, command, result=result, request_id=rid, status="completed")
        except Exception as exc:
            response = failure(command, type(exc).__name__, exc, rid)
            if command in ("inspect_top_face_edges", "highlight_top_face_edges", "highlight_entities"):
                import traceback
                response["error"]["traceback"] = traceback.format_exc()
        with self.lock:
            item["response"] = response
            item["status"] = response["status"]
            item["done"].set()


def handle_connection(connection, registry, token, enqueue, timeout):
    with connection:
        request = {}
        try:
            connection.settimeout(5)
            request = read_message(connection)
            validate_request(request, token)
            command = request["command"]
            if command == "get_operation_status":
                result = registry.status(request.get("parameters", {}).get("request_id"))
                response = envelope(True, command, result=result, request_id=request["request_id"], status="completed")
            else:
                item, fresh = registry.submit(request)
                if fresh:
                    enqueue(item)
                if item["done"].wait(timeout):
                    response = item["response"]
                else:
                    response = failure(command, "operation_pending", "Operation may still be running; query its status before retrying",
                                       request["request_id"], registry.status(request["request_id"])["status"])
        except Exception as exc:
            response = failure(request.get("command") if isinstance(request, dict) else None,
                               type(exc).__name__, exc,
                               request.get("request_id") if isinstance(request, dict) else None)
        try:
            connection.settimeout(5)
            connection.sendall((json.dumps(response) + "\n").encode("utf-8"))
        except OSError:
            pass


def approved_path(path, roots, overwrite=False):
    if not isinstance(path, str) or not os.path.isabs(path):
        raise ValueError("File paths must be absolute")
    resolved = os.path.normcase(os.path.realpath(path))
    allowed = False
    for root in roots:
        root = os.path.normcase(os.path.realpath(root))
        try:
            allowed = allowed or os.path.commonpath([root, resolved]) == root
        except ValueError:
            pass
    if not allowed:
        raise PermissionError("Path is outside configured file_roots: " + path)
    if not overwrite and os.path.exists(resolved):
        raise FileExistsError("Explicit overwrite permission required: " + path)
    return resolved


def save_work_part(part_class, parameters, config, close=False):
    """Check every destination before calling NXOpenKit's component-inclusive save."""
    work = part_class.work_part()
    if work is None:
        raise RuntimeError("No work part is open")
    roots = config.get("file_roots", [])
    overwrite = parameters.get("overwrite") is True
    path = parameters.get("file_path")
    if path is not None:
        if close:
            raise ValueError("save_and_close only supports the current part path")
        approved_path(path, roots, overwrite)
        part_class.save_as(path, deleteExistingFile=overwrite)
        return "Saved part: {}".format(path)
    if not overwrite:
        raise PermissionError("Saving in place requires overwrite=true")
    method = "save_and_close" if close else "save"
    save = getattr(part_class, method, None)
    if not callable(save):
        raise ValueError("This NXOpenKit build lacks Part.{}; upgrade NXOpenKit or use save_as".format(method))
    path = getattr(work.to_nx, "FullPath", None)
    if not path:
        raise ValueError("The work part has no saved path. Use save_as first.")
    approved_path(path, roots, True)
    if not callable(getattr(work, "components", None)):
        raise ValueError("This NXOpenKit build lacks Part.components for checking assembly paths")
    for component in work.components(recursive=True):
        prototype = component.get_prototype_part()
        if prototype is None:
            raise ValueError("Cannot verify save path for unloaded component: " + component.display_name)
        approved_path(prototype.to_nx.FullPath, roots, True)
    save()
    return {"file_path": path, "closed": close}


def check_policy(command, parameters, config):
    model_read = command == "model_operation" and parameters.get("operation") in (
        "validate", "export", "history", "inventory", "validate_names", "prepare_update")
    if config.get("read_only", False) and not model_read and command not in READ_COMMANDS and command not in ("stop_bridge", "bridge_info"):
        raise PermissionError("Bridge is configured read-only")
    roots = config.get("file_roots", [])
    def check(path, overwrite=False):
        return approved_path(path, roots, overwrite)
    if command == "model_operation" and parameters.get("operation") == "capture":
        check(parameters.get("arguments", {}).get("file"), False)
    if command == "open_part":
        check(parameters["file_path"], True)
    elif command == "save_part" and parameters.get("file_path") is not None:
        check(parameters["file_path"], parameters.get("overwrite") is True)
    elif command == "open_create_save":
        check(parameters["source_file"], True)
        check(parameters["destination_file"], parameters.get("overwrite") is True)
    elif command == "create_feature" and str(parameters.get("feature_type", "")).lower().replace("-", "").replace("_", "").replace(" ", "") == "assemble":
        args = json.loads(parameters.get("arguments_json", "[]"))
        kw = json.loads(parameters.get("keyword_arguments_json", "{}"))
        part = args[0] if args else kw.get("part")
        if isinstance(part, str):
            check(part, True)
    elif command == "create_feature" and str(parameters.get("feature_type", "")).lower().replace("-", "").replace("_", "").replace(" ", "") == "stepexport":
        args = json.loads(parameters.get("arguments_json", "[]"))
        kw = json.loads(parameters.get("keyword_arguments_json", "{}"))
        path = args[0] if args else kw.get("output_file")
        check(path, kw.get("overwrite") is True)
        if kw.get("settings_file"):
            check(kw["settings_file"], True)
    elif command in ("nxopenkit_invoke", "nxopenkit_set_property"):
        cls = parameters.get("class_name", "").lower()
        method = parameters.get("method_name", "").lower()
        if cls in ("exportstepfeature", "assemblefeature") or method == "create_by_part" or any(word in method for word in ("open", "save", "export", "import", "write")):
            raise PermissionError("Use the dedicated file tools for file operations")


def run_transaction(parameters, dispatch):
    """Execute model-only commands under an NX undo mark."""
    import NXOpen
    commands = parameters.get("commands")
    checks = parameters.get("checks", [])
    allowed = {"create_point", "create_block", "create_extrude", "create_feature", "model_operation"}
    if not isinstance(commands, list) or not commands or not isinstance(checks, list):
        raise ValueError("Expected nonempty commands and a checks list")
    for entry in commands:
        if not isinstance(entry, dict) or entry.get("command") not in allowed:
            raise ValueError("Transactions accept model creation commands only")
        if entry.get("command") == "model_operation" and entry.get("parameters", {}).get("operation") not in (
                "create", "commands", "name_all", "rename_bulk", "constrain"):
            raise ValueError("Only model mutations without file operations are allowed in transactions.")
        args = entry.get("parameters", {})
        if not isinstance(args, dict) or str(args.get("feature_type", "")).lower().replace("-", "").replace("_", "").replace(" ", "") == "stepexport":
            raise ValueError("File operations cannot run in a model transaction")
    ids = [entry["id"] for entry in commands if "id" in entry]
    if any(not isinstance(key, str) or not key for key in ids) or len(ids) != len(set(ids)):
        raise ValueError("Transaction IDs must be unique nonempty strings.")
    session = NXOpen.Session.GetSession()
    visibility = NXOpen.Session.MarkVisibility.Invisible
    mark = session.SetUndoMark(visibility, "NXOpenKit transaction")
    results, named = [], {}

    def resolve(value):
        if isinstance(value, dict) and "$result" in value:
            key = value["$result"]
            if key not in named:
                raise ValueError("Unknown or forward transaction result: " + str(key))
            result = named[key]
            for part in value.get("path", []):
                result = result[part]
            if isinstance(result, dict) and "object_id" in result:
                return {"$ref": result["object_id"]}
            return result
        if isinstance(value, dict):
            return {key: resolve(item) for key, item in value.items()}
        if isinstance(value, list):
            return [resolve(item) for item in value]
        return value

    try:
        for entry in commands:
            params = resolve(entry.get("parameters", {}))
            for key in ("arguments_json", "keyword_arguments_json", "options_json"):
                if isinstance(params.get(key), str):
                    params[key] = json.dumps(resolve(json.loads(params[key])))
            result = dispatch(dict(entry, parameters=params))
            results.append(result)
            if "id" in entry:
                named[entry["id"]] = result
        for check in checks:
            # Compare a value in a command result using a list of keys or indices.
            value = results
            for key in check["path"]:
                value = value[key]
            if value != check["equals"]:
                raise ValueError("Transaction validation failed at " + str(check["path"]))
    except Exception:
        try:
            session.UndoToMark(mark, None)
        finally:
            session.DeleteUndoMark(mark, None)
        raise
    session.DeleteUndoMark(mark, None)
    return {"committed": True, "results": results}


def run_open_create_save(parameters, dispatch):
    """Undo the point if creation or saving fails. File writes cannot be undone."""
    import NXOpen
    opened = dispatch({"command": "open_part", "parameters": {"file_path": parameters["source_file"]}})
    session = NXOpen.Session.GetSession()
    mark = session.SetUndoMark(NXOpen.Session.MarkVisibility.Invisible, "NXOpenKit point and save")
    try:
        point = dispatch({"command": "create_point", "parameters": {
            key: parameters[key] for key in ("x", "y", "z")}})
        saved = dispatch({"command": "save_part", "parameters": {
            "file_path": parameters["destination_file"], "overwrite": parameters.get("overwrite", False)}})
    except Exception:
        try:
            session.UndoToMark(mark, None)
        finally:
            session.DeleteUndoMark(mark, None)
        raise
    session.DeleteUndoMark(mark, None)
    return {"opened": opened, "point": point, "saved": saved}


def describe_created_feature(package, feature, marshal):
    """Return a consistent response with session handles and persistent IDs."""
    feature.naming(feature.name or None)
    result = package.ModelDefinition.describe_feature(feature)
    result["feature"]["object_id"] = marshal(feature)["object_id"]
    for record, body in zip(result["bodies"], feature.get_bodies()):
        record["object_id"] = marshal(body)["object_id"]
    return result

# END GENERATED PROTOCOL


def _read_config():
    configured = os.environ.get("NXOPENKIT_CONFIG")
    if configured:
        config_path = configured
    elif os.environ.get("APPDATA"):
        config_path = os.path.join(
            os.environ["APPDATA"], "nxopenkit-mcp", "config.json"
        )
    else:
        config_path = os.path.join(
            os.path.expanduser("~"), ".config", "nxopenkit-mcp", "config.json"
        )
    if os.path.isfile(config_path):
        with open(config_path, "r", encoding="utf-8") as stream:
            return json.load(stream)
    return {}


CONFIG = _read_config()
PORT = int(os.environ.get("NXOPENKIT_PORT", CONFIG.get("port", 9002)))
DEFAULT_SITE_PACKAGES = os.environ.get(
    "NXOPENKIT_SITE_PACKAGES", CONFIG.get("nxopenkit_site_packages") or ""
)
DEFAULT_NX_ROOT = os.environ.get(
    "UGII_BASE_DIR", CONFIG.get("nx_root") or ""
)


def _load_nxopenkit():
    nx_root = os.environ.get("UGII_BASE_DIR") or DEFAULT_NX_ROOT
    if not nx_root:
        raise RuntimeError(
            "NX root is not configured. Set nx_root with `nxopenkit-mcp configure --nx-root ...`."
        )
    os.environ["UGII_BASE_DIR"] = nx_root
    nx_python_path = os.path.join(nx_root, "NXBIN", "python")
    for path in (nx_python_path, os.path.join(nx_root, "NXBIN")):
        if path not in sys.path:
            sys.path.insert(0, path)

    dll_handles = getattr(builtins, STATE_NAME + "_dll_handles", [])
    if hasattr(os, "add_dll_directory") and not dll_handles:
        for path in (os.path.join(nx_root, "NXBIN"), nx_python_path):
            if os.path.isdir(path):
                dll_handles.append(os.add_dll_directory(path))
        setattr(builtins, STATE_NAME + "_dll_handles", dll_handles)

    site_packages = os.environ.get(
        "NXOPENKIT_SITE_PACKAGES", DEFAULT_SITE_PACKAGES
    )
    if site_packages:
        if site_packages in sys.path:
            sys.path.remove(site_packages)
        sys.path.insert(0, site_packages)
        expected = os.path.join(site_packages, "nxopenkit", "__init__.py")
        loaded = sys.modules.get("nxopenkit")
        if loaded is not None and os.path.isfile(expected):
            actual = getattr(loaded, "__file__", "")
            if actual and os.path.normcase(os.path.realpath(actual)) != os.path.normcase(os.path.realpath(expected)):
                raise ImportError("NX already loaded NXOpenKit from {}. Configured package is {}. "
                                  "Restart NX to switch packages.".format(actual, expected))

    # If an earlier attempt imported NXOpenKit before the NX paths were set,
    # its package initializer may have caught that failure and left no exports.
    package = sys.modules.get("nxopenkit")
    if package is not None and not hasattr(package, "BlockFeature"):
        for module_name in list(sys.modules):
            if module_name == "nxopenkit" or module_name.startswith("nxopenkit."):
                del sys.modules[module_name]

    try:
        import NXOpen  # noqa: F401
    except Exception as exc:
        raise ImportError(
            "NXOpen could not be imported from {}: {}".format(nx_python_path, exc)
        )

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        package = importlib.import_module("nxopenkit")

    required = ("BlockFeature", "Part", "Point", "PointFeature")
    missing = [name for name in required if not hasattr(package, name)]
    if missing:
        warning_text = "; ".join(str(item.message) for item in caught)
        raise ImportError(
            "NXOpenKit {} at {} did not export {}. UGII_BASE_DIR={}; "
            "NXOpen path={}; package path={}; import warning={}.".format(
                getattr(package, "__version__", "unknown"),
                getattr(package, "__file__", "unknown"),
                ", ".join(missing),
                nx_root,
                nx_python_path,
                site_packages,
                warning_text or "none",
            )
        )

    return package, tuple(getattr(package, name) for name in required)


def _resolve_argument(value, state):
    if isinstance(value, dict) and any(key in value for key in ("$kit_enum", "$type", "$value", "$map")):
        import nxopenkit
        return resolve_kit_token(nxopenkit, value, lambda item: _resolve_argument(item, state))
    if isinstance(value, dict) and set(value) == {"$ref"}:
        object_id = value["$ref"]
        try:
            return state["objects"][object_id]
        except KeyError:
            raise ValueError("Unknown or expired NXOpenKit object id: {}".format(object_id))
    if isinstance(value, list):
        return [_resolve_argument(item, state) for item in value]
    if isinstance(value, dict):
        if set(value) == {"$enum", "name"}:
            parts = value["$enum"].split(".")
            if not parts or parts[0] != "NXOpen" or any(part.startswith("_") for part in parts):
                raise ValueError("Enum references must use a public NXOpen path")
            enum_type = importlib.import_module("NXOpen")
            for part in parts[1:]:
                enum_type = getattr(enum_type, part)
            return getattr(enum_type, value["name"])
        return {key: _resolve_argument(item, state) for key, item in value.items()}
    return value


def _model_operation(package, parameters, state):
    operation = parameters.get("operation")
    args = parameters.get("arguments", {})
    if not isinstance(args, dict):
        raise ValueError("Model operation arguments must be an object.")
    model = package.ModelDefinition
    if operation == "validate":
        return model.validate(args["definition"])
    if operation == "create":
        return model.create(args["definition"], record=args.get("record", True))
    if operation == "commands":
        return model.create_commands(args["commands"], parameters=args.get("parameters"),
            units=args.get("units", "mm"), rollback_on_error=args.get("rollback_on_error", True),
            record=args.get("record", True))
    if operation == "export":
        return model.export()
    if operation == "history":
        return model.history()
    if operation == "update":
        return model.update_parameters(args["changes"])
    if operation == "prepare_update":
        definition = args.get("definition") or model.export()
        return {"applied": False, "definition": model.with_parameters(definition, args["changes"])}
    part = package.Part.work_part()
    if operation == "inventory":
        return part.entity_inventory()
    if operation == "validate_names":
        return part.validate_entity_names()
    if operation == "name_all":
        return part.name_all_entities(**args)
    if operation == "rename_bulk":
        return part.rename_entities_bulk(args["changes"])
    if operation == "resolve":
        return _marshal_result(part.find_entity(**args), state)
    if operation == "fit":
        part.fit_view()
        return {"fitted": True}
    if operation == "capture":
        return {"path": part.capture_image(**args)}
    if operation == "constrain":
        values = [_resolve_argument({"$ref": args[key]}, state)
                  for key in ("component", "other", "geometry", "other_geometry")]
        constraint = values[0].constrain_to(values[1], values[2], values[3],
            **{key: value for key, value in args.items()
               if key not in ("component", "other", "geometry", "other_geometry")})
        return _marshal_result(constraint, state)
    raise ValueError("Unknown model operation: " + str(operation))


def _dispatch(request, state):
    command = request.get("command")
    parameters = request.get("parameters", {})
    if command in ("highlight_entities", "highlight_top_face_edges", "inspect_top_face_edges"):
        highlighted = state.setdefault("highlighted", {})
        if command == "highlight_entities":
            return highlight_entities(state["objects"], parameters.get("object_ids", []),
                                      highlighted, parameters.get("clear", False))
        try:
            package = _load_nxopenkit()[0]
            faces, edges, height = top_face_edges(package, parameters["body_id"],
                                                 state["objects"], parameters.get("tolerance", 0.001),
                                                 parameters.get("direction"))
            ids = [_marshal_result(edge, state)["object_id"] for edge in edges]
        except Exception as exc:
            raise RuntimeError("Top-face inspection failed ({}): {}".format(type(exc).__name__, exc)) from exc
        result = {}
        if command == "highlight_top_face_edges":
            try:
                result = highlight_entities(state["objects"], ids, highlighted, parameters.get("clear", True))
            except Exception as exc:
                raise RuntimeError("Found {} faces and {} edges; NX highlighting failed ({}): {}".format(
                    len(faces), len(edges), type(exc).__name__, exc)) from exc
        result.update(face_count=len(faces), edge_count=len(edges), height=height, edge_ids=ids)
        return result
    package, (BlockFeature, Part, Point, PointFeature) = _load_nxopenkit()
    command = request.get("command")
    parameters = request.get("parameters", {})
    if command in ("create_point", "create_block", "create_extrude", "create_feature") and not hasattr(package, "ModelDefinition"):
        raise RuntimeError("Install the updated NXOpenKit package before creating features.")
    if command == "model_operation":
        return _model_operation(package, parameters, state)

    if command in ("feature_catalog", "create_feature", "inspect_feature", "update_feature",
                   "sketch_catalog", "sketch_operation"):
        service = FeatureService(
            package, lambda value: _resolve_argument(value, state),
            lambda value: _marshal_result(value, state),
        )
        if command == "feature_catalog":
            return service.catalog(**parameters)
        if command == "inspect_feature":
            return service.inspect_feature(**parameters)
        if command == "update_feature":
            return service.update_feature(**parameters)
        if command in ("sketch_catalog", "sketch_operation"):
            sketches = SketchService(package, lambda value: _resolve_argument(value, state),
                                     lambda value: _marshal_result(value, state))
            return sketches.catalog() if command == "sketch_catalog" else sketches.call(**parameters)
        result = service.create(**parameters)
        if isinstance(result, dict) and "object_id" in result:
            obj = state["objects"].get(result["object_id"])
            if isinstance(obj, package.Feature):
                details = describe_created_feature(package, obj, lambda item: _marshal_result(item, state))
                details["feature"]["object_id"] = result["object_id"]
                for body, wrapper in zip(details["bodies"], obj.get_bodies()):
                    body["object_id"] = _marshal_result(wrapper, state)["object_id"]
                return dict(result, **details)
        return result

    if command == "get_nx_selection":
        return _marshal_result(package.Selection.get_selected(), state)

    if command in ("find_entities", "rename_entity"):
        service = EntityService(package, state["objects"], lambda value: _marshal_result(value, state))
        if command == "find_entities":
            return service.find(**parameters)
        return service.rename(**parameters)

    if command == "nxopenkit_api":
        result = {}
        for symbol_name in public_symbols(package):
            if symbol_name.startswith("_"):
                continue
            symbol = getattr(package, symbol_name, None)
            if isinstance(symbol, type) and issubclass(symbol, Enum):
                result[symbol_name] = {"enum_members": {item.name: item.value for item in symbol}}
                continue
            public_methods = {}
            public_properties = []
            for method_name in dir(symbol):
                if method_name.startswith("_"):
                    continue
                try:
                    candidate = getattr(symbol, method_name)
                except Exception:
                    continue
                if callable(candidate):
                    try:
                        signature = str(inspect.signature(candidate))
                    except (TypeError, ValueError):
                        signature = None
                    doc = getattr(candidate, "__doc__", None)
                    public_methods[method_name] = {
                        "signature": signature,
                        "summary": doc.splitlines()[0] if doc else None,
                    }
                elif isinstance(candidate, property):
                    public_properties.append(method_name)
            if public_methods or public_properties:
                result[symbol_name] = {
                    "methods": public_methods,
                    "properties": sorted(set(public_properties)),
                }
        return result

    if command == "nxopenkit_version":
        return getattr(package, "__version__", "unknown")

    if command == "nxopenkit_invoke":
        class_name = parameters["class_name"]
        method_name = parameters["method_name"]
        object_id = parameters.get("object_id")
        if not object_id and class_name not in public_symbols(package):
            raise ValueError("Unknown public NXOpenKit symbol: {}".format(class_name))
        if not method_name or method_name.startswith("_"):
            raise ValueError("Only public NXOpenKit methods can be invoked")
        args = json.loads(parameters.get("arguments_json", "[]"))
        kwargs = json.loads(parameters.get("keyword_arguments_json", "{}"))
        if not isinstance(args, list) or not isinstance(kwargs, dict):
            raise ValueError("arguments_json must be a list and keyword_arguments_json an object")

        if object_id:
            try:
                target = state["objects"][object_id]
            except KeyError:
                raise ValueError("Unknown or expired NXOpenKit object id: {}".format(object_id))
        else:
            target = getattr(package, class_name)
        method = getattr(target, method_name, None)
        if method is None or not callable(method):
            raise ValueError("{} has no callable public method {}".format(class_name, method_name))
        result = method(*[_resolve_argument(value, state) for value in args],
                        **{key: _resolve_argument(value, state) for key, value in kwargs.items()})
        return _marshal_result(result, state)

    if command in ("nxopenkit_get_property", "nxopenkit_set_property"):
        class_name = parameters["class_name"]
        property_name = parameters["property_name"]
        object_id = parameters.get("object_id")
        if not object_id and class_name not in public_symbols(package):
            raise ValueError("Unknown public NXOpenKit symbol: {}".format(class_name))
        if not property_name or property_name.startswith("_"):
            raise ValueError("Only public NXOpenKit properties can be accessed")
        if object_id:
            try:
                target = state["objects"][object_id]
            except KeyError:
                raise ValueError("Unknown or expired NXOpenKit object id: {}".format(object_id))
        else:
            target = getattr(package, class_name)
        if command == "nxopenkit_get_property":
            return _marshal_result(getattr(target, property_name), state)
        value = _resolve_argument(
            json.loads(parameters.get("value_json", "null")), state
        )
        setattr(target, property_name, value)
        return "Set {}.{}".format(class_name, property_name)

    if command == "open_part":
        part = Part.open_part(parameters["file_path"])
        return "Successfully opened part: {}".format(part.name)

    if command == "create_point":
        if Part.work_part() is None:
            raise RuntimeError("No work part is open")
        x = float(parameters["x"])
        y = float(parameters["y"])
        z = float(parameters["z"])
        feature = PointFeature.create_from_coordinates(x, y, z).commit_feature()
        return describe_created_feature(package, feature, lambda obj: _marshal_result(obj, state))

    if command == "create_block":
        if Part.work_part() is None:
            raise RuntimeError("No work part is open")
        x = float(parameters["x"])
        y = float(parameters["y"])
        z = float(parameters["z"])
        xc_length = float(parameters["xc_length"])
        yc_length = float(parameters["yc_length"])
        zc_length = float(parameters["zc_length"])
        if min(xc_length, yc_length, zc_length) <= 0:
            raise ValueError("Block lengths must be positive")
        origin = Point.create_from_coordinates(x, y, z)
        feature = BlockFeature.create_by_origin_lengths(
            origin,
            xc_length=xc_length,
            yc_length=yc_length,
            zc_length=zc_length,
        ).commit_feature()
        return describe_created_feature(package, feature, lambda obj: _marshal_result(obj, state))

    if command == "create_extrude":
        feature = create_extrude(package, parameters, state["objects"], return_feature=True)
        return describe_created_feature(package, feature, lambda obj: _marshal_result(obj, state))

    if command in ("save_part", "save_and_close"):
        result = save_work_part(Part, parameters, CONFIG, close=command == "save_and_close")
        if command == "save_and_close":
            state["objects"].clear()
            state.get("highlighted", {}).clear()
        return result

    raise ValueError("Unknown NXOpenKit command: {}".format(command))


def _marshal_result(value, state):
    handled, result = marshal_kit_value(value, lambda item: _marshal_result(item, state))
    if handled:
        return result
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (list, tuple)):
        return [_marshal_result(item, state) for item in value]
    if isinstance(value, dict):
        return {str(key): _marshal_result(item, state) for key, item in value.items()}
    value_type = type(value)
    object_id = uuid.uuid4().hex
    if len(state["objects"]) >= MAX_OBJECT_HANDLES:
        state["objects"].pop(next(iter(state["objects"])))
    state["objects"][object_id] = value
    try:
        label = getattr(value, "name", None) or repr(value)
    except Exception:
        label = value_type.__name__
    return {
        "object_id": object_id,
        "type": "{}.{}".format(
            getattr(value_type, "__module__", ""), value_type.__name__
        ),
        "label": str(label)[:256],
    }


def _client_worker(client, state):
    handle_connection(client, state["registry"], state["token"],
                      state["work_queue"].put, state["timeout"])


def _listener_loop(listener, work_queue, stop_event, state):
    listener.settimeout(0.5)
    while not stop_event.is_set():
        try:
            client, _ = listener.accept()
        except socket.timeout:
            continue
        except OSError:
            break
        worker = threading.Thread(
            target=_client_worker,
            args=(client, state),
            name="NXOpenKit request",
        )
        worker.daemon = True
        worker.start()


def _install_timer(state):
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    timer_proc_type = ctypes.WINFUNCTYPE(
        None, wintypes.HWND, wintypes.UINT, ctypes.c_size_t, wintypes.DWORD
    )

    def on_timer(hwnd, message, timer_id, tick):
        try:
            item = state["work_queue"].get_nowait()
        except queue.Empty:
            return
        def execute(request):
            command = request.get("command")
            parameters = request.get("parameters", {})
            check_policy(command, parameters, CONFIG)
            if command == "bridge_info":
                return {"bridge_revision": "model-replay-1", "mode": "interactive_python",
                        "configured_package_directory": DEFAULT_SITE_PACKAGES,
                        "nxopenkit": package_info(_load_nxopenkit()[0]),
                        "file_roots": CONFIG.get("file_roots", []),
                        "read_only": CONFIG.get("read_only", False),
                        "journal_path": globals().get("__file__"), "protocol_version": PROTOCOL_VERSION}
            if command == "stop_bridge":
                highlight_entities(state["objects"], [], state.setdefault("highlighted", {}), True)
                state["stop_event"].set()
                state["listener"].close()
                state["user32"].KillTimer(None, state["timer_id"])
                if getattr(builtins, STATE_NAME, None) is state:
                    delattr(builtins, STATE_NAME)
                return "NXOpenKit interactive Python bridge stopped"
            if command == "execute_transaction":
                def dispatch_model(entry):
                    check_policy(entry["command"], entry.get("parameters", {}), CONFIG)
                    return _dispatch(entry, state)
                return run_transaction(parameters, dispatch_model)
            if command == "open_create_save":
                def dispatch_step(entry):
                    check_policy(entry["command"], entry.get("parameters", {}), CONFIG)
                    return _dispatch(entry, state)
                return run_open_create_save(parameters, dispatch_step)
            return _dispatch(request, state)
        state["registry"].execute(item, execute)

    callback = timer_proc_type(on_timer)
    set_timer = user32.SetTimer
    set_timer.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, timer_proc_type]
    set_timer.restype = ctypes.c_size_t
    timer_id = set_timer(None, 0, TIMER_INTERVAL_MS, callback)
    if not timer_id:
        raise ctypes.WinError(ctypes.get_last_error())

    state["user32"] = user32
    state["timer_callback"] = callback
    state["timer_id"] = timer_id


def start_bridge():
    if getattr(builtins, STATE_NAME, None) is not None:
        print("NXOpenKit interactive bridge is already running. Stop it before replaying the journal on {}:{}".format(
            HOST, PORT
        ))
        return

    work_queue = queue.Queue()
    stop_event = threading.Event()
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind((HOST, PORT))
    listener.listen(8)

    state = {
        "listener": listener,
        "work_queue": work_queue,
        "stop_event": stop_event,
        "objects": {},
        "registry": OperationRegistry(),
        "token": bridge_token(),
        "timeout": float(os.environ.get("NXOPENKIT_TIMEOUT", CONFIG.get("timeout", 120))),
    }
    setattr(builtins, STATE_NAME, state)

    try:
        _install_timer(state)
    except Exception:
        delattr(builtins, STATE_NAME)
        listener.close()
        raise

    listener_thread = threading.Thread(
        target=_listener_loop,
        args=(listener, work_queue, stop_event, state),
        name="NXOpenKit socket listener",
    )
    listener_thread.daemon = True
    listener_thread.start()
    state["listener_thread"] = listener_thread
    print("NXOpenKit interactive Python bridge listening on {}:{}".format(
        HOST, PORT
    ))


try:
    start_bridge()
except Exception as error:
    print("Could not start NXOpenKit interactive bridge: {}".format(error))
    raise
