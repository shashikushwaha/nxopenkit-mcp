import json
import socket
import sys
import threading

from nxopenkit import Part, Point, BlockFeature


HOST = "127.0.0.1"
PORT = 9000



def open_part(file_path: str) -> str:
    part = Part.open_part(file_path)
    return f"Successfully opened part: {part.name}"


def create_point(x: float, y: float, z: float) -> str:

    if Part.work_part() is None:
        raise RuntimeError("No work part is open")
    Point.create_from_coordinates(x, y, z)
    return "Created point at ({}, {}, {})".format(x, y, z)


def save_part(file_path: str) -> str:

    if Part.work_part() is None:
        raise RuntimeError("No work part is open")
    Part.save_as(file_path)
    return "Saved part: {}".format(file_path)


def open_create_save(source_file: str, x: float, y: float, z: float, destination_file: str) -> str:

    open_result = open_part(source_file)
    point_result = create_point(x, y, z)
    save_result = save_part(destination_file)

    return "{}\n{}\n{}".format(open_result, point_result, save_result)


if __name__ == "__main__":

    try:
        if len(sys.argv) == 6:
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