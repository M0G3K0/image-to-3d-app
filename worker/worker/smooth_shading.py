"""Recompute OBJ corner normals using a crease-angle smoothing rule."""

from __future__ import annotations

import math
from dataclasses import dataclass

from worker.execution import Execution, ExecutionFailureReason, ProcessingFailure, ProcessingResult

PROCESSING_KIND = "smooth_shading"
MESH_INPUT_NAME = "mesh"
CREASE_ANGLE_CONDITION = "creaseAngleDegrees"
ALGORITHM_VERSION = "area-weighted-crease-angle-1"
DEFAULT_CREASE_ANGLE_DEGREES = 30.0
NORMAL_MAGNITUDE_MINIMUM = 1e-12
OUTPUT_NAME = "smoothed.obj"


class SmoothShadingInputError(ValueError):
    """The request or OBJ input is invalid."""


class SmoothShadingCalculationError(ProcessingFailure):
    """A shading normal is mathematically or numerically undetermined."""

    def __init__(self, message: str):
        super().__init__(ExecutionFailureReason.NORMAL_UNDETERMINED)
        self.message = message


@dataclass(frozen=True)
class SmoothShadingResult:
    mesh_data: bytes
    applied_conditions: dict[str, str]


@dataclass(frozen=True)
class _Corner:
    vertex_index: int
    vertex_reference: str
    texture_reference: str | None


@dataclass(frozen=True)
class _Face:
    line_index: int
    corners: tuple[_Corner, _Corner, _Corner]
    area_normal: tuple[float, float, float] | None
    unit_normal: tuple[float, float, float] | None


class _UnionFind:
    def __init__(self, size: int) -> None:
        self.parent = list(range(size))

    def find(self, item: int) -> int:
        parent = self.parent[item]
        if parent != item:
            self.parent[item] = self.find(parent)
        return self.parent[item]

    def union(self, left: int, right: int) -> None:
        left_root = self.find(left)
        right_root = self.find(right)
        if left_root == right_root:
            return
        lower, higher = sorted((left_root, right_root))
        self.parent[higher] = lower


def _line_parts(line: str) -> tuple[str, str, str]:
    if line.endswith("\r\n"):
        return line[:-2], "\r\n", ""
    if line.endswith(("\n", "\r")):
        return line[:-1], line[-1], ""
    return line, "", ""


def _parse_angle(conditions: dict[str, str]) -> tuple[float, str]:
    if set(conditions) - {CREASE_ANGLE_CONDITION}:
        raise SmoothShadingInputError("smooth shading conditions are invalid")
    raw_value = conditions.get(CREASE_ANGLE_CONDITION)
    if raw_value is None:
        angle = DEFAULT_CREASE_ANGLE_DEGREES
    else:
        try:
            angle = float(raw_value)
        except (TypeError, ValueError) as error:
            raise SmoothShadingInputError("crease angle must be a number") from error
    if not math.isfinite(angle) or angle < 0.0 or angle > 180.0:
        raise SmoothShadingInputError("crease angle must be between 0 and 180 degrees")
    if angle == 0.0:
        angle = 0.0
    return angle, format(angle, ".17g")


def _resolve_index(raw: str, count: int, name: str) -> int:
    try:
        value = int(raw)
    except ValueError as error:
        raise SmoothShadingInputError(f"OBJ {name} index must be an integer") from error
    if value == 0:
        raise SmoothShadingInputError(f"OBJ {name} index cannot be zero")
    resolved = value - 1 if value > 0 else count + value
    if resolved < 0 or resolved >= count:
        raise SmoothShadingInputError(f"OBJ face references an undefined {name}")
    return resolved


def _parse_corner(reference: str, vertex_count: int, texture_count: int) -> _Corner:
    parts = reference.split("/")
    if len(parts) > 3 or not parts[0]:
        raise SmoothShadingInputError("OBJ face vertex reference is invalid")
    vertex_index = _resolve_index(parts[0], vertex_count, "vertex")
    texture_reference = parts[1] if len(parts) >= 2 and parts[1] else None
    if texture_reference is not None:
        _resolve_index(texture_reference, texture_count, "texture coordinate")
    return _Corner(vertex_index, parts[0], texture_reference)


def _cross(left: tuple[float, float, float], right: tuple[float, float, float]) -> tuple[float, float, float]:
    return (
        left[1] * right[2] - left[2] * right[1],
        left[2] * right[0] - left[0] * right[2],
        left[0] * right[1] - left[1] * right[0],
    )


