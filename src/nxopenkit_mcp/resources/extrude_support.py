"""Extrude configuration shared by the NX bridge entry points."""

import importlib
import math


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
