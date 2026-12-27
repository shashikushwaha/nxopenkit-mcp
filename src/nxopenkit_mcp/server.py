"""MCP tools backed by a resident NXOpenKit bridge."""

import json
from typing import Any

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from .client import BridgeClient
from .resources.feature_service import ADDITIONAL_FEATURES


class MCPBridgeClient(BridgeClient):
    def send(self, command: str, rpc_id=None, **parameters: Any) -> str:
        try:
            return super().send(command, rpc_id=rpc_id, **parameters)
        except RuntimeError as exc:
            # The SDK exposes ToolError messages and redacts unexpected exceptions.
            raise ToolError(str(exc)) from exc


mcp = MCPServer("NXOpenKit")
bridge = MCPBridgeClient()


def _text_result(value: Any) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, indent=2, default=str)


@mcp.tool()
def nxopenkit_api() -> str:
    """List public NXOpenKit symbols and callable methods available in the NX session."""
    return _text_result(bridge.send("nxopenkit_api"))


@mcp.tool()
def nxopenkit_invoke(
    class_name: str,
    method_name: str,
    arguments_json: str = "[]",
    keyword_arguments_json: str = "{}",
    object_id: str = "",
) -> str:
    """Invoke one public NXOpenKit method. Use object IDs returned by earlier calls as {"$ref":"id"} values in the JSON arguments."""
    return _text_result(
        bridge.send(
            "nxopenkit_invoke",
            class_name=class_name,
            method_name=method_name,
            arguments_json=arguments_json,
            keyword_arguments_json=keyword_arguments_json,
            object_id=object_id,
        )
    )


@mcp.tool()
def nxopenkit_get_property(
    class_name: str,
    property_name: str,
    object_id: str = "",
) -> str:
    """Read a public NXOpenKit property from an exported class or returned object ID."""
    return _text_result(
        bridge.send(
            "nxopenkit_get_property",
            class_name=class_name,
            property_name=property_name,
            object_id=object_id,
        )
    )


@mcp.tool()
def nxopenkit_set_property(
    class_name: str,
    property_name: str,
    value_json: str,
    object_id: str = "",
) -> str:
    """Set a public NXOpenKit property using a JSON value or an object reference."""
    return _text_result(
        bridge.send(
            "nxopenkit_set_property",
            class_name=class_name,
            property_name=property_name,
            value_json=value_json,
            object_id=object_id,
        )
    )


@mcp.tool()
def feature_catalog(feature_type: str = "", summary: bool = False) -> str:
    """List feature availability, factories, signatures, enums and options. Use summary=true for a compact overview."""
    return _text_result(bridge.send("feature_catalog", feature_type=feature_type, summary=summary))


def _create_feature(feature_type: str, method_name: str, arguments_json: str,
                    keyword_arguments_json: str, options_json: str) -> str:
    return _text_result(bridge.send(
        "create_feature", feature_type=feature_type, method_name=method_name,
        arguments_json=arguments_json, keyword_arguments_json=keyword_arguments_json,
        options_json=options_json,
    ))


def _register_feature_tool(feature_type, spec):
    """Bind one feature to the shared dispatcher without loading NX in the MCP process."""
    default_method = spec.factories[0] if len(spec.factories) == 1 else ""

    def create(arguments_json: str = "[]", keyword_arguments_json: str = "{}",
               options_json: str = "[]", method_name: str = default_method) -> str:
        if not method_name:
            raise ValueError("Choose method_name from " + ", ".join(spec.factories))
        return _create_feature(feature_type, method_name, arguments_json,
                               keyword_arguments_json, options_json)

    description = "Run NXOpenKit {}. Factories: {}. Use feature_catalog('{}') for signatures and availability.".format(
        spec.class_name, ", ".join(spec.factories), feature_type)
    if spec.operations:
        description += " Builder options: " + ", ".join(spec.operations) + "."
    mcp.add_tool(create, name="create_" + feature_type, description=description)


