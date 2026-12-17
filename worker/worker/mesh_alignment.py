"""Deterministic, provisional PCA alignment for Wavefront OBJ meshes."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass

from worker.execution import ProcessingResult

PROCESSING_KIND = "alignment"
MESH_INPUT_NAME = "mesh"
OUTPUT_NAME = "aligned.obj"
ALGORITHM_VERSION = "vertex-pca-initial-1"

# These are implementation starting values, not validated product tolerances.
EIGENVALUE_GAP_TOLERANCE = 1e-3
RELATIVE_RANK_TOLERANCE = 1e-12
JACOBI_RELATIVE_TOLERANCE = 1e-15


class MeshAlignmentInputError(ValueError):
    """The input is not a usable OBJ vertex set."""


@dataclass(frozen=True)
class AlignmentResult:
    mesh_data: bytes
    applied_conditions: dict[str, str]


def _dot(left: tuple[float, float, float], right: tuple[float, float, float]) -> float:
    return sum(a * b for a, b in zip(left, right))


def _cross(left: tuple[float, float, float], right: tuple[float, float, float]) -> tuple[float, float, float]:
    return (
        left[1] * right[2] - left[2] * right[1],
        left[2] * right[0] - left[0] * right[2],
        left[0] * right[1] - left[1] * right[0],
    )


def _normalize(vector: tuple[float, float, float]) -> tuple[float, float, float]:
    length = math.sqrt(_dot(vector, vector))
    if not math.isfinite(length) or length == 0:
        raise MeshAlignmentInputError("OBJ vertices do not define a usable principal axis")
    return tuple(value / length for value in vector)


def _canonical_sign(vector: tuple[float, float, float]) -> tuple[float, float, float]:
    # max() returns the first index for equal magnitudes: x, then y, then z.
    dominant_index = max(range(3), key=lambda index: abs(vector[index]))
    if vector[dominant_index] < 0:
        return tuple(-value for value in vector)
    return vector


def _symmetric_eigenvectors(covariance: list[list[float]]) -> tuple[list[float], list[tuple[float, float, float]]]:
    """Diagonalize a symmetric 3x3 matrix with deterministic Jacobi rotations."""
    matrix = [row[:] for row in covariance]
    vectors = [[1.0 if row == column else 0.0 for column in range(3)] for row in range(3)]
    scale = max((abs(value) for row in matrix for value in row), default=0.0)
    if scale == 0:
        return [0.0, 0.0, 0.0], [(1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)]

    converged = False
    for _ in range(64):
        p, q = max(((0, 1), (0, 2), (1, 2)), key=lambda pair: abs(matrix[pair[0]][pair[1]]))
        off_diagonal = matrix[p][q]
        if abs(off_diagonal) <= scale * JACOBI_RELATIVE_TOLERANCE:
            converged = True
            break
        tau = (matrix[q][q] - matrix[p][p]) / (2.0 * off_diagonal)
        sign = 1.0 if tau >= 0 else -1.0
        tangent = sign / (abs(tau) + math.sqrt(1.0 + tau * tau))
        cosine = 1.0 / math.sqrt(1.0 + tangent * tangent)
        sine = tangent * cosine

        app, aqq = matrix[p][p], matrix[q][q]
        matrix[p][p] = app - tangent * off_diagonal
        matrix[q][q] = aqq + tangent * off_diagonal
        matrix[p][q] = matrix[q][p] = 0.0
        for index in range(3):
            if index in (p, q):
                continue
            aip, aiq = matrix[index][p], matrix[index][q]
            matrix[index][p] = matrix[p][index] = cosine * aip - sine * aiq
            matrix[index][q] = matrix[q][index] = sine * aip + cosine * aiq
        for index in range(3):
            vip, viq = vectors[index][p], vectors[index][q]
            vectors[index][p] = cosine * vip - sine * viq
            vectors[index][q] = sine * vip + cosine * viq

    if not converged:
        raise MeshAlignmentInputError("OBJ covariance eigenvectors did not converge")

    eigenpairs = [
        (matrix[index][index], tuple(vectors[row][index] for row in range(3)), index)
        for index in range(3)
    ]
    eigenpairs.sort(key=lambda item: (-item[0], item[2]))
    return [item[0] for item in eigenpairs], [item[1] for item in eigenpairs]


def _parse_obj(data: bytes):
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise MeshAlignmentInputError("OBJ must be UTF-8 text") from error

    lines = text.splitlines(keepends=True)
    vertices: list[tuple[float, float, float]] = []
    vertex_line_indexes: list[int] = []
    normals: list[tuple[float, float, float]] = []
    normal_line_indexes: list[int] = []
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
        minimum = 4
        if len(tokens) < minimum:
            raise MeshAlignmentInputError(f"OBJ {tokens[0]} record must contain three coordinates")
        if tokens[0] == "v" and len(tokens) not in {4, 7, 8}:
            raise MeshAlignmentInputError("OBJ vertices must use XYZ, XYZ+RGB, or XYZ+RGBA records")
        try:
            coordinates = tuple(float(value) for value in tokens[1:4])
        except ValueError as error:
            raise MeshAlignmentInputError(f"OBJ {tokens[0]} coordinates must be numbers") from error
        if not all(math.isfinite(value) for value in coordinates):
            raise MeshAlignmentInputError(f"OBJ {tokens[0]} coordinates must be finite")
        if tokens[0] == "v":
            vertices.append(coordinates)
            vertex_line_indexes.append(index)
        else:
            if len(tokens) != 4:
                raise MeshAlignmentInputError("OBJ normal record must contain exactly three coordinates")
            normals.append(coordinates)
            normal_line_indexes.append(index)

    if not vertices:
        raise MeshAlignmentInputError("OBJ contains no vertices to align")
    return parsed_lines, vertices, vertex_line_indexes, normals, normal_line_indexes


def align_obj(data: bytes) -> AlignmentResult:
    """Center an OBJ and align distinct, full-rank principal axes to XYZ."""
    lines, vertices, vertex_indexes, normals, normal_indexes = _parse_obj(data)
    minimum = tuple(min(vertex[axis] for vertex in vertices) for axis in range(3))
    maximum = tuple(max(vertex[axis] for vertex in vertices) for axis in range(3))
    center = tuple(minimum[axis] * 0.5 + maximum[axis] * 0.5 for axis in range(3))
    try:
        mean = tuple(math.fsum(vertex[axis] / len(vertices) for vertex in vertices) for axis in range(3))
    except OverflowError as error:
        raise MeshAlignmentInputError("OBJ vertex range is too large for alignment") from error
    centered = [tuple(vertex[axis] - mean[axis] for axis in range(3)) for vertex in vertices]
    if not all(math.isfinite(value) for point in centered for value in point):
        raise MeshAlignmentInputError("OBJ vertex range is too large for alignment")
    try:
        covariance = [
            [math.fsum(vertex[row] * vertex[column] / len(vertices) for vertex in centered) for column in range(3)]
            for row in range(3)
        ]
    except (OverflowError, ValueError) as error:
        raise MeshAlignmentInputError("OBJ covariance is not finite") from error
    if not all(math.isfinite(value) for row in covariance for value in row):
        raise MeshAlignmentInputError("OBJ covariance is not finite")
    eigenvalues, eigenvectors = _symmetric_eigenvectors(covariance)
    largest = max(0.0, eigenvalues[0])
    gap_tolerance = EIGENVALUE_GAP_TOLERANCE
    rank_tolerance = RELATIVE_RANK_TOLERANCE

    rank_deficient = largest == 0.0 or eigenvalues[2] <= largest * rank_tolerance
    close_axes = any(
        (eigenvalues[index] - eigenvalues[index + 1]) / largest <= gap_tolerance
        for index in range(2)
    ) if largest > 0 else True

    if rank_deficient or close_axes:
        rotation = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
        rotation_reason = "rank_deficient_axes" if rank_deficient else "principal_eigenvalues_too_close"
    else:
        first = _canonical_sign(_normalize(eigenvectors[0]))
        second = _canonical_sign(_normalize(eigenvectors[1]))
        third = _normalize(_cross(first, second))
        # Rows map source coordinates into the right-handed principal frame.
        rotation = (first, second, third)
        rotation_reason = "principal_axes_aligned"

    identity = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
    rotation_applied = rotation != identity
    if not rotation_applied and rotation_reason == "principal_axes_aligned":
        rotation_reason = "already_aligned"

    translation = tuple(-_dot(row, center) for row in rotation)
    transform = [
        [rotation[row][0], rotation[row][1], rotation[row][2], translation[row]]
        for row in range(3)
    ] + [[0.0, 0.0, 0.0, 1.0]]

    def transform_position(value):
        return tuple(_dot(rotation[row], value) + translation[row] for row in range(3))

    def transform_direction(value):
        return tuple(_dot(rotation[row], value) for row in range(3))

    output_lines = list(lines)
    for index, vertex in zip(vertex_indexes, vertices):
        tokens, comment, ending = lines[index]
        transformed = transform_position(vertex)
        output_lines[index] = (["v", *(_format(value) for value in transformed), *tokens[4:]], comment, ending)
    for index, normal in zip(normal_indexes, normals):
        tokens, comment, ending = lines[index]
        transformed = transform_direction(normal) if rotation_applied else normal
        output_lines[index] = (["vn", *(_format(value) for value in transformed)], comment, ending)

    rendered = []
    for tokens, comment, ending in output_lines:
        content = " ".join(tokens)
        if comment:
            content = f"{content} {comment}" if content else comment
        rendered.append(content + ending)

    applied_conditions = {
        "alignmentAlgorithm": ALGORITHM_VERSION,
        "coordinateTransform": json.dumps(transform, separators=(",", ":"), allow_nan=False),
        "rotationApplied": "true" if rotation_applied else "false",
        "rotationReason": rotation_reason,
        "eigenvalueGapTolerance": str(gap_tolerance),
        "relativeRankTolerance": str(rank_tolerance),
        "pcaVertexWeighting": "equal",
        "handedness": "right",
    }
    return AlignmentResult("".join(rendered).encode("utf-8"), applied_conditions)


def _format(value: float) -> str:
    if not math.isfinite(value):
        raise MeshAlignmentInputError("alignment produced a non-finite coordinate")
    return format(value, ".17g")


class MeshAlignmentProcessor:
    """Align the OBJ in an execution workspace and publish one OBJ output."""

    def __call__(self, execution):
        if execution.processing_kind != PROCESSING_KIND:
            raise MeshAlignmentInputError("processing kind is not supported by this processor")
        reference = (execution.input_references or {}).get(MESH_INPUT_NAME)
        if not reference:
            raise MeshAlignmentInputError("mesh input reference is required")
        source = execution.workspace.input_file(reference).read_bytes()
        result = align_obj(source)
        output_reference = execution.workspace.write_output(
            OUTPUT_NAME,
            lambda stream: stream.write(result.mesh_data),
        )
        return ProcessingResult(
            output_references=(output_reference,),
            output_format_identifier="obj",
            applied_conditions=result.applied_conditions,
        )
