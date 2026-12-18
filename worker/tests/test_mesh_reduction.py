import json
import tempfile
import time
import unittest
from pathlib import Path

from worker.execution import Execution, ExecutionRegistry, ExecutionStatus, ProcessingResult
from worker.mesh_reduction import (
    MeshReductionInputError,
    MeshReductionProcessor,
    reduce_obj,
)


def icosahedron_obj() -> bytes:
    vertices = [
        (-1, 1.61803398875, 0), (1, 1.61803398875, 0),
        (-1, -1.61803398875, 0), (1, -1.61803398875, 0),
        (0, -1, 1.61803398875), (0, 1, 1.61803398875),
        (0, -1, -1.61803398875), (0, 1, -1.61803398875),
        (1.61803398875, 0, -1), (1.61803398875, 0, 1),
        (-1.61803398875, 0, -1), (-1.61803398875, 0, 1),
    ]
    faces = [
        (1, 12, 6), (1, 6, 2), (1, 2, 8), (1, 8, 11), (1, 11, 12),
        (2, 6, 10), (6, 12, 5), (12, 11, 3), (11, 8, 7), (8, 2, 9),
        (4, 10, 5), (4, 5, 3), (4, 3, 7), (4, 7, 9), (4, 9, 10),
        (5, 10, 6), (3, 5, 12), (7, 3, 11), (9, 7, 8), (10, 9, 2),
    ]
    lines = ["# icosahedron", *(f"v {x} {y} {z}" for x, y, z in vertices),
             *("f " + " ".join(map(str, face)) for face in faces)]
    return ("\n".join(lines) + "\n").encode("utf-8")


def open_grid_obj(size=5) -> bytes:
    lines = ["# open plane with interior vertices"]
    for y in range(size):
        for x in range(size):
            z = 0.05 * ((x * 7 + y * 11) % 3)
            lines.append(f"v {x} {y} {z}")
    for y in range(size - 1):
        for x in range(size - 1):
            lower_left = y * size + x + 1
            lower_right = lower_left + 1
            upper_left = lower_left + size
            upper_right = upper_left + 1
            lines.append(f"f {lower_left} {lower_right} {upper_right}")
            lines.append(f"f {lower_left} {upper_right} {upper_left}")
    return ("\n".join(lines) + "\n").encode("utf-8")


def mesh_records(data: bytes):
    vertices = []
    faces = []
    for line in data.decode("utf-8").splitlines():
        tokens = line.split()
        if tokens and tokens[0] == "v":
            vertices.append(tuple(float(value) for value in tokens[1:4]))
        elif tokens and tokens[0] == "f":
            faces.append(tuple(int(corner.split("/")[0]) - 1 for corner in tokens[1:]))
    return vertices, faces


def topology(vertices, faces):
    edge_faces = {}
    vertex_faces = [set() for _ in vertices]
    for face_index, face in enumerate(faces):
        for vertex in face:
            vertex_faces[vertex].add(face_index)
        for left, right in zip(face, face[1:] + face[:1]):
            edge = tuple(sorted((left, right)))
            edge_faces.setdefault(edge, []).append(face_index)
    adjacency = [set() for _ in vertices]
    for left, right in edge_faces:
        adjacency[left].add(right)
        adjacency[right].add(left)
    components = 0
    unseen = {vertex for vertex, linked in enumerate(adjacency) if linked}
    while unseen:
        components += 1
        pending = [unseen.pop()]
        while pending:
            current = pending.pop()
            reached = adjacency[current] & unseen
            unseen.difference_update(reached)
            pending.extend(reached)
    boundary_edges = {edge for edge, linked_faces in edge_faces.items() if len(linked_faces) == 1}
    return edge_faces, vertex_faces, components, boundary_edges


def boundary_geometry(vertices, boundary_edges):
    return {
        tuple(sorted((vertices[left], vertices[right])))
        for left, right in boundary_edges
    }