for _feature_type, _spec in ADDITIONAL_FEATURES.items():
    if _feature_type not in ("assemble", "wave_link"):
        _register_feature_tool(_feature_type, _spec)


@mcp.tool()
def create_assemble(arguments_json: str = "[]", keyword_arguments_json: str = "{}",
                    options_json: str = "[]", method_name: str = "create_by_part",
                    part_path: str | None = None, name: str = "",
                    origin: list[float] | None = None, orientation_id: str | None = None,
                    reference_set: str = "Entire Part", layer: int = 0) -> str:
    """Insert an approved part into the work assembly. Supply part_path, name and XYZ origin in part units, or use the factory JSON arguments. Returns a component ID."""
    if part_path is not None:
        if any(json.loads(value) for value in (arguments_json, keyword_arguments_json, options_json)):
            raise ToolError("Choose typed assembly inputs or JSON arguments")
        arguments_json = json.dumps([part_path, {"$value": "Point3d", "args": origin or [0, 0, 0]}, name])
        if orientation_id:
            keyword_arguments_json = json.dumps({"orientation": {"$ref": orientation_id}})
        options_json = json.dumps([{"method": "settings", "kwargs": {
            "reference_set": reference_set, "layer": layer}}])
    return _create_feature("assemble", method_name, arguments_json, keyword_arguments_json, options_json)


@mcp.tool()
def create_wave_link(arguments_json: str = "[]", keyword_arguments_json: str = "{}",
                     options_json: str = "[]", method_name: str = "",
                     geometry_ids: list[str] | None = None, source_component_id: str | None = None,
                     associative: bool = True, position_independent: bool = False) -> str:
    """Create a WAVE link with create_by_bodies, create_by_faces, create_by_curves, create_by_points or create_by_datums. Use occurrence IDs from find_entities with the same source_component_id, or use factory JSON arguments."""
    if method_name not in ADDITIONAL_FEATURES["wave_link"].factories:
        raise ToolError("Choose a WAVE factory from " + ", ".join(ADDITIONAL_FEATURES["wave_link"].factories))
    if geometry_ids is not None:
        if not geometry_ids or any(json.loads(value) for value in (arguments_json, keyword_arguments_json, options_json)):
            raise ToolError("Supply nonempty geometry_ids or use JSON arguments separately")
        arguments_json = json.dumps([[{"$ref": oid} for oid in geometry_ids]])
        if source_component_id:
            keyword_arguments_json = json.dumps({"source": {"$ref": source_component_id}})
        options_json = json.dumps([{"method": "settings", "kwargs": {
            "associative": associative, "position_independent": position_independent}}])
    return _create_feature("wave_link", method_name, arguments_json, keyword_arguments_json, options_json)


@mcp.tool()
def inspect_feature(feature_type: str, object_id: str) -> str:
    """Read the NXOpenKit feature snapshot and editable schema for a feature handle."""
    return bridge.send("inspect_feature", feature_type=feature_type, object_id=object_id)


@mcp.tool()
def update_feature(feature_type: str, object_id: str, changes_json: str,
                   preview: bool = True, replace_formulas: bool = False) -> str:
    """Preview a validated feature patch. Set preview=false to commit. Use inspect_feature for the schema."""
    return bridge.send("update_feature", feature_type=feature_type, object_id=object_id,
                       changes_json=changes_json, preview=preview, replace_formulas=replace_formulas)


@mcp.tool()
def create_feature(
    feature_type: str,
    method_name: str,
    arguments_json: str = "[]",
    keyword_arguments_json: str = "{}",
    options_json: str = "[]",
) -> str:
    """Create and commit a registered NXOpenKit feature. Consult feature_catalog for factories and operations. Use JSON $ref, $enum, and $value arguments."""
    return _create_feature(feature_type, method_name, arguments_json, keyword_arguments_json, options_json)


