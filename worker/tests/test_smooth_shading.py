import math
import tempfile
import unittest
from pathlib import Path

from worker.execution import Execution, ExecutionFailureReason, ProcessingResult
from worker.processing import ProcessingHandler
from worker.smooth_shading import (
    DEFAULT_CREASE_ANGLE_DEGREES,
    PROCESSING_KIND,
    NORMAL_MAGNITUDE_MINIMUM,
    SmoothShadingCalculationError,
    SmoothShadingInputError,
    SmoothShadingProcessor,
    smooth_shading_obj,
)


def bent_pair_obj() -> bytes:
    return b"""# two faces meeting at a right-angle crease
v 0 0 0 0.1 0.2 0.3
v 1 0 0 0.4 0.5 0.6
v 0 1 0
v 0 0 2
vt 0.25 0.75
vn 9 8 7
f 1/1/1 2/1/1 3/1/1
f 2/1/1 1/1/1 4/1/1
"""


def records(data: bytes, marker: str):
    return [line.split() for line in data.decode("utf-8").splitlines()
            if line.split() and line.split()[0] == marker]


def normal_references(data: bytes):
    result = []
    for face in records(data, "f"):
        corners = []
        for reference in face[1:]:
            parts = reference.split("/")
            corners.append((int(parts[0]), int(parts[-1]) if len(parts) == 3 and parts[-1] else None))
        result.append(corners)
    return result


def normal_values(data: bytes):
    return [tuple(float(value) for value in row[1:4]) for row in records(data, "vn")]