def _subtract(left: tuple[float, float, float], right: tuple[float, float, float]) -> tuple[float, float, float]:
    return tuple(left[axis] - right[axis] for axis in range(3))


def _dot(left: tuple[float, float, float], right: tuple[float, float, float]) -> float:
    return math.fsum(left[axis] * right[axis] for axis in range(3))


def _parse_obj(source: bytes):
    try:
        text = source.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise SmoothShadingInputError("OBJ must be UTF-8 text") from error

    lines = text.splitlines(keepends=True)
    output_lines = list(lines)
    vertices: list[tuple[float, float, float]] = []
    faces: list[_Face] = []
    texture_count = 0
    first_face_line: int | None = None
    for line_index, line in enumerate(lines):
        content, ending, _unused = _line_parts(line)
        geometry, marker, comment = content.partition("#")
        tokens = geometry.split()
        if not tokens:
            continue
        kind = tokens[0]
        if kind == "v":
            if len(tokens) not in {4, 5, 7, 8}:
                raise SmoothShadingInputError("OBJ vertices must use XYZ, XYZ+RGB, or XYZ+RGBA records")
            try:
                coordinates = tuple(float(value) for value in tokens[1:4])
            except ValueError as error:
                raise SmoothShadingInputError("OBJ vertex coordinates must be numbers") from error
            if not all(math.isfinite(value) for value in coordinates):
                raise SmoothShadingInputError("OBJ vertex coordinates must be finite")
            vertices.append(coordinates)
        elif kind == "vt":
            texture_count += 1
        elif kind == "vn":
            output_lines[line_index] = (comment + ending) if comment else ""
        elif kind == "f":
            if first_face_line is None:
                first_face_line = line_index
            if len(tokens) != 4:
                raise SmoothShadingInputError("smooth shading input must contain triangular OBJ faces")
            corners = tuple(_parse_corner(item, len(vertices), texture_count) for item in tokens[1:])
            points = tuple(vertices[corner.vertex_index] for corner in corners)
            area_normal = _cross(_subtract(points[1], points[0]), _subtract(points[2], points[0]))
            if not all(math.isfinite(value) for value in area_normal):
                raise SmoothShadingInputError("OBJ face normal is not finite")
            magnitude = math.hypot(*area_normal)
            if not math.isfinite(magnitude):
                raise SmoothShadingInputError("OBJ face area is not finite")
            if magnitude == 0.0:
                faces.append(_Face(line_index, corners, None, None))
            else:
                unit = tuple(value / magnitude for value in area_normal)
                faces.append(_Face(line_index, corners, area_normal, unit))
            rebuilt = ["f"]
            for corner in corners:
                if corner.texture_reference is None:
                    rebuilt.append(f"{corner.vertex_reference}//")
                else:
                    rebuilt.append(f"{corner.vertex_reference}/{corner.texture_reference}/")
            if marker:
                rebuilt_line = " ".join(rebuilt) + " " + marker + comment + ending
            else:
                rebuilt_line = " ".join(rebuilt) + ending
            output_lines[line_index] = rebuilt_line

    if not vertices:
        raise SmoothShadingInputError("OBJ contains no vertices")
    if not faces or first_face_line is None:
        raise SmoothShadingInputError("OBJ contains no triangular faces")
    if not any(face.unit_normal is not None for face in faces):
        raise SmoothShadingCalculationError("normal cannot be determined")
    return output_lines, vertices, faces, first_face_line