@mcp.tool()
def create_boolean(
    arguments_json: str = "[]",
    keyword_arguments_json: str = "{}",
    options_json: str = "[]",
    method_name: str = "create_unit",
) -> str:
    """Create and commit a boolean feature. Use feature_catalog for available factories and options."""
    return _create_feature("boolean", method_name, arguments_json, keyword_arguments_json, options_json)


@mcp.tool()
def create_composite_curve(
    arguments_json: str = "[]",
    keyword_arguments_json: str = "{}",
    options_json: str = "[]",
    method_name: str = "create_by_curves",
) -> str:
    """Create and commit a composite curve feature. Use feature_catalog for available factories and options."""
    return _create_feature("composite_curve", method_name, arguments_json, keyword_arguments_json, options_json)


@mcp.tool()
def create_cylinder(
    arguments_json: str = "[]",
    keyword_arguments_json: str = "{}",
    options_json: str = "[]",
    method_name: str = "create_by_axis_diameter_height",
) -> str:
    """Create and commit a cylinder feature. Use feature_catalog for available factories and options."""
    return _create_feature("cylinder", method_name, arguments_json, keyword_arguments_json, options_json)


@mcp.tool()
def create_datum_axis(
    arguments_json: str = "[]",
    keyword_arguments_json: str = "{}",
    options_json: str = "[]",
    method_name: str = "create_along_z_direction",
) -> str:
    """Create and commit a datum axis feature. Use feature_catalog for available factories and options."""
    return _create_feature("datum_axis", method_name, arguments_json, keyword_arguments_json, options_json)


@mcp.tool()
def create_datum_csys(
    arguments_json: str = "[]",
    keyword_arguments_json: str = "{}",
    options_json: str = "[]",
    method_name: str = "create_by_xy_vector",
) -> str:
    """Create and commit a datum csys feature. Use feature_catalog for available factories and options."""
    return _create_feature("datum_csys", method_name, arguments_json, keyword_arguments_json, options_json)


@mcp.tool()
def create_datum_plane(
    arguments_json: str = "[]",
    keyword_arguments_json: str = "{}",
    options_json: str = "[]",
    method_name: str = "create_along_xy_plane",
) -> str:
    """Create and commit a datum plane feature. Use feature_catalog for available factories and options."""
    return _create_feature("datum_plane", method_name, arguments_json, keyword_arguments_json, options_json)


@mcp.tool()
def create_point_feature(
    arguments_json: str = "[]",
    keyword_arguments_json: str = "{}",
    options_json: str = "[]",
    method_name: str = "create_from_coordinates",
) -> str:
    """Create and commit a point feature. Use feature_catalog for available factories and options."""
    return _create_feature("point", method_name, arguments_json, keyword_arguments_json, options_json)


@mcp.tool()
def create_revolve(
    arguments_json: str = "[]",
    keyword_arguments_json: str = "{}",
    options_json: str = "[]",
    method_name: str = "create_revolve",
) -> str:
    """Create and commit a revolve feature. Use feature_catalog for available factories and options."""
    return _create_feature("revolve", method_name, arguments_json, keyword_arguments_json, options_json)


@mcp.tool()
def create_sphere(
    arguments_json: str = "[]",
    keyword_arguments_json: str = "{}",
    options_json: str = "[]",
    method_name: str = "create_by_center_point_diameter",
) -> str:
    """Create and commit a sphere feature. Use feature_catalog for available factories and options."""
    return _create_feature("sphere", method_name, arguments_json, keyword_arguments_json, options_json)


@mcp.tool()
def create_hole(
    arguments_json: str = "[]",
    keyword_arguments_json: str = "{}",
    options_json: str = "[]",
    method_name: str = "create_simple",
) -> str:
    """Configure and run the hole builder. Use feature_catalog for signatures and options."""
    return _create_feature("hole", method_name, arguments_json, keyword_arguments_json, options_json)