def assert_manifold_and_oriented(test_case, vertices, faces):
    edge_faces, vertex_faces, _, _ = topology(vertices, faces)
    test_case.assertTrue(all(len(linked) <= 2 for linked in edge_faces.values()))
    test_case.assertEqual(len({tuple(sorted(face)) for face in faces}), len(faces))
    for face in faces:
        test_case.assertEqual(len(face), 3)
        test_case.assertEqual(len(set(face)), 3)
        a, b, c = (vertices[index] for index in face)
        normal = cross(subtract(b, a), subtract(c, a))
        test_case.assertGreater(dot(normal, normal), 0.0)
    for edge, linked_faces in edge_faces.items():
        if len(linked_faces) == 2:
            edge_directions = [
                pair for pair in zip(
                    faces[linked_faces[0]], faces[linked_faces[0]][1:] + faces[linked_faces[0]][:1]
                ) if tuple(sorted(pair)) == edge
            ] + [
                pair for pair in zip(
                    faces[linked_faces[1]], faces[linked_faces[1]][1:] + faces[linked_faces[1]][:1]
                ) if tuple(sorted(pair)) == edge
            ]
            test_case.assertEqual(edge_directions[0], edge_directions[1][::-1])
    for vertex, incident in enumerate(vertex_faces):
        if incident:
            test_case.assertTrue(incident)


def subtract(left, right):
    return tuple(a - b for a, b in zip(left, right))


def cross(left, right):
    return (
        left[1] * right[2] - left[2] * right[1],
        left[2] * right[0] - left[0] * right[2],
        left[0] * right[1] - left[1] * right[0],
    )


def dot(left, right):
    return sum(a * b for a, b in zip(left, right))


