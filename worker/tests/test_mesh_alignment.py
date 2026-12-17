import json
import math
import tempfile
import time
import unittest
from pathlib import Path

from worker.execution import Execution, ExecutionRegistry, ExecutionStatus, ProcessingResult
from worker.mesh_alignment import (
    EIGENVALUE_GAP_TOLERANCE,
    RELATIVE_RANK_TOLERANCE,
    MeshAlignmentInputError,
    MeshAlignmentProcessor,
    _canonical_sign,
    align_obj,
)


def cuboid(half_extents, center=(0.0, 0.0, 0.0), rotation=None, *, normal=None, colors=False):
    if rotation is None:
        rotation = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
    lines = ["# alignment fixture"]
    for x in (-half_extents[0], half_extents[0]):
        for y in (-half_extents[1], half_extents[1]):
            for z in (-half_extents[2], half_extents[2]):
                local = (x, y, z)
                point = tuple(
                    center[row] + sum(rotation[row][column] * local[column] for column in range(3))
                    for row in range(3)
                )
                suffix = " 0.1 0.2 0.3" if colors else ""
                lines.append("v " + " ".join(format(value, ".12g") for value in point) + suffix)
    if normal is not None:
        lines.append("vn " + " ".join(format(value, ".12g") for value in normal))
    lines.append("f 1 2 3")
    return ("\n".join(lines) + "\n").encode("utf-8")


def records(data, name):
    prefix = f"{name} "
    return [line.split() for line in data.decode("utf-8").splitlines() if line.startswith(prefix)]


def determinant(matrix):
    return (
        matrix[0][0] * (matrix[1][1] * matrix[2][2] - matrix[1][2] * matrix[2][1])
        - matrix[0][1] * (matrix[1][0] * matrix[2][2] - matrix[1][2] * matrix[2][0])
        + matrix[0][2] * (matrix[1][0] * matrix[2][1] - matrix[1][1] * matrix[2][0])
    )