@mcp.tool()
def create_trim_body(
    arguments_json: str = "[]",
    keyword_arguments_json: str = "{}",
    options_json: str = "[]",
    method_name: str = "create_by_face",
) -> str:
    """Configure and run the trim body builder. Use feature_catalog for signatures and options."""
    return _create_feature("trim_body", method_name, arguments_json, keyword_arguments_json, options_json)


@mcp.tool()
def create_edge_blend(
    arguments_json: str = "[]",
    keyword_arguments_json: str = "{}",
    options_json: str = "[]",
    method_name: str = "create_by_edges",
) -> str:
    """Configure and run the edge blend builder. Use feature_catalog for signatures and options."""
    return _create_feature("edge_blend", method_name, arguments_json, keyword_arguments_json, options_json)


@mcp.tool()
def create_face_blend(
    arguments_json: str = "[]",
    keyword_arguments_json: str = "{}",
    options_json: str = "[]",
    method_name: str = "create_by_faces",
) -> str:
    """Configure and run the face blend builder. Use feature_catalog for signatures and options."""
    return _create_feature("face_blend", method_name, arguments_json, keyword_arguments_json, options_json)


@mcp.tool()
def create_chamfer(
    arguments_json: str = "[]",
    keyword_arguments_json: str = "{}",
    options_json: str = "[]",
    method_name: str = "create_by_edges",
) -> str:
    """Configure and run the chamfer builder. Use feature_catalog for signatures and options."""
    return _create_feature("chamfer", method_name, arguments_json, keyword_arguments_json, options_json)


@mcp.tool()
def create_pattern(
    arguments_json: str = "[]",
    keyword_arguments_json: str = "{}",
    options_json: str = "[]",
    method_name: str = "create_by_linear",
) -> str:
    """Configure and run the pattern builder. Use feature_catalog for signatures and options."""
    return _create_feature("pattern", method_name, arguments_json, keyword_arguments_json, options_json)


@mcp.tool()
def create_sketch(
    arguments_json: str = "[]",
    keyword_arguments_json: str = "{}",
    options_json: str = "[]",
    method_name: str = "create_by_plane",
) -> str:
    """Configure and run the sketch builder. Use feature_catalog for signatures and options."""
    return _create_feature("sketch", method_name, arguments_json, keyword_arguments_json, options_json)


@mcp.tool()
def export_step(
    arguments_json: str = "[]",
    keyword_arguments_json: str = "{}",
    options_json: str = "[]",
    method_name: str = "export",
) -> str:
    """Configure and run the step export builder. Use feature_catalog for signatures and options."""
    return _create_feature("step_export", method_name, arguments_json, keyword_arguments_json, options_json)


@mcp.tool()
def sketch_catalog() -> str:
    """List available NXOpenKit sketch editing, constraint and profile methods."""
    return _text_result(bridge.send("sketch_catalog"))


@mcp.tool()
def sketch_operation(
    object_id: str,
    method_name: str,
    arguments_json: str = "[]",
    keyword_arguments_json: str = "{}",
) -> str:
    """Edit or inspect a sketch returned by create_sketch or find_entities. Point3d coordinates are absolute model coordinates."""
    return _text_result(bridge.send(
        "sketch_operation", object_id=object_id, method_name=method_name,
        arguments_json=arguments_json, keyword_arguments_json=keyword_arguments_json,
    ))


@mcp.tool()
def get_nx_selection() -> str:
    """Return handles for objects currently selected in the NX window."""
    return _text_result(bridge.send("get_nx_selection"))


@mcp.tool()
def highlight_entities(object_ids: list[str], clear: bool = False) -> str:
    """Highlight entity handles in interactive NX. Set clear with an empty list to remove highlights."""
    return bridge.send("highlight_entities", object_ids=object_ids, clear=clear)