def smooth_shading_obj(source: bytes, operation_conditions: dict[str, str]) -> SmoothShadingResult:
    angle, recorded_angle = _parse_angle(operation_conditions)
    output_lines, vertices, faces, first_face_line = _parse_obj(source)

    corner_ids: dict[tuple[int, int], int] = {}
    corner_count = 0
    for face_index, face in enumerate(faces):
        if face.unit_normal is None:
            continue
        for corner_index in range(3):
            corner_ids[(face_index, corner_index)] = corner_count
            corner_count += 1
    components = _UnionFind(corner_count)

    edge_occurrences: dict[tuple[int, int], list[tuple[int, dict[int, int]]]] = {}
    for face_index, face in enumerate(faces):
        if face.unit_normal is None:
            continue
        for corner_index in range(3):
            next_corner = (corner_index + 1) % 3
            left_vertex = face.corners[corner_index].vertex_index
            right_vertex = face.corners[next_corner].vertex_index
            edge = tuple(sorted((left_vertex, right_vertex)))
            edge_occurrences.setdefault(edge, []).append(
                (face_index, {left_vertex: corner_ids[(face_index, corner_index)],
                              right_vertex: corner_ids[(face_index, next_corner)]})
            )

    for occurrences in edge_occurrences.values():
        ordered = sorted(occurrences, key=lambda item: item[0])
        for index, (left_face_index, left_corners) in enumerate(ordered):
            left_normal = faces[left_face_index].unit_normal
            assert left_normal is not None
            for right_face_index, right_corners in ordered[index + 1:]:
                right_normal = faces[right_face_index].unit_normal
                assert right_normal is not None
                cosine = max(-1.0, min(1.0, _dot(left_normal, right_normal)))
                dihedral = math.degrees(math.acos(cosine))
                if dihedral <= angle:
                    edge = set(left_corners)
                    for vertex_index in edge:
                        components.union(left_corners[vertex_index], right_corners[vertex_index])

    group_faces: dict[tuple[int, int], list[int]] = {}
    corner_groups: dict[tuple[int, int], tuple[int, int]] = {}
    for face_index, face in enumerate(faces):
        if face.unit_normal is None:
            continue
        for corner_index, corner in enumerate(face.corners):
            key = (corner.vertex_index, components.find(corner_ids[(face_index, corner_index)]))
            group_faces.setdefault(key, []).append(face_index)
            corner_groups[(face_index, corner_index)] = key

    normals: list[tuple[float, float, float]] = []
    normal_index_by_group: dict[tuple[int, int], int] = {}
    for group, face_indexes in group_faces.items():
        try:
            averaged = tuple(
                math.fsum(faces[face_index].area_normal[axis] for face_index in face_indexes)
                for axis in range(3)
            )
            magnitude = math.hypot(*averaged)
        except (OverflowError, ValueError) as error:
            raise SmoothShadingCalculationError("normal cannot be determined") from error
        if not math.isfinite(magnitude) or magnitude <= NORMAL_MAGNITUDE_MINIMUM:
            raise SmoothShadingCalculationError("normal cannot be determined")
        normal = tuple(value / magnitude for value in averaged)
        if not all(math.isfinite(value) for value in normal):
            raise SmoothShadingInputError("smooth normal is not finite")
        normals.append(normal)
        normal_index_by_group[group] = len(normals)

    for face_index, face in enumerate(faces):
        rebuilt = ["f"]
        for corner_index, corner in enumerate(face.corners):
            prefix = corner.vertex_reference
            if corner.texture_reference is not None:
                prefix += f"/{corner.texture_reference}"
            if face.unit_normal is None:
                rebuilt.append(prefix)
            else:
                group = corner_groups[(face_index, corner_index)]
                rebuilt.append(f"{prefix}//{normal_index_by_group[group]}" if corner.texture_reference is None
                               else f"{prefix}/{normal_index_by_group[group]}")
        original_line = output_lines[face.line_index]
        content, ending, _unused = _line_parts(original_line)
        _geometry, marker, comment = content.partition("#")
        output_lines[face.line_index] = " ".join(rebuilt) + (" " + marker + comment if marker else "") + ending

    first_ending = _line_parts(output_lines[first_face_line])[1]
    if not first_ending:
        first_ending = "\n"
    normal_lines = ["vn " + " ".join(format(value, ".17g") for value in normal) + first_ending
                    for normal in normals]
    output_lines[first_face_line:first_face_line] = normal_lines

    return SmoothShadingResult(
        "".join(output_lines).encode("utf-8"),
        {
            "algorithmVersion": ALGORITHM_VERSION,
            CREASE_ANGLE_CONDITION: recorded_angle,
        },
    )


class SmoothShadingProcessor:
    """Recompute shading normals and publish one OBJ in the execution workspace."""

    def __call__(self, execution: Execution) -> ProcessingResult:
        if execution.processing_kind != PROCESSING_KIND:
            raise SmoothShadingInputError("processing kind is not supported by this processor")
        reference = (execution.input_references or {}).get(MESH_INPUT_NAME)
        if not reference:
            raise SmoothShadingInputError("mesh input reference is required")
        source = execution.workspace.input_file(reference).read_bytes()
        result = smooth_shading_obj(source, dict(execution.operation_conditions or {}))
        output_reference = execution.workspace.write_output(
            OUTPUT_NAME,
            lambda stream: stream.write(result.mesh_data),
        )
        return ProcessingResult(
            output_references=(output_reference,),
            output_format_identifier="obj",
            applied_conditions=result.applied_conditions,
        )
