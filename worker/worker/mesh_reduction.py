"""Reduce triangular Wavefront OBJ meshes with conservative edge collapses."""

from __future__ import annotations

import heapq
import itertools
import json
import math
from dataclasses import dataclass

from worker.execution import Execution, ProcessingResult

PROCESSING_KIND = "polygon_reduction"
MESH_INPUT_NAME = "mesh"
TARGET_CONDITION = "targetTriangleCount"
OUTPUT_NAME = "reduced.obj"
ALGORITHM_VERSION = "safe-shortest-edge-collapse-1"


class MeshReductionInputError(ValueError):
    """The request or triangular OBJ cannot be safely reduced."""


@dataclass(frozen=True)
class MeshReductionResult:
    mesh_data: bytes
    applied_conditions: dict[str, str]


@dataclass(frozen=True)
class _Face:
    line_index: int
    vertices: tuple[int, int, int]
    suffixes: tuple[str, str, str]


def _dot(left: tuple[float, float, float], right: tuple[float, float, float]) -> float:
    return sum(a * b for a, b in zip(left, right))


def _subtract(left: tuple[float, float, float], right: tuple[float, float, float]):
    return tuple(a - b for a, b in zip(left, right))


def _cross(left: tuple[float, float, float], right: tuple[float, float, float]):
    return (
        left[1] * right[2] - left[2] * right[1],
        left[2] * right[0] - left[0] * right[2],
        left[0] * right[1] - left[1] * right[0],
    )


def _unit_normal(points: tuple[tuple[float, float, float], ...]):
    first = _subtract(points[1], points[0])
    second = _subtract(points[2], points[0])
    normal = _cross(first, second)
    length = math.hypot(*normal)
    if not math.isfinite(length) or length == 0.0:
        return None
    return tuple(value / length for value in normal)


def _triangles_intersect(
    first: tuple[tuple[float, float, float], ...],
    second: tuple[tuple[float, float, float], ...],
) -> bool:
    """Conservative separating-axis test, including coplanar in-plane axes."""
    first_edges = tuple(_subtract(first[(index + 1) % 3], first[index]) for index in range(3))
    second_edges = tuple(_subtract(second[(index + 1) % 3], second[index]) for index in range(3))
    first_normal = _cross(first_edges[0], first_edges[1])
    second_normal = _cross(second_edges[0], second_edges[1])
    axes = [first_normal, second_normal]
    axes.extend(_cross(left, right) for left in first_edges for right in second_edges)
    axes.extend(_cross(first_normal, edge) for edge in first_edges)
    axes.extend(_cross(second_normal, edge) for edge in second_edges)
    for axis in axes:
        if axis == (0.0, 0.0, 0.0):
            continue
        first_projection = tuple(_dot(point, axis) for point in first)
        second_projection = tuple(_dot(point, axis) for point in second)
        if max(first_projection) < min(second_projection) or max(second_projection) < min(first_projection):
            return False
    return True


def _format_number(value: float) -> str:
    return format(value, ".17g")


def _line_parts(line: str):
    if line.endswith("\r\n"):
        return line[:-2], "\r\n"
    if line.endswith(("\n", "\r")):
        return line[:-1], line[-1]
    return line, ""


def _resolve_obj_vertex_index(value: str, count: int) -> int:
    try:
        raw = int(value)
    except ValueError as error:
        raise MeshReductionInputError("OBJ face vertex index must be an integer") from error
    if raw == 0:
        raise MeshReductionInputError("OBJ indices are one-based and cannot be zero")
    resolved = raw - 1 if raw > 0 else count + raw
    if resolved < 0 or resolved >= count:
        raise MeshReductionInputError("OBJ face references a vertex that is not defined")
    return resolved