@mcp.tool()
def highlight_top_face_edges(body_id: str, tolerance: float = 0.001, clear: bool = True,
                             direction: list[float] | None = None) -> str:
    """Highlight edges of the highest planar faces facing direction (default global +Z)."""
    return _diagnostic_call("highlight_top_face_edges", body_id=body_id, tolerance=tolerance,
                            clear=clear, direction=direction)


@mcp.tool()
def inspect_top_face_edges(body_id: str, tolerance: float = 0.001,
                           direction: list[float] | None = None) -> str:
    """Inspect top faces and return edge IDs and counts without changing NX highlighting."""
    return _diagnostic_call("inspect_top_face_edges", body_id=body_id, tolerance=tolerance, direction=direction)


def _diagnostic_call(command: str, **parameters) -> str:
    try:
        return bridge.send(command, **parameters)
    except Exception as exc:
        try:
            return json.dumps(json.loads(str(exc)), indent=2)
        except (ValueError, TypeError):
            return json.dumps({"success": False, "operation": command,
                               "error": {"code": type(exc).__name__, "message": str(exc)}}, indent=2)


@mcp.tool()
def nx_bridge_diagnostics() -> str:
    """Report the loaded NXOpenKit path, version, build fingerprint, bridge revision and allowed file roots."""
    return json.dumps({"server_module": __file__, "mode": bridge.config["mode"],
                       "host": bridge.config["host"], "port": bridge.config["port"],
                       "bridge": json.loads(_diagnostic_call("bridge_info"))}, indent=2)


@mcp.tool()
def measure_distance(source_json: str, destination_json: str) -> str:
    """Measure minimum distance between entity references or Point3d values."""
    return _text_result(bridge.send(
        "nxopenkit_invoke", class_name="Measurement", method_name="get_minimum_dist",
        arguments_json=json.dumps([json.loads(source_json), json.loads(destination_json)]),
        keyword_arguments_json="{}", object_id="",
    ))


@mcp.tool()
def find_entities(
    entity_type: str,
    name: str | None = None,
    wildcard: bool = False,
    nx_tag: int | None = None,
    offset: int = 0,
    limit: int = 100,
    component_id: str | None = None,
) -> str:
    """Find work-part entities or assembly components. Supply component_id to find occurrence bodies, faces, edges, curves, points or datums for WAVE links."""
    return _text_result(bridge.send(
        "find_entities", entity_type=entity_type, name=name, wildcard=wildcard,
        nx_tag=nx_tag, offset=offset, limit=limit, component_id=component_id,
    ))


@mcp.tool()
def rename_entity(object_id: str, new_name: str) -> str:
    """Assign an NX name to an entity returned by find_entities or another NXOpenKit call."""
    return _text_result(bridge.send("rename_entity", object_id=object_id, new_name=new_name))


@mcp.tool()
def open_part(file_path: str) -> str:
    """Open a Siemens NX part in the connected NX session."""
    return bridge.send("open_part", file_path=file_path)


@mcp.tool()
def create_point(x: float, y: float, z: float) -> str:
    """Create a point feature in the active work part."""
    return bridge.send("create_point", x=x, y=y, z=z)


@mcp.tool()
def create_block(
    x: float,
    y: float,
    z: float,
    xc_length: float,
    yc_length: float,
    zc_length: float,
) -> str:
    """Create a block at the origin using lengths in the active part's units."""
    return bridge.send(
        "create_block",
        x=x,
        y=y,
        z=z,
        xc_length=xc_length,
        yc_length=yc_length,
        zc_length=zc_length,
    )


