# NXOpenKit MCP Tool Reference

The MCP server includes direct tools for `open_part`, `create_point`, `create_block`, `create_extrude`, `save_part`, and `open_create_save`. It also includes a generic NXOpenKit interface:

- `nxopenkit_api` lists exported NXOpenKit symbols and public callable methods.
- `nxopenkit_invoke` calls a public method on an exported class or on a previously returned NXOpenKit object.
- `nxopenkit_get_property` and `nxopenkit_set_property` access public properties.
- `nxopenkit_version` reports the version loaded inside NX.

The generic tools do not execute arbitrary Python. They invoke a named public symbol exported by NXOpenKit. Arguments are JSON values. When a call returns an NXOpenKit or NXOpen object, the bridge stores it in a bounded session registry and returns an `object_id`. Pass that ID in a later call as `{"$ref":"object-id"}`. For NXOpen enum values accepted by NXOpenKit methods, use `{"$enum":"NXOpen.Features.Feature.BooleanType","name":"Create"}` with the enum path and member from your installed NX API.

Example sequence:

1. Call `nxopenkit_invoke` with `class_name="Point"`, `method_name="create_from_coordinates"`, and `arguments_json="[0, 0, 0]"`. The result includes a point `object_id`.
2. Call `nxopenkit_invoke` with `class_name="BlockFeature"`, `method_name="create_by_origin_lengths"`, `arguments_json="[{\"$ref\":\"POINT_ID\"}]"`, and `keyword_arguments_json="{\"xc_length\":100,\"yc_length\":60,\"zc_length\":40}"`.
3. Call `nxopenkit_invoke` with `class_name="BlockFeature"`, `method_name="commit_feature"`, and the returned builder `object_id`.

Use the actual IDs returned by the first two calls. Lengths use the active NX part's units.

## Feature builders

The server exposes `create_boolean`, `create_composite_curve`,
`create_cylinder`, `create_datum_axis`, `create_datum_csys`,
`create_datum_plane`, `create_point_feature`, `create_revolve` and
`create_sphere`. The generic `create_feature` also supports block and extrude
factories. Each tool commits the configured NXOpenKit builder.

The registry covers 103 feature families from the expanded NXOpenKit source.
The new tools include `create_assemble`, `create_assembly_cut`, `create_wave_link`
and `create_spline`. Use `find_entities` with `entity_type="component"` to find
component occurrences recursively. Assembly insertion accepts an approved
absolute part path or a part reference and returns a component handle.

To insert a component and link its body, call the following tools in order.
Use the returned IDs in the next call. The component prototype must be loaded.

```text
create_assemble(part_path="C:\CAD\plate.prt", name="PLATE", origin=[0, 0, 0])
find_entities(entity_type="body", component_id="COMPONENT_ID")
create_wave_link(method_name="create_by_bodies", geometry_ids=["BODY_ID"],
                 source_component_id="COMPONENT_ID", associative=true)
```

For other links, use `create_by_faces`, `create_by_curves`, `create_by_points`
or `create_by_datums`. Omit the source component for work-part geometry.
The original JSON arguments remain available for advanced builder options.

For splines, choose `create_by_poles` or `create_through_points` and supply
a list of typed Point3d values as the first argument.
Run `feature_catalog` with `summary=true` to see which factories the running
NX session supports. Use `feature_type="shell"` for signatures, options and
nested enum names. An older NXOpenKit build may report `available=false`
even when the MCP tool is listed. Check the installed build in the
NX environment and reload the journal after upgrading it.

The additional tools include `create_shell`, `create_cone`, `create_thread`,
`create_swept`, `create_bridge_curve`, `create_through_curve_mesh`,
`create_mirror_body` and `create_split_body`. A tool with one factory
selects it automatically. For multiple factories, supply `method_name`.
The constructor-based mirror, mirror body and split body tools use
`method_name="create"`.

