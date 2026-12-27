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