@mcp.tool()
def create_extrude(
    start_distance: str | float,
    end_distance: str | float | None = None,
    profile_name: str = "",
    profile_ids: list[str] | None = None,
    direction: list[float] | None = None,
    start_limit_type: str = "",
    end_limit_type: str = "",
    start_limit_target_id: str = "",
    end_limit_target_id: str = "",
    body_style: str = "",
    tolerance: float | None = None,
    offset_type: str = "",
    end_offset: str | float = 0,
    start_offset: str | float | None = None,
    boolean_type: str = "",
    target_name: str = "",
    target_ids: list[str] | None = None,
    draft_type: str = "",
    draft_angle: str | float = 0,
    draft_option: str = "",
) -> str:
    """Extrude named profile curves or curve object IDs. Optional NX enum member names configure body style, offsets, booleans and draft. Distances use part units or NX expressions."""
    return bridge.send(
        "create_extrude",
        start_distance=start_distance, end_distance=end_distance,
        profile_name=profile_name, profile_ids=profile_ids,
        direction=direction, body_style=body_style, tolerance=tolerance,
        start_limit_type=start_limit_type, end_limit_type=end_limit_type,
        start_limit_target_id=start_limit_target_id, end_limit_target_id=end_limit_target_id,
        offset_type=offset_type, end_offset=end_offset, start_offset=start_offset,
        boolean_type=boolean_type, target_name=target_name, target_ids=target_ids,
        draft_type=draft_type, draft_angle=draft_angle, draft_option=draft_option,
    )


@mcp.tool()
def save_part(file_path: str | None = None, overwrite: bool = False) -> str:
    """Save the active part and components in place with overwrite=true, or save as a new file with file_path."""
    return bridge.send("save_part", file_path=file_path, overwrite=overwrite)


@mcp.tool()
def save_and_close(overwrite: bool = False) -> str:
    """Save the active part and its components to their current paths and close the work part. Requires overwrite=true."""
    return bridge.send("save_and_close", overwrite=overwrite)


@mcp.tool()
def save_as(file_path: str, overwrite: bool = False) -> str:
    """Save the active part under a new path. Existing destinations require overwrite=true."""
    return bridge.send("save_part", file_path=file_path, overwrite=overwrite)


@mcp.tool()
def get_operation_status(request_id: str) -> str:
    """Check a timed-out operation before retrying. IDs are valid for the bridge lifetime."""
    return bridge.send("get_operation_status", request_id=request_id)


@mcp.tool()
def execute_transaction(commands_json: str, checks_json: str = "[]") -> str:
    """Run model creation commands under an NX undo mark, with optional result equality checks."""
    return bridge.send("execute_transaction", commands=json.loads(commands_json),
                       checks=json.loads(checks_json))


@mcp.tool()
def open_create_save(
    source_file: str,
    x: float,
    y: float,
    z: float,
    destination_file: str,
    overwrite: bool = False,
) -> str:
    """Open a part, create a point feature, and save the result to another path."""
    return bridge.send(
        "open_create_save",
        source_file=source_file,
        x=x,
        y=y,
        z=z,
        destination_file=destination_file,
        overwrite=overwrite,
    )


@mcp.tool()
def nxopenkit_version() -> str:
    """Get the NXOpenKit version from the active NX Python session."""
    return bridge.send("nxopenkit_version")


@mcp.tool()
def stop_nxopenkit_bridge() -> str:
    """Stop the interactive Python bridge so the NX journal can be reloaded."""
    return bridge.send("stop_bridge")


def main() -> None:
    import logging
    logging.getLogger(__name__).info("Starting NXOpenKit MCP server")
    mcp.run()


def _model_call(operation: str, arguments: dict) -> str:
    return _text_result(bridge.send("model_operation", operation=operation, arguments=arguments))


@mcp.tool()
def validate_model_json(definition_json: str) -> str:
    """Validate a model definition without changing NX."""
    return _model_call("validate", {"definition": json.loads(definition_json)})


@mcp.tool()
def create_model_from_json(definition_json: str, record: bool = True) -> str:
    """Create an ordered model in the active part with rollback on failure."""
    return _model_call("create", {"definition": json.loads(definition_json), "record": record})