class MeshAlignmentTest(unittest.TestCase):
    def test_rotated_asymmetric_mesh_is_centered_and_principal_axes_are_aligned(self):
        angle = 0.47
        rotation = (
            (math.cos(angle), -math.sin(angle), 0),
            (math.sin(angle), math.cos(angle), 0),
            (0, 0, 1),
        )
        result = align_obj(cuboid((3, 2, 1), center=(10, -5, 7), rotation=rotation, colors=True))
        vertices = [tuple(float(value) for value in row[1:4]) for row in records(result.mesh_data, "v")]
        self.assertEqual(len(vertices), 8)
        self.assertTrue(all(abs(sum(point[axis] for point in vertices) / len(vertices)) < 1e-10 for axis in range(3)))

        covariance = [
            [sum(point[row] * point[column] for point in vertices) / len(vertices) for column in range(3)]
            for row in range(3)
        ]
        self.assertGreater(covariance[0][0], covariance[1][1])
        self.assertGreater(covariance[1][1], covariance[2][2])
        self.assertTrue(all(abs(covariance[row][column]) < 1e-10 for row in range(3) for column in range(3) if row != column))
        self.assertEqual(result.applied_conditions["rotationApplied"], "true")
        self.assertEqual(result.applied_conditions["rotationReason"], "principal_axes_aligned")
        self.assertEqual(result.applied_conditions["handedness"], "right")
        self.assertIn("0.1 0.2 0.3", result.mesh_data.decode("utf-8"))
        self.assertIn("f 1 2 3", result.mesh_data.decode("utf-8"))
        self.assertEqual(records(result.mesh_data, "vn"), [])

    def test_equal_magnitude_sign_tie_uses_x_before_y_and_z(self):
        self.assertEqual(_canonical_sign((-0.5, 0.5, 0.0)), (0.5, -0.5, -0.0))

    def test_first_two_signs_are_canonical_and_third_axis_preserves_right_handedness(self):
        result = align_obj(cuboid((2, 3, 1), normal=(0, 0, 1)))
        transform = json.loads(result.applied_conditions["coordinateTransform"])
        rotation = [row[:3] for row in transform[:3]]

        self.assertAlmostEqual(determinant(rotation), 1.0, places=12)
        # PC1 is +Y and PC2 is +X, so their cross product is -Z. Keeping
        # handedness takes priority over forcing PC3's dominant component positive.
        self.assertGreater(rotation[0][1], 0)
        self.assertGreater(rotation[1][0], 0)
        self.assertLess(rotation[2][2], 0)
        self.assertEqual(records(result.mesh_data, "vn"), [["vn", "0", "0", "-1"]])

    def test_symmetric_mesh_keeps_its_orientation_and_only_moves_bbox_center(self):
        result = align_obj(cuboid((1, 1, 1), center=(4, 5, 6), colors=True))
        transform = json.loads(result.applied_conditions["coordinateTransform"])
        self.assertEqual(result.applied_conditions["rotationApplied"], "false")
        self.assertEqual(result.applied_conditions["rotationReason"], "principal_eigenvalues_too_close")
        self.assertEqual([row[:3] for row in transform[:3]], [[1, 0, 0], [0, 1, 0], [0, 0, 1]])
        self.assertEqual([row[3] for row in transform[:3]], [-4, -5, -6])
        vertices = [tuple(float(value) for value in row[1:4]) for row in records(result.mesh_data, "v")]
        self.assertEqual(tuple(round(sum(point[axis] for point in vertices) / len(vertices), 10) for axis in range(3)), (0, 0, 0))

    def test_planar_mesh_uses_center_only_for_rank_deficient_axes(self):
        result = align_obj(cuboid((3, 2, 0), center=(2, 3, 4)))
        transform = json.loads(result.applied_conditions["coordinateTransform"])
        self.assertEqual(result.applied_conditions["rotationApplied"], "false")
        self.assertEqual(result.applied_conditions["rotationReason"], "rank_deficient_axes")
        self.assertEqual([row[3] for row in transform[:3]], [-2, -3, -4])
        self.assertEqual(result.applied_conditions["eigenvalueGapTolerance"], str(EIGENVALUE_GAP_TOLERANCE))
        self.assertEqual(result.applied_conditions["relativeRankTolerance"], str(RELATIVE_RANK_TOLERANCE))

    def test_empty_or_malformed_vertex_input_fails_before_output(self):
        for mesh in (b"# no vertices\nf 1 2 3\n", b"v 1 nan 3\n", b"v 1 2 3 1\n"):
            with self.subTest(mesh=mesh), self.assertRaises(MeshAlignmentInputError):
                align_obj(mesh)

    def test_processor_publishes_obj_and_transform_metadata_in_execution_workspace(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory) / "workspaces" / "align-1"
            (workspace / "inputs").mkdir(parents=True)
            (workspace / "outputs").mkdir()
            (workspace / "inputs" / "source.obj").write_bytes(cuboid((3, 2, 1)))
            execution = Execution(
                "align-1",
                processing_kind="alignment",
                input_references={"mesh": "inputs/source.obj"},
                workspace_directory=str(workspace),
            )

            result = MeshAlignmentProcessor()(execution)

            self.assertIsInstance(result, ProcessingResult)
            self.assertEqual(result.output_references, ("outputs/aligned.obj",))
            self.assertEqual(result.output_format_identifier, "obj")
            self.assertIn("coordinateTransform", result.applied_conditions)
            self.assertTrue((workspace / "outputs" / "aligned.obj").is_file())

    def test_processor_does_not_publish_output_for_a_mesh_without_vertices(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory) / "workspaces" / "align-empty"
            (workspace / "inputs").mkdir(parents=True)
            (workspace / "outputs").mkdir()
            (workspace / "inputs" / "empty.obj").write_bytes(b"# empty")
            execution = Execution(
                "align-empty",
                processing_kind="alignment",
                input_references={"mesh": "inputs/empty.obj"},
                workspace_directory=str(workspace),
            )

            with self.assertRaises(MeshAlignmentInputError):
                MeshAlignmentProcessor()(execution)
            self.assertEqual(list((workspace / "outputs").iterdir()), [])

    def test_registry_keeps_transform_metadata_with_successful_output(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory) / "workspaces" / "align-2"
            (workspace / "inputs").mkdir(parents=True)
            (workspace / "outputs").mkdir()
            (workspace / "inputs" / "source.obj").write_bytes(cuboid((3, 2, 1)))
            registry = ExecutionRegistry(MeshAlignmentProcessor())
            execution = Execution(
                "align-2",
                processing_kind="alignment",
                input_references={"mesh": "inputs/source.obj"},
                workspace_directory=str(workspace),
            )
            registry.submit(execution)
            deadline = time.monotonic() + 1
            snapshot = registry.query(execution.execution_id)
            while snapshot is not None and snapshot.status == ExecutionStatus.RUNNING and time.monotonic() < deadline:
                snapshot = registry.query(execution.execution_id)
                time.sleep(0.005)

            self.assertIsNotNone(snapshot)
            self.assertEqual(snapshot.status, ExecutionStatus.SUCCEEDED)
            self.assertEqual(snapshot.output_format_identifier, "obj")
            self.assertEqual(snapshot.output_references, ("outputs/aligned.obj",))
            self.assertIn("coordinateTransform", snapshot.applied_conditions)


if __name__ == "__main__":
    unittest.main()
