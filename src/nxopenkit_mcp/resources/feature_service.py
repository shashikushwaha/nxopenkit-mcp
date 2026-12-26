"""Registry and command dispatcher for NXOpenKit feature builders."""

import inspect
import json
from dataclasses import fields, is_dataclass
from enum import Enum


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