class MeshReductionTest(unittest.TestCase):
    def test_reduces_a_closed_mesh_without_changing_component_or_creating_breakage(self):
        source = icosahedron_obj()
        before_vertices, before_faces = mesh_records(source)
        _, _, before_components, before_boundary = topology(before_vertices, before_faces)

        result = reduce_obj(source, {"targetTriangleCount": "12"})

        after_vertices, after_faces = mesh_records(result.mesh_data)
        _, _, after_components, after_boundary = topology(after_vertices, after_faces)
        self.assertLess(len(after_faces), len(before_faces))
        self.assertLessEqual(len(after_faces), 12)
        self.assertEqual(before_components, after_components)
        self.assertEqual(before_boundary, after_boundary)
        assert_manifold_and_oriented(self, after_vertices, after_faces)
        self.assertEqual(result.applied_conditions["triangleCountBefore"], "20")
        self.assertEqual(result.applied_conditions["targetTriangleCount"], "12")
        self.assertEqual(result.applied_conditions["triangleCountAfter"], str(len(after_faces)))
        self.assertEqual(result.applied_conditions["triangleCountShortfall"], "0")
        self.assertEqual(result.applied_conditions["stopReason"], "target_reached")
        self.assertEqual(json.loads(result.applied_conditions["stopConstraints"]), [])
        self.assertNotEqual(result.mesh_data, source)

    def test_preserves_opening_boundary_while_safely_collapsing_interior_edges(self):
        source = open_grid_obj()
        before_vertices, before_faces = mesh_records(source)
        _, _, before_components, before_boundary = topology(before_vertices, before_faces)

        result = reduce_obj(source, {"targetTriangleCount": "12"})

        after_vertices, after_faces = mesh_records(result.mesh_data)
        _, _, after_components, after_boundary = topology(after_vertices, after_faces)
        self.assertLess(len(after_faces), len(before_faces))
        self.assertEqual(before_components, after_components)
        self.assertEqual(boundary_geometry(before_vertices, before_boundary),
                         boundary_geometry(after_vertices, after_boundary))
        assert_manifold_and_oriented(self, after_vertices, after_faces)

    def test_preserves_disconnected_components(self):
        source_lines = icosahedron_obj().decode("utf-8").splitlines()
        vertices = [line for line in source_lines if line.startswith("v ")]
        faces = [line for line in source_lines if line.startswith("f ")]
        second_vertices = [
            "v " + " ".join(str(float(value) + (10.0 if axis == 0 else 0.0))
                             for axis, value in enumerate(line.split()[1:4]))
            for line in vertices
        ]
        second_faces = [
            "f " + " ".join(str(int(reference) + len(vertices)) for reference in line.split()[1:])
            for line in faces
        ]
        source = ("\n".join([*vertices, *faces, *second_vertices, *second_faces]) + "\n").encode("utf-8")
        before_vertices, before_faces = mesh_records(source)
        _, _, before_components, _ = topology(before_vertices, before_faces)

        result = reduce_obj(source, {"targetTriangleCount": "24"})

        after_vertices, after_faces = mesh_records(result.mesh_data)
        _, _, after_components, _ = topology(after_vertices, after_faces)
        self.assertEqual(before_components, 2)
        self.assertEqual(after_components, 2)

    def test_target_shortfall_is_a_successful_partial_result_with_machine_readable_reason(self):
        result = reduce_obj(icosahedron_obj(), {"targetTriangleCount": "7"})
        _, faces = mesh_records(result.mesh_data)

        self.assertGreater(len(faces), 7)
        self.assertEqual(result.applied_conditions["triangleCountShortfall"], str(len(faces) - 7))
        self.assertEqual(result.applied_conditions["stopReason"], "candidate_exhausted")

    def test_target_above_input_is_a_noop_result_with_zero_shortfall(self):
        result = reduce_obj(icosahedron_obj(), {"targetTriangleCount": "30"})
        self.assertEqual(result.applied_conditions["triangleCountBefore"], "20")
        self.assertEqual(result.applied_conditions["triangleCountAfter"], "20")
        self.assertEqual(result.applied_conditions["triangleCountShortfall"], "0")
        self.assertEqual(result.applied_conditions["stopReason"], "input_at_or_below_target")

    def test_target_larger_than_signed_32_bit_remains_a_valid_noop(self):
        target = "999999999999999999999999999999999999"

        result = reduce_obj(icosahedron_obj(), {"targetTriangleCount": target})

        self.assertEqual(result.applied_conditions["targetTriangleCount"], target)
        self.assertEqual(result.applied_conditions["triangleCountAfter"], "20")
        self.assertEqual(result.applied_conditions["triangleCountShortfall"], "0")
        self.assertEqual(result.applied_conditions["stopReason"], "input_at_or_below_target")

    def test_preserves_obj_texture_and_normal_references_while_reindexing_vertices(self):
        lines = icosahedron_obj().decode("utf-8").splitlines()
        first_face = next(index for index, line in enumerate(lines) if line.startswith("f "))
        lines[first_face:first_face] = ["vt 0.25 0.75", "vn 0 0 1"]
        for index in range(first_face + 2, len(lines)):
            if lines[index].startswith("f "):
                _, *corners = lines[index].split()
                lines[index] = "f " + " ".join(f"{corner}/1/1" for corner in corners)

        result = reduce_obj(("\n".join(lines) + "\n").encode("utf-8"), {"targetTriangleCount": "12"})
        rendered = result.mesh_data.decode("utf-8")

        self.assertIn("vt 0.25 0.75", rendered)
        self.assertIn("vn 0 0 1", rendered)
        self.assertTrue(all(
            corner.endswith("/1/1")
            for line in rendered.splitlines()
            if line.startswith("f ")
            for corner in line.split()[1:]
        ))

    def test_invalid_requests_and_non_triangular_or_malformed_meshes_fail(self):
        for conditions in (
            {},
            {"targetTriangleCount": "0"},
            {"targetTriangleCount": "-2"},
            {"targetTriangleCount": "1.5"},
            {"targetTriangleCount": "3", "other": "value"},
        ):
            with self.subTest(conditions=conditions), self.assertRaises(MeshReductionInputError):
                reduce_obj(icosahedron_obj(), conditions)

        for source in (b"# empty\n", b"v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3 1\n", b"v nan 0 0\nf 1 1 1\n"):
            with self.subTest(source=source), self.assertRaises(MeshReductionInputError):
                reduce_obj(source, {"targetTriangleCount": "1"})

    def test_processor_publishes_obj_and_counts_in_the_execution_workspace(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory) / "workspaces" / "reduce-1"
            (workspace / "inputs").mkdir(parents=True)
            (workspace / "outputs").mkdir()
            (workspace / "inputs" / "mesh.obj").write_bytes(icosahedron_obj())
            execution = Execution(
                "reduce-1",
                processing_kind="polygon_reduction",
                input_references={"mesh": "inputs/mesh.obj"},
                operation_conditions={"targetTriangleCount": "12"},
                workspace_directory=str(workspace),
            )

            result = MeshReductionProcessor()(execution)

            self.assertIsInstance(result, ProcessingResult)
            self.assertEqual(result.output_references, ("outputs/reduced.obj",))
            self.assertEqual(result.output_format_identifier, "obj")
            self.assertIn("triangleCountBefore", result.applied_conditions)
            self.assertIn("triangleCountAfter", result.applied_conditions)
            self.assertIn("triangleCountShortfall", result.applied_conditions)
            self.assertTrue((workspace / "outputs" / "reduced.obj").is_file())

    def test_failed_reduction_does_not_publish_a_success_output(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory) / "workspaces" / "reduce-fail"
            (workspace / "inputs").mkdir(parents=True)
            (workspace / "outputs").mkdir()
            (workspace / "inputs" / "mesh.obj").write_bytes(b"# no mesh\n")
            execution = Execution(
                "reduce-fail",
                processing_kind="polygon_reduction",
                input_references={"mesh": "inputs/mesh.obj"},
                operation_conditions={"targetTriangleCount": "12"},
                workspace_directory=str(workspace),
            )

            with self.assertRaises(MeshReductionInputError):
                MeshReductionProcessor()(execution)

            self.assertEqual(list((workspace / "outputs").iterdir()), [])

    def test_processing_handler_dispatches_polygon_reduction(self):
        from worker.processing import ProcessingHandler

        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory) / "workspaces" / "reduce-handler"
            (workspace / "inputs").mkdir(parents=True)
            (workspace / "outputs").mkdir()
            (workspace / "inputs" / "mesh.obj").write_bytes(icosahedron_obj())
            execution = Execution(
                "reduce-handler",
                processing_kind="polygon_reduction",
                input_references={"mesh": "inputs/mesh.obj"},
                operation_conditions={"targetTriangleCount": "12"},
                workspace_directory=str(workspace),
            )

            result = ProcessingHandler()(execution)

            self.assertIsInstance(result, ProcessingResult)
            self.assertEqual(result.applied_conditions["triangleCountAfter"], "12")
            self.assertTrue((workspace / "outputs" / "reduced.obj").is_file())

    def test_registry_keeps_reduction_counts_with_the_successful_output(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory) / "workspaces" / "reduce-2"
            (workspace / "inputs").mkdir(parents=True)
            (workspace / "outputs").mkdir()
            (workspace / "inputs" / "mesh.obj").write_bytes(icosahedron_obj())
            registry = ExecutionRegistry(MeshReductionProcessor())
            execution = Execution(
                "reduce-2",
                processing_kind="polygon_reduction",
                input_references={"mesh": "inputs/mesh.obj"},
                operation_conditions={"targetTriangleCount": "12"},
                workspace_directory=str(workspace),
            )

            registry.submit(execution)
            deadline = time.monotonic() + 2
            snapshot = registry.query(execution.execution_id)
            while snapshot is not None and snapshot.status == ExecutionStatus.RUNNING and time.monotonic() < deadline:
                time.sleep(0.005)
                snapshot = registry.query(execution.execution_id)

            self.assertIsNotNone(snapshot)
            self.assertEqual(snapshot.status, ExecutionStatus.SUCCEEDED)
            self.assertEqual(snapshot.output_format_identifier, "obj")
            self.assertEqual(snapshot.applied_conditions["triangleCountBefore"], "20")
            self.assertEqual(snapshot.applied_conditions["triangleCountAfter"], "12")


if __name__ == "__main__":
    unittest.main()