For a shell, find the body and the face to remove with `find_entities`.
Call `create_shell` with these JSON strings, substituting the returned IDs.
Thickness uses the active part's length units.

```text
arguments_json = [{"$ref":"BODY_ID"}, 2]
keyword_arguments_json = {"removed_faces":[{"$ref":"FACE_ID"}]}
```

For an existing feature, use `inspect_feature` with the feature type and
object ID to read its snapshot and edit schema. Pass a patch matching that
schema to `update_feature` as `changes_json`. The default previews changes.
Set `preview=false` to commit. Formula replacement requires
`replace_formulas=true`. These tools require a build with feature editing.

The feature tools accept JSON strings for positional arguments, keyword
arguments and an ordered list of builder operations.

For example, `create_point_feature` can use
`arguments_json="[10, 20, 30]"`. To create a sphere, first find a point with
`find_entities`, then call `create_sphere` with
`arguments_json="[{\"$ref\":\"POINT_ID\"}, 25]"`.

For a subtract, call `create_boolean` with `method_name="create_subtract"`
and `arguments_json="[{\"$ref\":\"TARGET_ID\"}, [{\"$ref\":\"TOOL_ID\"}]]"`.
Use the actual IDs returned by `find_entities`.

Other argument forms include
`{"$value":"Vector3d","args":[0,0,1]}`,
`{"$value":"Point3d","args":[0,0,0]}` and NX enum values such as
`{"$enum":"NXOpen.GeometricUtilities.BooleanOperation.BooleanType","name":"Unite"}`.
For builder settings, pass `options_json` such as
`[{"method":"settings","kwargs":{"keep_tool":true}}]`. Check the catalog
for the operations supported by each feature.

The feature registry and dispatcher live in
`src/nxopenkit_mcp/resources/feature_service.py`. New public
`FeatureBuilder` subclasses with `create_*` class methods can be discovered
by `feature_catalog` and used through `create_feature`. Add a specification
to `ADDITIONAL_FEATURES` for a dedicated MCP tool or a custom lifecycle.
Run `python scripts/sync_feature_service.py` to update the self-contained
NX journal. The batch bridge imports the same dispatcher directly.

## NXOpenKit 1.2 capabilities

The feature registry exposes holes, trim body, edge and face blends, chamfer,
patterns, sketches and STEP export alongside the existing features. Call
`feature_catalog` to inspect available factories and options on the running NX
installation. The corresponding tools include `create_hole`, `create_trim_body`,
`create_edge_blend`, `create_face_blend`, `create_chamfer`, `create_pattern`,
`create_sketch` and `export_step`.

Use `nxopenkit_api` and `nxopenkit_invoke` for other public NXOpenKit methods,
including body and face inspection. `get_nx_selection` reads the interactive
selection and `measure_distance` measures between references or points.
Arguments support `{"$ref":"OBJECT_ID"}`, `{"$value":"Point3d","args":[0,0,0]}`,
`{"$value":"Vector3d","args":[0,0,1]}`, `{"$type":"Point"}` and enum values
such as `{"$kit_enum":"FaceBlendFeature.Section","name":"CIRCULAR"}`.
Use `{"$map":[[KEY,VALUE]]}` for mappings with non-string keys. Check the
installed NXOpenKit enum names before using them.

## Sketch example

Call `create_sketch` with `method_name="create_by_plane"` and
`arguments_json` set to the following JSON.

```json
[{"$value":"Point3d","args":[0,0,0]}, {"$value":"Vector3d","args":[0,0,1]}]
```

Use the returned sketch ID with `sketch_operation`, for example
`method_name="create_line"` and `arguments_json` containing the following.

```json
[{"$value":"Point3d","args":[0,0,0]}, {"$value":"Point3d","args":[50,0,0]}]
```

Add the remaining sides, then call `validate_profile`. `sketch_catalog` lists
editing, constraint and inspection methods. Coordinates are absolute model
coordinates. NXOpenKit 1.2 profile validation and area calculations analyze
straight-line loops. NX performs its own section validation for features.

