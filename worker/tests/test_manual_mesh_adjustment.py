import json
import tempfile
import unittest
from pathlib import Path

from worker.execution import Execution, ProcessingResult
from worker.manual_mesh_adjustment import (
    ManualMeshAdjustmentInputError,
    ManualMeshAdjustmentProcessor,
    adjust_obj,
)


def triangle_obj() -> bytes:
    return (
        "# manual adjustment fixture\n"
        "v 1 0 0 0.1 0.2 0.3\n"
        "v 3 1 0 0.4 0.5 0.6\n"
        "v 2 2 1 0.7 0.8 0.9\n"
        "vn 1 -2 3\n"
        "f 1//1 2//1 3//1\n"
    ).encode("utf-8")


def records(data: bytes, prefix: str) -> list[list[str]]:
    return [line.split() for line in data.decode("utf-8").splitlines() if line.startswith(prefix + " ")]


def cross(left, right):
    return (
        left[1] * right[2] - left[2] * right[1],
        left[2] * right[0] - left[0] * right[2],
        left[0] * right[1] - left[1] * right[0],
    )


class ManualMeshAdjustmentTest(unittest.TestCase):
    def test_ninety_degree_rotation_transforms_positions_and_existing_normals(self):
        result = adjust_obj(triangle_obj(), {"adjustment": "rotate", "axis": "z", "angleDegrees": "90"})

        vertices = records(result.mesh_data, "v")
        self.assertEqual(vertices[0][1:4], ["3", "0", "0"])
        self.assertEqual(vertices[0][4:], ["0.1", "0.2", "0.3"])
        self.assertEqual(records(result.mesh_data, "vn"), [["vn", "2", "1", "3"]])
        self.assertEqual(records(result.mesh_data, "f"), [["f", "1//1", "2//1", "3//1"]])
        self.assertEqual(result.applied_conditions["manualAdjustment"], "rotate")
        self.assertEqual(result.applied_conditions["rotationAxis"], "z")
        self.assertEqual(result.applied_conditions["rotationDegrees"], "90")
        self.assertEqual(result.applied_conditions["normalTransform"], "rotation_z")
        matrix = json.loads(result.applied_conditions["coordinateTransform"])
        self.assertEqual(matrix[0][:3], [0.0, -1.0, 0.0])

    def test_fine_adjustment_accepts_a_finite_fractional_angle(self):
        result = adjust_obj(triangle_obj(), {"adjustment": "rotate", "axis": "y", "angleDegrees": "12.5"})
        original = records(triangle_obj(), "v")[0]
        adjusted = records(result.mesh_data, "v")[0]

        self.assertEqual(result.applied_conditions["rotationDegrees"], "12.5")
        self.assertNotEqual(adjusted[1:4], original[1:4])
        self.assertEqual(len(adjusted), len(original))

    def test_left_right_mirror_reverses_face_winding_and_keeps_face_normal_consistent(self):
        result = adjust_obj(triangle_obj(), {"adjustment": "mirror_left_right"})
        vertices = [tuple(float(value) for value in row[1:4]) for row in records(result.mesh_data, "v")]
        face = records(result.mesh_data, "f")[0][1:]
        face_indexes = [int(reference.split("/")[0]) - 1 for reference in face]
        edge_one = tuple(vertices[face_indexes[1]][axis] - vertices[face_indexes[0]][axis] for axis in range(3))
        edge_two = tuple(vertices[face_indexes[2]][axis] - vertices[face_indexes[0]][axis] for axis in range(3))
        geometric_normal = cross(edge_one, edge_two)
        stored_normal = tuple(float(value) for value in records(result.mesh_data, "vn")[0][1:4])

        self.assertEqual(face, ["3//1", "2//1", "1//1"])
        self.assertEqual(records(result.mesh_data, "vn"), [["vn", "-1", "-2", "3"]])
        self.assertGreater(sum(a * b for a, b in zip(geometric_normal, stored_normal)), 0)
        self.assertEqual(result.applied_conditions["mirrorAxis"], "x")
        self.assertEqual(result.applied_conditions["faceWindingReversed"], "true")
        self.assertEqual(result.applied_conditions["normalTransform"], "reflection_x")

    def test_processor_publishes_obj_and_transform_metadata_in_execution_workspace(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory) / "workspaces" / "manual-1"
            (workspace / "inputs").mkdir(parents=True)
            (workspace / "outputs").mkdir()
            (workspace / "inputs" / "mesh.obj").write_bytes(triangle_obj())
            execution = Execution(
                "manual-1",
                processing_kind="manual_adjustment",
                input_references={"mesh": "inputs/mesh.obj"},
                operation_conditions={"adjustment": "mirror_left_right"},
                workspace_directory=str(workspace),
            )

            result = ManualMeshAdjustmentProcessor()(execution)

            self.assertIsInstance(result, ProcessingResult)
            self.assertEqual(result.output_references, ("outputs/manually-adjusted.obj",))
            self.assertEqual(result.output_format_identifier, "obj")
            self.assertEqual(result.applied_conditions["manualAdjustment"], "mirror_left_right")
            self.assertTrue((workspace / "outputs" / "manually-adjusted.obj").is_file())

    def test_invalid_request_or_mesh_fails_without_publishing_an_output(self):
        for conditions in (
            {"adjustment": "rotate", "axis": "x", "angleDegrees": "nan"},
            {"adjustment": "rotate", "axis": "q", "angleDegrees": "15"},
            {"adjustment": "mirror_left_right", "axis": "x"},
        ):
            with self.subTest(conditions=conditions), self.assertRaises(ManualMeshAdjustmentInputError):
                adjust_obj(triangle_obj(), conditions)

        with self.assertRaises(ManualMeshAdjustmentInputError):
            adjust_obj(b"# no mesh vertices\nf 1 2 3\n", {"adjustment": "mirror_left_right"})

        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory) / "workspaces" / "manual-2"
            (workspace / "inputs").mkdir(parents=True)
            (workspace / "outputs").mkdir()
            (workspace / "inputs" / "mesh.obj").write_bytes(triangle_obj())
            execution = Execution(
                "manual-2",
                processing_kind="manual_adjustment",
                input_references={"mesh": "inputs/mesh.obj"},
                operation_conditions={"adjustment": "rotate", "axis": "x", "angleDegrees": "inf"},
                workspace_directory=str(workspace),
            )
            with self.assertRaises(ManualMeshAdjustmentInputError):
                ManualMeshAdjustmentProcessor()(execution)
            self.assertEqual(list((workspace / "outputs").iterdir()), [])


if __name__ == "__main__":
    unittest.main()
