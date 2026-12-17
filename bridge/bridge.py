import json
import socket
import sys

from nxopenkit import BlockFeature, Part, Point, PointFeature


HOST = "127.0.0.1"
PORT = 9000



def open_part(file_path: str) -> str:
    part = Part.open_part(file_path)
    return f"Successfully opened part: {part.name}"


def create_point(x: float, y: float, z: float) -> str:

    if Part.work_part() is None:
        raise RuntimeError("No work part is open")
    PointFeature.create_from_coordinates(x, y, z).commit_feature()
    return "Created point at ({}, {}, {})".format(x, y, z)


def save_part(file_path: str) -> str:

    if Part.work_part() is None:
        raise RuntimeError("No work part is open")
    Part.save_as(file_path)
    return "Saved part: {}".format(file_path)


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
    return "Created block feature: {}".format(getattr(feature, "name", "Block"))


def open_create_save(source_file: str, x: float, y: float, z: float, destination_file: str) -> str:

    open_result = open_part(source_file)
    point_result = create_point(x, y, z)
    save_result = save_part(destination_file)

    return "{}\n{}\n{}".format(open_result, point_result, save_result)


def dispatch(request: dict) -> dict:
    """Run one request inside the live NX process."""
    command = request.get("command")
    parameters = request.get("parameters", {})
    commands = {
        "open_part": lambda: open_part(parameters["file_path"]),
        "create_point": lambda: create_point(
            float(parameters["x"]), float(parameters["y"]), float(parameters["z"])
        ),
        "save_part": lambda: save_part(parameters["file_path"]),
        "create_block": lambda: create_block(
            float(parameters["x"]), float(parameters["y"]), float(parameters["z"]),
            float(parameters["xc_length"]), float(parameters["yc_length"]),
            float(parameters["zc_length"]),
        ),
        "open_create_save": lambda: open_create_save(
            parameters["source_file"], float(parameters["x"]),
            float(parameters["y"]), float(parameters["z"]),
            parameters["destination_file"],
        ),
    }
    if command not in commands:
        raise ValueError("Unknown command: {}".format(command))
    return {"success": True, "result": commands[command]()}


def serve() -> None:
    """Keep the NX session available for repeated MCP commands."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind((HOST, PORT))
        listener.listen()
        print("NXOpenKit bridge listening on {}:{}".format(HOST, PORT), flush=True)

        while True:
            connection, _ = listener.accept()
            with connection:
                stream = connection.makefile("r", encoding="utf-8")
                line = stream.readline()
                if not line:
                    continue
                try:
                    response = dispatch(json.loads(line))
                except Exception as exc:
                    response = {"success": False, "error": str(exc)}
                connection.sendall((json.dumps(response) + "\n").encode("utf-8"))


if __name__ == "__main__":

    try:
        if len(sys.argv) == 1:
            serve()
        elif len(sys.argv) == 6:
            print(open_create_save(
                sys.argv[1],
                float(sys.argv[2]),
                float(sys.argv[3]),
                float(sys.argv[4]),
                sys.argv[5],
            ))
        else:
            file_path = sys.argv[1]
            print(open_part(file_path))

    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