class _Mesh:
    def __init__(self, source: bytes):
        try:
            self.text = source.decode("utf-8-sig")
        except UnicodeDecodeError as error:
            raise MeshReductionInputError("OBJ must be UTF-8 text") from error
        self.lines = self.text.splitlines(keepends=True)
        self.vertices: list[tuple[float, float, float]] = []
        self.colors: list[tuple[float, ...] | None] = []
        self.vertex_line_indexes: list[int] = []
        self.active_vertices: set[int] = set()
        self.faces: list[_Face] = []
        self.active_faces: set[int] = set()
        self.face_by_line: dict[int, int] = {}
        self.edge_faces: dict[tuple[int, int], set[int]] = {}
        self.vertex_faces: list[set[int]] = []
        self.edge_generation: dict[tuple[int, int], int] = {}
        self.heap: list[tuple[float, int, int, int]] = []
        self.face_key_index: dict[tuple[int, int, int], set[int]] = {}
        self.spatial_grid: dict[tuple[int, int, int], set[int]] = {}
        self.face_grid_cells: dict[int, tuple[tuple[int, int, int], ...] | None] = {}
        self.large_faces: set[int] = set()
        self.spatial_minimum = (0.0, 0.0, 0.0)
        self.spatial_maximum = (0.0, 0.0, 0.0)
        self.spatial_resolution = 1
        self.rejected_constraints: set[str] = set()
        self.boundary_was_present = False
        self._parse()
        self.spatial_minimum = tuple(min(point[axis] for point in self.vertices) for axis in range(3))
        self.spatial_maximum = tuple(max(point[axis] for point in self.vertices) for axis in range(3))
        self.spatial_resolution = min(64, max(1, math.ceil(len(self.faces) ** (1.0 / 3.0))))
        self._build_topology()
        self._validate_manifold_surface()
        self._rebuild_face_indexes()
        self._seed_candidates()

    def _parse(self):
        for line_index, line in enumerate(self.lines):
            content, _ = _line_parts(line)
            geometry, marker, _comment = content.partition("#")
            tokens = geometry.split()
            if not tokens:
                continue
            record = tokens[0]
            if record == "v":
                if len(tokens) not in {4, 7, 8}:
                    raise MeshReductionInputError("OBJ vertices must use XYZ, XYZ+RGB, or XYZ+RGBA records")
                try:
                    values = tuple(float(value) for value in tokens[1:])
                except ValueError as error:
                    raise MeshReductionInputError("OBJ vertex values must be numbers") from error
                if not all(math.isfinite(value) for value in values):
                    raise MeshReductionInputError("OBJ vertex values must be finite")
                self.vertices.append(values[:3])
                self.colors.append(values[3:] or None)
                self.vertex_line_indexes.append(line_index)
                self.active_vertices.add(len(self.vertices) - 1)
            elif record == "f":
                if len(tokens) != 4:
                    raise MeshReductionInputError("polygon reduction accepts triangular OBJ faces only")
                corners = []
                for token in tokens[1:]:
                    vertex_index, separator, suffix = token.partition("/")
                    resolved = _resolve_obj_vertex_index(vertex_index, len(self.vertices))
                    corners.append((resolved, f"/{suffix}" if separator else ""))
                face_index = len(self.faces)
                self.faces.append(
                    _Face(
                        line_index,
                        tuple(item[0] for item in corners),
                        tuple(item[1] for item in corners),
                    )
                )
                self.face_by_line[line_index] = face_index
                self.active_faces.add(face_index)
            elif record in {"l", "p"}:
                raise MeshReductionInputError("OBJ line and point primitives are outside polygon reduction")

        if not self.vertices or not self.faces:
            raise MeshReductionInputError("OBJ must contain vertices and triangular faces")

    def _build_topology(self):
        self.edge_faces = {}
        self.vertex_faces = [set() for _ in self.vertices]
        for face_index in self.active_faces:
            face = self.faces[face_index]
            if len(set(face.vertices)) != 3:
                raise MeshReductionInputError("OBJ face contains repeated vertices")
            for vertex in face.vertices:
                self.vertex_faces[vertex].add(face_index)
            for left, right in zip(face.vertices, face.vertices[1:] + face.vertices[:1]):
                edge = tuple(sorted((left, right)))
                self.edge_faces.setdefault(edge, set()).add(face_index)
        self.boundary_was_present = any(len(linked) == 1 for linked in self.edge_faces.values())

    def _validate_manifold_surface(self):
        face_keys = set()
        for face_index in self.active_faces:
            face = self.faces[face_index]
            key = tuple(sorted(face.vertices))
            if key in face_keys:
                raise MeshReductionInputError("OBJ contains duplicate triangular faces")
            face_keys.add(key)
            if _unit_normal(tuple(self.vertices[index] for index in face.vertices)) is None:
                raise MeshReductionInputError("OBJ contains a degenerate or non-finite triangle")

        for edge, linked_faces in self.edge_faces.items():
            if len(linked_faces) not in {1, 2}:
                raise MeshReductionInputError("OBJ contains a non-manifold edge")
            if len(linked_faces) == 2:
                directions = [self._face_direction(face_index, edge) for face_index in linked_faces]
                if directions[0] == directions[1]:
                    raise MeshReductionInputError("OBJ face winding is inconsistent across a shared edge")

        boundary_degree: dict[int, int] = {}
        for (left, right), linked_faces in self.edge_faces.items():
            if len(linked_faces) == 1:
                boundary_degree[left] = boundary_degree.get(left, 0) + 1
                boundary_degree[right] = boundary_degree.get(right, 0) + 1

        for vertex, incident_faces in enumerate(self.vertex_faces):
            if not incident_faces:
                continue
            link_neighbors: dict[int, set[int]] = {}
            for face_index in incident_faces:
                others = [item for item in self.faces[face_index].vertices if item != vertex]
                left, right = others
                link_neighbors.setdefault(left, set()).add(right)
                link_neighbors.setdefault(right, set()).add(left)
            degrees = [len(linked) for linked in link_neighbors.values()]
            is_boundary = boundary_degree.get(vertex, 0) > 0
            expected_ends = 2 if is_boundary else 0
            if any(degree not in ({1, 2} if is_boundary else {2}) for degree in degrees):
                raise MeshReductionInputError("OBJ contains a non-manifold vertex")
            if sum(degree == 1 for degree in degrees) != expected_ends:
                raise MeshReductionInputError("OBJ vertex link is not a manifold path or cycle")
            reached = set()
            pending = [next(iter(link_neighbors))]
            while pending:
                current = pending.pop()
                if current in reached:
                    continue
                reached.add(current)
                pending.extend(link_neighbors[current] - reached)
            if reached != set(link_neighbors):
                raise MeshReductionInputError("OBJ vertex has disconnected face fans")

    def _face_direction(self, face_index: int, edge: tuple[int, int]):
        vertices = self.faces[face_index].vertices
        for left, right in zip(vertices, vertices[1:] + vertices[:1]):
            if tuple(sorted((left, right))) == edge:
                return left, right
        raise AssertionError("edge is not part of face")

    def _face_points(self, face_index: int):
        return tuple(self.vertices[vertex] for vertex in self.faces[face_index].vertices)

    def _cell_coordinate(self, value: float, axis: int):
        minimum = self.spatial_minimum[axis] * 0.5
        maximum = self.spatial_maximum[axis] * 0.5
        extent = maximum - minimum
        if extent == 0:
            return 0
        fraction = (value * 0.5 - minimum) / extent
        return min(self.spatial_resolution - 1, max(0, int(fraction * self.spatial_resolution)))

    def _cells_for_points(self, points: tuple[tuple[float, float, float], ...]):
        minimum = tuple(min(point[axis] for point in points) for axis in range(3))
        maximum = tuple(max(point[axis] for point in points) for axis in range(3))
        bounds = [
            range(self._cell_coordinate(minimum[axis], axis), self._cell_coordinate(maximum[axis], axis) + 1)
            for axis in range(3)
        ]
        if math.prod(len(axis_cells) for axis_cells in bounds) > 512:
            return None
        return tuple(itertools.product(*bounds))

    def _index_face(self, face_index: int):
        face = self.faces[face_index]
        self.face_key_index.setdefault(tuple(sorted(face.vertices)), set()).add(face_index)
        cells = self._cells_for_points(self._face_points(face_index))
        self.face_grid_cells[face_index] = cells
        if cells is None:
            self.large_faces.add(face_index)
            return
        for cell in cells:
            self.spatial_grid.setdefault(cell, set()).add(face_index)

    def _unindex_face(self, face_index: int):
        face = self.faces[face_index]
        face_key = tuple(sorted(face.vertices))
        linked = self.face_key_index.get(face_key)
        if linked is not None:
            linked.discard(face_index)
            if not linked:
                del self.face_key_index[face_key]
        cells = self.face_grid_cells.pop(face_index, None)
        if cells is None:
            self.large_faces.discard(face_index)
            return
        for cell in cells:
            linked_faces = self.spatial_grid[cell]
            linked_faces.discard(face_index)
            if not linked_faces:
                del self.spatial_grid[cell]

    def _rebuild_face_indexes(self):
        self.face_key_index = {}
        self.spatial_grid = {}
        self.face_grid_cells = {}
        self.large_faces = set()
        for face_index in self.active_faces:
            self._index_face(face_index)

    def _nearby_faces(self, points: tuple[tuple[float, float, float], ...]):
        cells = self._cells_for_points(points)
        if cells is None:
            return set(self.active_faces)
        result = set(self.large_faces)
        for cell in cells:
            result.update(self.spatial_grid.get(cell, ()))
        return result

    def _neighbors(self, vertex: int):
        return {
            right if left == vertex else left
            for left, right in self.edge_faces
            if left == vertex or right == vertex
        }

    def _is_boundary_vertex(self, vertex: int):
        return any(
            len(linked_faces) == 1 and (left == vertex or right == vertex)
            for (left, right), linked_faces in self.edge_faces.items()
        )

    def _edge_length_squared(self, edge: tuple[int, int]):
        left, right = (self.vertices[index] for index in edge)
        difference = _subtract(left, right)
        length = math.hypot(*difference)
        return length * length if math.isfinite(length) else math.inf

    def _refresh_edge(self, edge: tuple[int, int]):
        generation = self.edge_generation.get(edge, 0) + 1
        self.edge_generation[edge] = generation
        if edge in self.edge_faces and len(self.edge_faces[edge]) == 2:
            heapq.heappush(self.heap, (self._edge_length_squared(edge), edge[0], edge[1], generation))

    def _seed_candidates(self):
        for edge in self.edge_faces:
            self._refresh_edge(edge)

    def _candidate_constraint(self, edge: tuple[int, int]):
        left, right = edge
        linked_faces = self.edge_faces.get(edge, set())
        if len(linked_faces) != 2:
            return "boundary_preservation"
        if self._is_boundary_vertex(left) or self._is_boundary_vertex(right):
            return "boundary_preservation"

        common = self._neighbors(left) & self._neighbors(right)
        opposite = {
            vertex
            for face_index in linked_faces
            for vertex in self.faces[face_index].vertices
            if vertex not in edge
        }
        if common != opposite or len(opposite) != 2:
            return "non_manifold"
        # The full simplicial link condition excludes an edge between the
        # opposite vertices; otherwise collapse would leave duplicate faces.
        opposite_edge = tuple(sorted(opposite))
        if opposite_edge in self.edge_faces:
            return "duplicate_face"

        if (self.colors[left] is None) != (self.colors[right] is None):
            return "vertex_attributes_incompatible"
        if self.colors[left] is not None and len(self.colors[left]) != len(self.colors[right]):
            return "vertex_attributes_incompatible"

        midpoint = tuple(a * 0.5 + b * 0.5 for a, b in zip(self.vertices[left], self.vertices[right]))
        new_face_keys = set()
        affected_faces = self.vertex_faces[left] | self.vertex_faces[right]
        for face_index in affected_faces - linked_faces:
            face = self.faces[face_index]
            old_vertices = face.vertices
            new_vertices = tuple(left if vertex == right else vertex for vertex in old_vertices)
            if len(set(new_vertices)) != 3:
                return "non_manifold"
            old_normal = _unit_normal(tuple(self.vertices[index] for index in old_vertices))
            new_points = tuple(
                midpoint if vertex == left else self.vertices[vertex]
                for vertex in new_vertices
            )
            new_normal = _unit_normal(new_points)
            if old_normal is None or new_normal is None:
                return "degenerate_face"
            if _dot(old_normal, new_normal) <= 0.0:
                return "face_flip"
            key = tuple(sorted(new_vertices))
            if key in new_face_keys:
                return "duplicate_face"
            new_face_keys.add(key)

            new_vertex_set = set(new_vertices)
            for other_index in self._nearby_faces(new_points) - affected_faces:
                other = self.faces[other_index]
                if new_vertex_set.intersection(other.vertices):
                    continue
                other_points = tuple(self.vertices[vertex] for vertex in other.vertices)
                if _triangles_intersect(new_points, other_points):
                    return "self_intersection"

        for face_key in new_face_keys:
            if any(index not in affected_faces for index in self.face_key_index.get(face_key, ())):
                return "duplicate_face"
        return None

    def _collapse(self, edge: tuple[int, int]):
        left, right = edge
        removed_faces = set(self.edge_faces[edge])
        affected_faces = self.vertex_faces[left] | self.vertex_faces[right]
        for face_index in affected_faces:
            self._unindex_face(face_index)
        changed_edges = {
            tuple(sorted((a, b)))
            for face_index in affected_faces
            for a, b in zip(self.faces[face_index].vertices, self.faces[face_index].vertices[1:] + self.faces[face_index].vertices[:1])
        }
        for candidate in changed_edges:
            self.edge_faces[candidate].difference_update(affected_faces)
            if not self.edge_faces[candidate]:
                del self.edge_faces[candidate]

        midpoint = tuple(a * 0.5 + b * 0.5 for a, b in zip(self.vertices[left], self.vertices[right]))
        self.vertices[left] = midpoint
        if self.colors[left] is not None:
            self.colors[left] = tuple(a * 0.5 + b * 0.5 for a, b in zip(self.colors[left], self.colors[right]))
        self.active_vertices.remove(right)
        self.vertex_faces[right].clear()

        for face_index in affected_faces:
            face = self.faces[face_index]
            if face_index in removed_faces:
                self.active_faces.remove(face_index)
                for vertex in face.vertices:
                    self.vertex_faces[vertex].discard(face_index)
                continue
            new_vertices = tuple(left if vertex == right else vertex for vertex in face.vertices)
            self.vertex_faces[right].discard(face_index)
            self.vertex_faces[left].add(face_index)
            self.faces[face_index] = _Face(face.line_index, new_vertices, face.suffixes)

        for face_index in affected_faces - removed_faces:
            self._index_face(face_index)
            for a, b in zip(self.faces[face_index].vertices, self.faces[face_index].vertices[1:] + self.faces[face_index].vertices[:1]):
                self.edge_faces.setdefault(tuple(sorted((a, b))), set()).add(face_index)
        for candidate in changed_edges | {
            tuple(sorted((a, b)))
            for face_index in affected_faces - removed_faces
            for a, b in zip(self.faces[face_index].vertices, self.faces[face_index].vertices[1:] + self.faces[face_index].vertices[:1])
        }:
            self._refresh_edge(candidate)

    def reduce(self, target: int):
        before = len(self.active_faces)
        if before <= target:
            return before, "input_at_or_below_target", []

        while len(self.active_faces) > target:
            candidate = None
            while self.heap:
                _length, left, right, generation = heapq.heappop(self.heap)
                edge = (left, right)
                if self.edge_generation.get(edge) != generation or edge not in self.edge_faces:
                    continue
                if not math.isfinite(self._edge_length_squared(edge)):
                    self.rejected_constraints.add("non_finite_edge_length")
                    continue
                constraint = self._candidate_constraint(edge)
                if constraint is not None:
                    self.rejected_constraints.add(constraint)
                    continue
                candidate = edge
                break
            if candidate is None:
                if self.boundary_was_present:
                    self.rejected_constraints.add("boundary_preservation")
                self._build_topology()
                self._validate_manifold_surface()
                self._rebuild_face_indexes()
                return len(self.active_faces), "candidate_exhausted", sorted(self.rejected_constraints)
            self._collapse(candidate)

        self._build_topology()
        self._validate_manifold_surface()
        self._rebuild_face_indexes()
        return len(self.active_faces), "target_reached", []

    def to_obj(self):
        vertex_indexes = {old: new for new, old in enumerate(sorted(self.active_vertices), start=1)}
        vertex_by_line = {line: vertex for vertex, line in enumerate(self.vertex_line_indexes)}
        output = []
        for line_index, line in enumerate(self.lines):
            content, ending = _line_parts(line)
            geometry, marker, comment = content.partition("#")
            tokens = geometry.split()
            if tokens and tokens[0] == "v":
                vertex_index = vertex_by_line[line_index]
                if vertex_index not in self.active_vertices:
                    continue
                values = [_format_number(value) for value in self.vertices[vertex_index]]
                color = self.colors[vertex_index]
                if color is not None:
                    values.extend(_format_number(value) for value in color)
                replacement = "v " + " ".join(values)
                if marker:
                    replacement += " #" + comment
                output.append(replacement + ending)
            elif line_index in self.face_by_line:
                face_index = self.face_by_line[line_index]
                if face_index not in self.active_faces:
                    continue
                face = self.faces[face_index]
                corners = [str(vertex_indexes[vertex]) + suffix for vertex, suffix in zip(face.vertices, face.suffixes)]
                replacement = "f " + " ".join(corners)
                if marker:
                    replacement += " #" + comment
                output.append(replacement + ending)
            else:
                output.append(line)
        return "".join(output).encode("utf-8")


