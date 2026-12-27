import json
import inspect
import os
import socket
import sys
import uuid
from enum import Enum
import queue
import threading

from nxopenkit import BlockFeature, Part, Point, PointFeature
from extrude_support import create_extrude
from bridge_protocol import describe_created_feature, OperationRegistry, bridge_token, handle_connection, check_policy, run_transaction, run_open_create_save, package_info, save_work_part
from entity_service import EntityService, top_face_edges
from feature_service import FeatureService, SketchService, resolve_kit_token, marshal_kit_value, public_symbols


HOST = os.environ.get("NXOPENKIT_HOST", "127.0.0.1")
PORT = int(os.environ.get("NXOPENKIT_PORT", "9000"))
_OBJECTS = {}
_STOP_REQUESTED = False
MAX_OBJECT_HANDLES = 4096



def open_part(file_path: str) -> str:
    part = Part.open_part(file_path)
    return f"Successfully opened part: {part.name}"


def create_point(x: float, y: float, z: float) -> str:

    if Part.work_part() is None:
        raise RuntimeError("No work part is open")
    return PointFeature.create_from_coordinates(x, y, z).commit_feature()


def create_block(x: float, y: float, z: float,
                 xc_length: float, yc_length: float, zc_length: float) -> str:
    if Part.work_part() is None:
        raise RuntimeError("No work part is open")
    if min(xc_length, yc_length, zc_length) <= 0:
        raise ValueError("Block lengths must be positive")
    origin = Point.create_from_coordinates(x, y, z)
    feature = BlockFeature.create_by_origin_lengths(
        origin,
        xc_length=xc_length,
        yc_length=yc_length,
        zc_length=zc_length,
    ).commit_feature()
    return feature


def _resolve(value):
    if isinstance(value, dict) and any(key in value for key in ("$kit_enum", "$type", "$value", "$map")):
        import nxopenkit
        return resolve_kit_token(nxopenkit, value, _resolve)
    if isinstance(value, dict) and set(value) == {"$ref"}:
        try:
            return _OBJECTS[value["$ref"]]
        except KeyError:
            raise ValueError("Unknown or expired NXOpenKit object id: {}".format(value["$ref"]))
    if isinstance(value, list):
        return [_resolve(item) for item in value]
    if isinstance(value, dict):
        if set(value) == {"$enum", "name"}:
            import NXOpen
            parts = value["$enum"].split(".")
            if not parts or parts[0] != "NXOpen" or any(part.startswith("_") for part in parts):
                raise ValueError("Enum references must use a public NXOpen path")
            enum_type = NXOpen
            for part in parts[1:]:
                enum_type = getattr(enum_type, part)
            return getattr(enum_type, value["name"])
        return {key: _resolve(item) for key, item in value.items()}
    return value