Run NX with NXOpenKit 1.2.0 installed in its compatible Python environment.
After updating the package or journal, restart the bridge in interactive NX and
restart the MCP server to load the updated tools.

## Find and name entities

In interactive NX, use `find_entities` to get a body ID, then call
`highlight_top_face_edges` with that ID. This highlights edges on the
highest upward-facing horizontal planar faces in the work coordinate system,
including hole boundaries. It returns edge IDs for subsequent features.
It does not set the NX selection list. Use `highlight_entities` to highlight
specific returned IDs, or pass an empty list with `clear=true` to clear the
bridge's highlights. Highlighting requires the interactive journal.

Use `find_entities` to search the active work part. Supported types are
`curve`, `face`, `point`, `edge`, `body`, `solidbody`, `sheetbody`, `datumplane`,
`datumaxis`, `coordinatesystem`, `sketch` and `feature`.

- `{"entity_type":"face","name":"TOP"}` finds faces with that exact name.
- `{"entity_type":"curve","name":"PROFILE*","wildcard":true}` searches by pattern.
- `{"entity_type":"face","nx_tag":55528}` finds a face by its NX session tag.
- Omit `name` and `nx_tag` to list entities, including unnamed ones. Use
  `offset` and `limit` to page through results.

Each result includes an `object_id`, name and NX tag. Pass the ID to
`rename_entity` with `new_name`, for example
`{"object_id":"RETURNED_ID","new_name":"TOP"}`. IDs and NX tags are
session-specific. Save the part to retain name changes.

For developers, the entity registry and lookup logic live in
`src/nxopenkit_mcp/resources/entity_service.py`. Add an adapter there to
support another NXOpenKit collection, then run
`python scripts/sync_entity_service.py` to update the self-contained NX
journal. The test suite checks that both copies match.

## Extrude

Call `create_extrude` with a curve name filter and limits, for example
`{"profile_name":"PROFILE*","start_distance":0,"end_distance":50,"direction":[0,0,1]}`.
The name filter uses NXOpenKit's `Part.get_curves` matching. Alternatively, pass
`profile_ids` containing the object IDs returned by `nxopenkit_invoke` on
`Part.get_curves`. Select curves that form a valid section.

Optional parameters expose the NXOpenKit extrude builder operations.

| Parameter | NXOpen enum or value |
| --- | --- |
| `start_limit_type`, `end_limit_type` | `Extend.ExtendType` member such as `ThroughAll`, `UntilNext`, `UntilSelected`, or `Symmetric` |
| `start_limit_target_id`, `end_limit_target_id` | Object ID for a selected limit target, such as a face from `Part.get_faces` |
| `body_style`, `tolerance` | `FeatureOptions.BodyStyle` member such as `Solid` or `Sheet`, and optional distance tolerance |
| `offset_type`, `end_offset`, `start_offset` | `GeometricUtilities.Type` member such as `SymmetricOffset` or `NonsymmetricOffset`, and offset distances |
| `boolean_type` | `BooleanOperation.BooleanType` member such as `Create`, `Unite`, `Subtract`, or `Intersect` |
| `target_name`, `target_ids` | Body name filter or IDs from `Part.get_bodies` for a non-create boolean |
| `draft_type`, `draft_angle`, `draft_option` | `SimpleDraft.SimpleDraftType` member, angle, and optional `MultiDraft.AngleOption` member |

Pass enum member names as exposed by your installed NXOpen Python API. For example,
to cut a body, use `boolean_type="Subtract"` and `target_ids=["BODY_ID"]` with
the desired section and limits. Distances and angles may also be NX expression
strings. Omitting `end_distance` leaves the NX builder's end limit at its default.
For a through-all cut, set `end_limit_type="ThroughAll"` and
`boolean_type="Subtract"` with the target body. NX validates which limit
combinations and target objects are valid for the selected section.
For additional NX builder options, use the generic interface with the installed
NXOpenKit API.