class SmoothShadingTest(unittest.TestCase):
    def test_uses_initial_default_and_records_version_and_angle(self):
        result = smooth_shading_obj(b"v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n", {})

        self.assertEqual(DEFAULT_CREASE_ANGLE_DEGREES, 30.0)
        self.assertEqual(result.applied_conditions["creaseAngleDegrees"], "30")
        self.assertEqual(result.applied_conditions["algorithmVersion"], "area-weighted-crease-angle-1")
        self.assertEqual(len(normal_values(result.mesh_data)), 3)

    def test_smooths_faces_at_inclusive_angle_with_area_weighted_normals(self):
        result = smooth_shading_obj(bent_pair_obj(), {"creaseAngleDegrees": "90"})
        references = normal_references(result.mesh_data)
        values = normal_values(result.mesh_data)

        first_shared = references[0][0][1]
        second_shared = references[1][1][1]
        self.assertEqual(first_shared, second_shared)
        expected = (0.0, 2.0 / math.sqrt(5.0), 1.0 / math.sqrt(5.0))
        for actual, wanted in zip(values[first_shared - 1], expected):
            self.assertAlmostEqual(actual, wanted)
        self.assertEqual(result.applied_conditions["creaseAngleDegrees"], "90")

    def test_keeps_a_sharp_edge_when_dihedral_angle_exceeds_threshold(self):
        result = smooth_shading_obj(bent_pair_obj(), {"creaseAngleDegrees": "89.999"})
        references = normal_references(result.mesh_data)
        values = normal_values(result.mesh_data)

        first = references[0][0][1]
        second = references[1][1][1]
        self.assertNotEqual(first, second)
        self.assertEqual(values[first - 1], (0.0, 0.0, 1.0))
        self.assertEqual(values[second - 1], (0.0, 1.0, 0.0))

    def test_zero_angle_smooths_coplanar_faces(self):
        source = b"v 0 0 0\nv 1 0 0\nv 0 1 0\nv 1 1 0\nf 1 2 3\nf 2 4 3\n"
        result = smooth_shading_obj(source, {"creaseAngleDegrees": "0"})
        references = normal_references(result.mesh_data)
        self.assertEqual(references[0][1][1], references[1][0][1])
        self.assertEqual(references[0][2][1], references[1][2][1])

    def test_keeps_geometry_colors_faces_and_texture_references_and_replaces_old_normals(self):
        source = bent_pair_obj()
        result = smooth_shading_obj(source, {"creaseAngleDegrees": "90"})
        before = source.decode("utf-8").splitlines()
        after = result.mesh_data.decode("utf-8").splitlines()

        self.assertEqual([line for line in before if line.startswith("v ")],
                         [line for line in after if line.startswith("v ")])
        self.assertEqual([line for line in before if line.startswith("vt ")],
                         [line for line in after if line.startswith("vt ")])
        self.assertEqual([line for line in after if line.startswith("vn ")][0].split()[0], "vn")
        self.assertNotIn("vn 9 8 7", after)
        self.assertEqual([line.split("/")[0:2] for face in records(result.mesh_data, "f")
                          for line in face[1:]], [["1", "1"], ["2", "1"], ["3", "1"],
                                                    ["2", "1"], ["1", "1"], ["4", "1"]])

    def test_excludes_zero_area_triangles_from_averages(self):
        source = b"v 0 0 0\nv 1 0 0\nv 0 1 0\nv 2 0 0\nf 1 2 3\nf 1 2 4\n"
        result = smooth_shading_obj(source, {"creaseAngleDegrees": "180"})
        references = normal_references(result.mesh_data)

        self.assertTrue(all(reference is not None for _vertex, reference in references[0]))
        self.assertTrue(all(reference is None for _vertex, reference in references[1]))
        self.assertEqual(normal_values(result.mesh_data), [(0.0, 0.0, 1.0)] * 3)

    def test_fails_whole_operation_when_smoothing_component_has_no_determinable_normal(self):
        source = b"v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\nf 1 3 2\n"

        with self.assertRaises(SmoothShadingCalculationError) as raised:
            smooth_shading_obj(source, {"creaseAngleDegrees": "180"})

        self.assertEqual(raised.exception.reason, ExecutionFailureReason.NORMAL_UNDETERMINED)
        self.assertNotIsInstance(raised.exception, SmoothShadingInputError)

    def test_all_degenerate_faces_share_the_normal_undetermined_failure(self):
        source = b"v 0 0 0\nv 1 0 0\nv 2 0 0\nf 1 2 3\n"

        with self.assertRaises(SmoothShadingCalculationError) as raised:
            smooth_shading_obj(source, {"creaseAngleDegrees": "30"})

        self.assertEqual(raised.exception.reason, ExecutionFailureReason.NORMAL_UNDETERMINED)

    def test_normalization_lower_bound_is_provisional_and_inclusive(self):
        self.assertEqual(NORMAL_MAGNITUDE_MINIMUM, 1e-12)
        source = b"v 0 0 0\nv 1 0 0\nv 0 0.000000000001 0\nf 1 2 3\n"

        with self.assertRaises(SmoothShadingCalculationError):
            smooth_shading_obj(source, {"creaseAngleDegrees": "30"})

    def test_calculation_failure_does_not_publish_an_output_file(self):
        source = b"v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\nf 1 3 2\n"
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory) / "workspaces" / "smooth-failed"
            (workspace / "inputs").mkdir(parents=True)
            (workspace / "outputs").mkdir()
            input_path = workspace / "inputs" / "mesh.obj"
            input_path.write_bytes(source)
            execution = Execution(
                "smooth-failed",
                processing_kind=PROCESSING_KIND,
                input_references={"mesh": "inputs/mesh.obj"},
                operation_conditions={"creaseAngleDegrees": "180"},
                workspace_directory=str(workspace),
            )

            with self.assertRaises(SmoothShadingCalculationError):
                SmoothShadingProcessor()(execution)

            self.assertEqual(list((workspace / "outputs").iterdir()), [])
            self.assertEqual(input_path.read_bytes(), source)

    def test_rejects_invalid_parameters_and_non_finite_or_unsupported_obj(self):
        for conditions in (
            {"creaseAngleDegrees": "-0.1"},
            {"creaseAngleDegrees": "180.1"},
            {"creaseAngleDegrees": "nan"},
            {"creaseAngleDegrees": "inf"},
            {"creaseAngleDegrees": "not-a-number"},
            {"other": "value"},
        ):
            with self.subTest(conditions=conditions), self.assertRaises(SmoothShadingInputError):
                smooth_shading_obj(bent_pair_obj(), conditions)

        for source in (
            b"v nan 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n",
            b"v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 4\n",
            b"v 0 0 0\nv 1 0 0\nv 0 1 0\nv 0 1 1\nf 1 2 3 4\n",
        ):
            with self.subTest(source=source), self.assertRaises(SmoothShadingInputError):
                smooth_shading_obj(source, {"creaseAngleDegrees": "30"})

    def test_processor_publishes_obj_and_conditions_in_execution_workspace(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory) / "workspaces" / "smooth-1"
            (workspace / "inputs").mkdir(parents=True)
            (workspace / "outputs").mkdir()
            (workspace / "inputs" / "mesh.obj").write_bytes(bent_pair_obj())
            execution = Execution(
                "smooth-1",
                processing_kind=PROCESSING_KIND,
                input_references={"mesh": "inputs/mesh.obj"},
                operation_conditions={"creaseAngleDegrees": "90"},
                workspace_directory=str(workspace),
            )

            result = SmoothShadingProcessor()(execution)

            self.assertIsInstance(result, ProcessingResult)
            self.assertEqual(result.output_references, ("outputs/smoothed.obj",))
            self.assertEqual(result.output_format_identifier, "obj")
            self.assertEqual(result.applied_conditions["creaseAngleDegrees"], "90")
            self.assertTrue(records((workspace / "outputs" / "smoothed.obj").read_bytes(), "vn"))

    def test_processing_handler_routes_smoothing(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory) / "workspaces" / "smooth-handler"
            (workspace / "inputs").mkdir(parents=True)
            (workspace / "outputs").mkdir()
            (workspace / "inputs" / "mesh.obj").write_bytes(bent_pair_obj())
            execution = Execution(
                "smooth-handler",
                processing_kind=PROCESSING_KIND,
                input_references={"mesh": "inputs/mesh.obj"},
                operation_conditions={"creaseAngleDegrees": "30"},
                workspace_directory=str(workspace),
            )

            result = ProcessingHandler()(execution)

            self.assertIsInstance(result, ProcessingResult)
            self.assertEqual(result.output_format_identifier, "obj")


if __name__ == "__main__":
    unittest.main()