def _marshal(value):
    handled, result = marshal_kit_value(value, _marshal)
    if handled:
        return result
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (list, tuple)):
        return [_marshal(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _marshal(item) for key, item in value.items()}
    kind = type(value)
    object_id = uuid.uuid4().hex
    if len(_OBJECTS) >= MAX_OBJECT_HANDLES:
        _OBJECTS.pop(next(iter(_OBJECTS)))
    _OBJECTS[object_id] = value
    try:
        label = getattr(value, "name", None) or repr(value)
    except Exception:
        label = kind.__name__
    return {
        "object_id": object_id,
        "type": "{}.{}".format(getattr(kind, "__module__", ""), kind.__name__),
        "label": str(label)[:256],
    }


def _model_operation(package, parameters):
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
        return _marshal(part.find_entity(**args))
    if operation == "fit":
        part.fit_view()
        return {"fitted": True}
    if operation == "capture":
        return {"path": part.capture_image(**args)}
    if operation == "constrain":
        values = [_resolve({"$ref": args[key]})
                  for key in ("component", "other", "geometry", "other_geometry")]
        constraint = values[0].constrain_to(values[1], values[2], values[3],
            **{key: value for key, value in args.items()
               if key not in ("component", "other", "geometry", "other_geometry")})
        return _marshal(constraint)
    raise ValueError("Unknown model operation: " + str(operation))



def dispatch(request: dict, config=None) -> dict:
    global _STOP_REQUESTED
    """Run one request inside the live NX process."""
    command = request.get("command")
    parameters = request.get("parameters", {})
    if command in ("create_point", "create_block", "create_extrude", "create_feature"):
        import nxopenkit
        if not hasattr(nxopenkit, "ModelDefinition"):
            raise RuntimeError("Install the updated NXOpenKit package before creating features.")
    if command == "model_operation":
        import nxopenkit
        return {"success": True, "result": _model_operation(nxopenkit, parameters)}
    if command == "inspect_top_face_edges":
        import nxopenkit
        faces, edges, height = top_face_edges(nxopenkit, parameters["body_id"], _OBJECTS,
                                               parameters.get("tolerance", 0.001), parameters.get("direction"))
        return {"success": True, "result": {"face_count": len(faces), "edge_count": len(edges),
                "height": height, "edge_ids": [_marshal(edge)["object_id"] for edge in edges]}}
    if command in ("highlight_entities", "highlight_top_face_edges"):
        raise RuntimeError("Highlighting requires the interactive NX journal")
    if command in ("feature_catalog", "create_feature", "inspect_feature", "update_feature",
                   "sketch_catalog", "sketch_operation"):
        import nxopenkit
        service = FeatureService(nxopenkit, _resolve, _marshal)
        if command in ("sketch_catalog", "sketch_operation"):
            sketches = SketchService(nxopenkit, _resolve, _marshal)
            result = sketches.catalog() if command == "sketch_catalog" else sketches.call(**parameters)
        elif command == "inspect_feature":
            result = service.inspect_feature(**parameters)
        elif command == "update_feature":
            result = service.update_feature(**parameters)
        else:
            result = service.catalog(**parameters) if command == "feature_catalog" else service.create(**parameters)
            if command == "create_feature" and isinstance(result, dict) and "object_id" in result:
                obj = _OBJECTS.get(result["object_id"])
                if isinstance(obj, nxopenkit.Feature):
                    details = describe_created_feature(nxopenkit, obj, _marshal)
                    details["feature"]["object_id"] = result["object_id"]
                    for body, wrapper in zip(details["bodies"], obj.get_bodies()):
                        body["object_id"] = _marshal(wrapper)["object_id"]
                    result = dict(result, **details)
        return {"success": True, "result": result}
    if command == "get_nx_selection":
        import nxopenkit
        return {"success": True, "result": _marshal(nxopenkit.Selection.get_selected())}
    if command in ("find_entities", "rename_entity"):
        import nxopenkit
        service = EntityService(nxopenkit, _OBJECTS, _marshal)
        result = service.find(**parameters) if command == "find_entities" else service.rename(**parameters)
        return {"success": True, "result": result}
    if command == "nxopenkit_api":
        import nxopenkit
        result = {}
        for symbol_name in public_symbols(nxopenkit):
            if symbol_name.startswith("_"):
                continue
            symbol = getattr(nxopenkit, symbol_name, None)
            if isinstance(symbol, type) and issubclass(symbol, Enum):
                result[symbol_name] = {"enum_members": {item.name: item.value for item in symbol}}
                continue
            methods = {}
            properties = []
            for method_name in dir(symbol):
                if method_name.startswith("_"):
                    continue
                try:
                    candidate = getattr(symbol, method_name)
                    if callable(candidate):
                        try:
                            signature = str(inspect.signature(candidate))
                        except (TypeError, ValueError):
                            signature = None
                        doc = getattr(candidate, "__doc__", None)
                        methods[method_name] = {
                            "signature": signature,
                            "summary": doc.splitlines()[0] if doc else None,
                        }
                    elif isinstance(candidate, property):
                        properties.append(method_name)
                except Exception:
                    pass
            if methods or properties:
                result[symbol_name] = {
                    "methods": methods,
                    "properties": sorted(set(properties)),
                }
        return {"success": True, "result": result}
    if command == "nxopenkit_version":
        import nxopenkit
        return {"success": True, "result": nxopenkit.__version__}
    if command == "create_extrude":
        import nxopenkit
        feature = create_extrude(nxopenkit, parameters, _OBJECTS, return_feature=True)
        return {"success": True, "result": describe_created_feature(nxopenkit, feature, _marshal)}
    if command == "stop_bridge":
        _STOP_REQUESTED = True
        return {"success": True, "result": "NXOpenKit batch bridge stopped"}
    if command == "nxopenkit_invoke":
        import nxopenkit
        class_name = parameters["class_name"]
        method_name = parameters["method_name"]
        object_id = parameters.get("object_id")
        if not object_id and class_name not in public_symbols(nxopenkit):
            raise ValueError("Unknown public NXOpenKit symbol: {}".format(class_name))
        if not method_name or method_name.startswith("_"):
            raise ValueError("Only public NXOpenKit methods can be invoked")
        args = json.loads(parameters.get("arguments_json", "[]"))
        kwargs = json.loads(parameters.get("keyword_arguments_json", "{}"))
        if not isinstance(args, list) or not isinstance(kwargs, dict):
            raise ValueError("arguments_json must be a list and keyword_arguments_json an object")
        target = _OBJECTS[object_id] if object_id else getattr(nxopenkit, class_name)
        method = getattr(target, method_name, None)
        if method is None or not callable(method):
            raise ValueError("{} has no callable public method {}".format(class_name, method_name))
        result = method(*[_resolve(value) for value in args],
                        **{key: _resolve(value) for key, value in kwargs.items()})
        return {"success": True, "result": _marshal(result)}
    if command in ("nxopenkit_get_property", "nxopenkit_set_property"):
        import nxopenkit
        class_name = parameters["class_name"]
        property_name = parameters["property_name"]
        object_id = parameters.get("object_id")
        if (not object_id and class_name not in public_symbols(nxopenkit)) or not property_name or property_name.startswith("_"):
            raise ValueError("Unknown public NXOpenKit symbol or property")
        target = _OBJECTS[object_id] if object_id else getattr(nxopenkit, class_name)
        if command == "nxopenkit_get_property":
            return {"success": True, "result": _marshal(getattr(target, property_name))}
        setattr(target, property_name, _resolve(json.loads(parameters.get("value_json", "null"))))
        return {"success": True, "result": "Set {}.{}".format(class_name, property_name)}
    if command in ("save_part", "save_and_close"):
        result = save_work_part(Part, parameters, config or {}, close=command == "save_and_close")
        if command == "save_and_close":
            _OBJECTS.clear()
        return {"success": True, "result": result}
    commands = {
        "open_part": lambda: open_part(parameters["file_path"]),
        "create_point": lambda: create_point(
            float(parameters["x"]), float(parameters["y"]), float(parameters["z"])
        ),
        "create_block": lambda: create_block(
            float(parameters["x"]), float(parameters["y"]), float(parameters["z"]),
            float(parameters["xc_length"]), float(parameters["yc_length"]),
            float(parameters["zc_length"]),
        ),
    }
    if command not in commands:
        raise ValueError("Unknown command: {}".format(command))
    result = commands[command]()
    if command in ("create_point", "create_block"):
        import nxopenkit
        result = describe_created_feature(nxopenkit, result, _marshal)
    return {"success": True, "result": result}


def serve() -> None:
    """Dispatch all NX calls serially on the batch process main thread."""
    from pathlib import Path
    config_path = os.environ.get("NXOPENKIT_CONFIG") or os.path.join(
        os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config"),
        "nxopenkit-mcp", "config.json")
    config = json.loads(Path(config_path).read_text(encoding="utf-8")) if os.path.isfile(config_path) else {}
    timeout = float(os.environ.get("NXOPENKIT_TIMEOUT", config.get("timeout", 120)))
    if HOST not in ("127.0.0.1", "localhost"):
        raise ValueError("Bridge host must be loopback")
    token = bridge_token()
    registry, work_queue = OperationRegistry(), queue.Queue()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind((HOST, PORT))
        listener.listen(8)
        listener.settimeout(0.5)
        def listen():
            while not _STOP_REQUESTED:
                try:
                    connection, _ = listener.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                worker = threading.Thread(target=handle_connection,
                    args=(connection, registry, token, work_queue.put, timeout), daemon=True)
                worker.start()
        threading.Thread(target=listen, daemon=True).start()
        while not _STOP_REQUESTED:
            try:
                item = work_queue.get(timeout=0.5)
            except queue.Empty:
                continue
            def execute(request):
                command, parameters = request["command"], request.get("parameters", {})
                check_policy(command, parameters, config)
                if command == "bridge_info":
                    import nxopenkit
                    return {"bridge_revision": "model-replay-1", "mode": "batch",
                            "nxopenkit": package_info(nxopenkit),
                            "file_roots": config.get("file_roots", []),
                            "read_only": config.get("read_only", False),
                            "protocol_version": 1}
                def model(entry):
                    check_policy(entry["command"], entry.get("parameters", {}), config)
                    return dispatch(entry, config)["result"]
                if command == "execute_transaction":
                    return run_transaction(parameters, model)
                if command == "open_create_save":
                    return run_open_create_save(parameters, model)
                return dispatch(request, config)["result"]
            registry.execute(item, execute)


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("Batch bridge accepts no file arguments; use MCP tools")
    serve()