def reduce_obj(data: bytes, operation_conditions: dict[str, str]) -> MeshReductionResult:
    if not isinstance(operation_conditions, dict) or set(operation_conditions) != {TARGET_CONDITION}:
        raise MeshReductionInputError("polygon reduction requires only targetTriangleCount")
    raw_target = operation_conditions[TARGET_CONDITION]
    if not isinstance(raw_target, str) or not raw_target.isascii() or not raw_target.isdecimal():
        raise MeshReductionInputError("targetTriangleCount must be a positive integer")
    target = int(raw_target)
    if target < 1:
        raise MeshReductionInputError("targetTriangleCount must be a positive integer")

    mesh = _Mesh(data)
    before = len(mesh.active_faces)
    actual, stop_reason, stop_constraints = mesh.reduce(target)
    if actual > before:
        raise MeshReductionInputError("polygon reduction increased the triangle count")
    shortfall = max(0, actual - target)
    conditions = {
        "algorithmVersion": ALGORITHM_VERSION,
        "targetTriangleCount": str(target),
        "triangleCountBefore": str(before),
        "triangleCountAfter": str(actual),
        "triangleCountShortfall": str(shortfall),
        "stopReason": stop_reason,
        "stopConstraints": json.dumps(stop_constraints, separators=(",", ":")),
    }
    return MeshReductionResult(mesh.to_obj(), conditions)


class MeshReductionProcessor:
    def __call__(self, execution: Execution) -> ProcessingResult:
        if execution.processing_kind != PROCESSING_KIND:
            raise ValueError("processing kind is not polygon_reduction")
        if set(execution.input_references or {}) != {MESH_INPUT_NAME}:
            raise MeshReductionInputError("polygon reduction requires one mesh input")
        reduced = reduce_obj(
            execution.workspace.input_file(execution.input_references[MESH_INPUT_NAME]).read_bytes(),
            dict(execution.operation_conditions or {}),
        )
        reference = execution.workspace.write_output(
            OUTPUT_NAME, lambda stream: stream.write(reduced.mesh_data)
        )
        return ProcessingResult((reference,), "obj", reduced.applied_conditions)