@mcp.tool()
def execute_model_commands(commands_json: str, parameters_json: str = "{}",
                           units: str = "mm", record: bool = True) -> str:
    """Execute ordered sketch, geometry and feature commands atomically."""
    return _model_call("commands", {"commands": json.loads(commands_json),
        "parameters": json.loads(parameters_json), "units": units, "record": record})


@mcp.tool()
def export_model_to_json() -> str:
    """Export the last recorded replayable model definition."""
    return _model_call("export", {})


@mcp.tool()
def export_model_history() -> str:
    """Inspect native feature history, expressions and body identities."""
    return _model_call("history", {})


@mcp.tool()
def prepare_model_update(changes_json: str, definition_json: str = "") -> str:
    """Prepare a validated parameter update for replay; does not edit NX."""
    args = {"changes": json.loads(changes_json)}
    if definition_json:
        args["definition"] = json.loads(definition_json)
    return _model_call("prepare_update", args)


@mcp.tool()
def export_entity_inventory() -> str:
    """List work-part entities and persistent IDs."""
    return _model_call("inventory", {})


@mcp.tool()
def name_all_entities(prefix: str, preserve_existing: bool = True, ensure_unique: bool = True) -> str:
    """Name and identify all work-part entities."""
    return _model_call("name_all", {"prefix": prefix, "preserve_existing": preserve_existing,
                                    "ensure_unique": ensure_unique})


@mcp.tool()
def rename_entities_bulk(changes_json: str) -> str:
    """Rename entities by persistent ID with collision checks."""
    return _model_call("rename_bulk", {"changes": json.loads(changes_json)})


@mcp.tool()
def validate_entity_names() -> str:
    """Check for missing or duplicate names and persistent IDs."""
    return _model_call("validate_names", {})


@mcp.tool()
def resolve_persistent_entity(persistent_id: str) -> str:
    """Resolve a persistent NXOpenKit ID in the active part."""
    return _model_call("resolve", {"persistent_id": persistent_id})


@mcp.tool()
def fit_model_view() -> str:
    """Fit the displayed NX view to the model."""
    return _model_call("fit", {})


@mcp.tool()
def capture_model_image(file: str, fit: bool = True) -> str:
    """Capture a new PNG under an approved file root."""
    return _model_call("capture", {"file": file, "fit": fit})


@mcp.tool()
def constrain_components(component: str, other: str, geometry: str, other_geometry: str,
                         kind: str = "touch", alignment: str = "infer",
                         use_axes: bool = False, distance: float = None) -> str:
    """Constrain component occurrences using previously returned object IDs."""
    args = {"component": component, "other": other, "geometry": geometry,
            "other_geometry": other_geometry, "kind": kind, "alignment": alignment,
            "use_axes": use_axes}
    if distance is not None:
        args["distance"] = distance
    return _model_call("constrain", args)


@mcp.tool()
def update_model_from_json(changes_json: str) -> str:
    """Update recorded model parameters in the active NX part."""
    return _model_call("update", {"changes": json.loads(changes_json)})


@mcp.tool()
def restart_nxopenkit_bridge() -> str:
    """Stop the bridge and restart batch mode, or give NX journal reload instructions."""
    import time
    bridge.send("stop_bridge")
    deadline = time.monotonic() + 10
    while bridge._is_ready() and time.monotonic() < deadline:
        time.sleep(0.1)
    if bridge._is_ready():
        raise RuntimeError("Bridge is still listening. Check its status before retrying.")
    if bridge.config["mode"] == "batch":
        if bridge._process is not None:
            try:
                bridge._process.wait(timeout=10)
            except Exception as error:
                raise RuntimeError("Batch bridge has not exited; check its status before restarting.") from error
        error = bridge.ensure_running()
        if error:
            raise RuntimeError(error)
        return nx_bridge_diagnostics()
    return json.dumps({"stopped": True, "mode": bridge.config["mode"],
        "next_step": "Play the updated interactive NX journal in NX, then check diagnostics.",
        "journal": str(bridge._journal_path())}, indent=2)
