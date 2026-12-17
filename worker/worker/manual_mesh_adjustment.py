"""Apply one user-selected orientation correction to a Wavefront OBJ mesh."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass

from worker.execution import ProcessingResult

PROCESSING_KIND = "manual_adjustment"
MESH_INPUT_NAME = "mesh"
OUTPUT_NAME = "manually-adjusted.obj"


class ManualMeshAdjustmentInputError(ValueError):
    """The requested operation or source OBJ cannot be used for correction."""


@dataclass(frozen=True)
class AdjustmentResult:
    mesh_data: bytes
    applied_conditions: dict[str, str]


def _dot(left: tuple[float, float, float], right: tuple[float, float, float]) -> float:
    return sum(a * b for a, b in zip(left, right))


def _parse_adjustment(conditions: dict[str, str]):
    adjustment = conditions.get("adjustment")
    if adjustment == "rotate" and set(conditions) == {"adjustment", "axis", "angleDegrees"}:
        axis = conditions["axis"]
        if axis not in {"x", "y", "z"}:
            raise ManualMeshAdjustmentInputError("rotation axis must be x, y, or z")
        try:
            angle_degrees = float(conditions["angleDegrees"])
        except ValueError as error:
            raise ManualMeshAdjustmentInputError("rotation angle must be a number") from error
        if not math.isfinite(angle_degrees):
            raise ManualMeshAdjustmentInputError("rotation angle must be finite")
        return adjustment, axis, angle_degrees
    if adjustment == "mirror_left_right" and set(conditions) == {"adjustment"}:
        return adjustment, "x", None
    raise ManualMeshAdjustmentInputError("manual adjustment conditions are invalid")


def _rotation_matrix(axis: str, angle_degrees: float) -> tuple[tuple[float, float, float], ...]:
    reduced = math.remainder(angle_degrees, 360.0)
    if reduced in {0.0, 90.0, -90.0, 180.0, -180.0}:
        quarter_turns = {
            0.0: (1.0, 0.0),
            90.0: (0.0, 1.0),
            -90.0: (0.0, -1.0),
            180.0: (-1.0, 0.0),
            -180.0: (-1.0, 0.0),
        }
        cosine, sine = quarter_turns[reduced]
    else:
        radians = math.radians(reduced)
        cosine, sine = math.cos(radians), math.sin(radians)
    if axis == "x":
        return ((1.0, 0.0, 0.0), (0.0, cosine, -sine), (0.0, sine, cosine))
    if axis == "y":
        return ((cosine, 0.0, sine), (0.0, 1.0, 0.0), (-sine, 0.0, cosine))
    return ((cosine, -sine, 0.0), (sine, cosine, 0.0), (0.0, 0.0, 1.0))


def _matrix_and_center(orientation, vertices):
    minimum = tuple(min(vertex[axis] for vertex in vertices) for axis in range(3))
    maximum = tuple(max(vertex[axis] for vertex in vertices) for axis in range(3))
    center = tuple(minimum[axis] * 0.5 + maximum[axis] * 0.5 for axis in range(3))
    translation = tuple(center[row] - _dot(orientation[row], center) for row in range(3))
    matrix = [
        [orientation[row][0], orientation[row][1], orientation[row][2], translation[row]]
        for row in range(3)
    ] + [[0.0, 0.0, 0.0, 1.0]]
    return center, translation, matrix


def _parse_obj(data: bytes):
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise ManualMeshAdjustmentInputError("OBJ must be UTF-8 text") from error

    lines = text.splitlines(keepends=True)
    vertices: list[tuple[float, float, float]] = []
    vertex_indexes: list[int] = []
    normals: list[tuple[float, float, float]] = []
    normal_indexes: list[int] = []
    parsed_lines = []
    for index, line in enumerate(lines):
        if line.endswith("\r\n"):
            content, ending = line[:-2], "\r\n"
        elif line.endswith(("\n", "\r")):
            content, ending = line[:-1], line[-1]
        else:
            content, ending = line, ""
        geometry, marker, comment = content.partition("#")
        tokens = geometry.split()
        parsed_lines.append((tokens, marker + comment if marker else "", ending))
        if not tokens or tokens[0] not in {"v", "vn"}:
            continue
        if len(tokens) < 4:
            raise ManualMeshAdjustmentInputError(f"OBJ {tokens[0]} record must contain three coordinates")
        if tokens[0] == "v" and len(tokens) not in {4, 7, 8}:
            raise ManualMeshAdjustmentInputError("OBJ vertices must use XYZ, XYZ+RGB, or XYZ+RGBA records")
        if tokens[0] == "vn" and len(tokens) != 4:
            raise ManualMeshAdjustmentInputError("OBJ normal record must contain exactly three coordinates")
        try:
            coordinates = tuple(float(value) for value in tokens[1:4])
        except ValueError as error:
            raise ManualMeshAdjustmentInputError(f"OBJ {tokens[0]} coordinates must be numbers") from error
        if not all(math.isfinite(value) for value in coordinates):
            raise ManualMeshAdjustmentInputError(f"OBJ {tokens[0]} coordinates must be finite")
        if tokens[0] == "v":
            vertices.append(coordinates)
            vertex_indexes.append(index)
        else:
            normals.append(coordinates)
            normal_indexes.append(index)

    if not vertices:
        raise ManualMeshAdjustmentInputError("OBJ contains no vertices to adjust")
    return parsed_lines, vertices, vertex_indexes, normals, normal_indexes


def adjust_obj(data: bytes, operation_conditions: dict[str, str]) -> AdjustmentResult:
    adjustment, axis, angle_degrees = _parse_adjustment(operation_conditions)
    lines, vertices, vertex_indexes, normals, normal_indexes = _parse_obj(data)

    if adjustment == "mirror_left_right":
        orientation = ((-1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
    else:
        orientation = _rotation_matrix(axis, angle_degrees)
    _center, translation, transform = _matrix_and_center(orientation, vertices)

    def transform_position(value):
        return tuple(_dot(orientation[row], value) + translation[row] for row in range(3))

    def transform_direction(value):
        return tuple(_dot(orientation[row], value) for row in range(3))

    output_lines = list(lines)
    for index, vertex in zip(vertex_indexes, vertices):
        tokens, comment, ending = lines[index]
        transformed = transform_position(vertex)
        output_lines[index] = (["v", *(_format(value) for value in transformed), *tokens[4:]], comment, ending)
    for index, normal in zip(normal_indexes, normals):
        tokens, comment, ending = lines[index]
        transformed = transform_direction(normal)
        output_lines[index] = (["vn", *(_format(value) for value in transformed)], comment, ending)

    if adjustment == "mirror_left_right":
        for index, (tokens, comment, ending) in enumerate(lines):
            if tokens and tokens[0] == "f":
                if len(tokens) < 4:
                    raise ManualMeshAdjustmentInputError("OBJ face must contain at least three vertices")
                output_lines[index] = (["f", *reversed(tokens[1:])], comment, ending)

    rendered = []
    for tokens, comment, ending in output_lines:
        content = " ".join(tokens)
        if comment:
            content = f"{content} {comment}" if content else comment
        rendered.append(content + ending)

    conditions = {
        "manualAdjustment": adjustment,
        "coordinateTransform": json.dumps(transform, separators=(",", ":"), allow_nan=False),
        "normalTransform": "reflection_x" if adjustment == "mirror_left_right" else f"rotation_{axis}",
        "faceWindingReversed": "true" if adjustment == "mirror_left_right" else "false",
    }
    if adjustment == "mirror_left_right":
        conditions["mirrorAxis"] = "x"
    else:
        conditions["rotationAxis"] = axis
        conditions["rotationDegrees"] = operation_conditions["angleDegrees"]
    return AdjustmentResult("".join(rendered).encode("utf-8"), conditions)


def _format(value: float) -> str:
    if not math.isfinite(value):
        raise ManualMeshAdjustmentInputError("manual adjustment produced a non-finite coordinate")
    return format(value, ".17g")


class ManualMeshAdjustmentProcessor:
    """Apply one requested rotation or left-right mirror in an execution workspace."""

    def __call__(self, execution):
        if execution.processing_kind != PROCESSING_KIND:
            raise ManualMeshAdjustmentInputError("processing kind is not supported by this processor")
        reference = (execution.input_references or {}).get(MESH_INPUT_NAME)
        if not reference:
            raise ManualMeshAdjustmentInputError("mesh input reference is required")
        source = execution.workspace.input_file(reference).read_bytes()
        result = adjust_obj(source, dict(execution.operation_conditions or {}))
        output_reference = execution.workspace.write_output(
            OUTPUT_NAME,
            lambda stream: stream.write(result.mesh_data),
        )
        return ProcessingResult(
            output_references=(output_reference,),
            output_format_identifier="obj",
            applied_conditions=result.applied_conditions,
        )
