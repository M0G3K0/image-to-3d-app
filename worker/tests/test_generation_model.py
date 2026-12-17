import tempfile
import unittest
from pathlib import Path

from worker.generation_model import (
    GenerationBoundary,
    GenerationModelRequest,
    GenerationModelResult,
)


class RecordingModel:
    def __init__(self, result):
        self.result = result
        self.requests = []

    def generate(self, request):
        self.requests.append(request)
        return self.result


class GenerationBoundaryTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.image = Path(self.directory.name) / "generated.png"
        self.image.write_bytes(b"generated image")

    def tearDown(self):
        self.directory.cleanup()

    def test_generated_image_and_conditions_cross_boundary_and_result_returns(self):
        """生成用画像と条件を渡し、メッシュ成果物と適用条件を受け取る。"""
        requested_conditions = {"quality": "draft", "modelOption": "value"}
        expected_result = GenerationModelResult(
            mesh_data=b"opaque mesh artifact",
            output_format_identifier="obj",
            applied_conditions={"quality": "draft", "modelOption": "normalized"},
        )
        model = RecordingModel(expected_result)
        boundary = GenerationBoundary(model)

        result = boundary.generate(self.image, requested_conditions)

        self.assertEqual(len(model.requests), 1)
        self.assertEqual(model.requests[0].generated_image, self.image)
        self.assertEqual(dict(model.requests[0].conditions), requested_conditions)
        self.assertIs(result, expected_result)
        self.assertEqual(result.mesh_data, b"opaque mesh artifact")
        self.assertEqual(result.output_format_identifier, "obj")
        self.assertEqual(
            dict(result.applied_conditions),
            {"quality": "draft", "modelOption": "normalized"},
        )

    def test_model_implementations_can_be_replaced_without_changing_boundary_contract(self):
        """モデル実装を交換しても、呼び出し側の要求・応答は同じ形を保つ。"""
        first = GenerationBoundary(
            RecordingModel(GenerationModelResult(b"first", "obj", {"engine": "first"}))
        )
        second = GenerationBoundary(
            RecordingModel(GenerationModelResult(b"second", "glb", {"engine": "second"}))
        )

        first_result = first.generate(self.image, {"quality": "draft"})
        second_result = second.generate(self.image, {"quality": "draft"})

        self.assertEqual(
            (
                first_result.mesh_data,
                first_result.output_format_identifier,
                dict(first_result.applied_conditions),
            ),
            (b"first", "obj", {"engine": "first"}),
        )
        self.assertEqual(
            (
                second_result.mesh_data,
                second_result.output_format_identifier,
                dict(second_result.applied_conditions),
            ),
            (b"second", "glb", {"engine": "second"}),
        )

    def test_model_side_contract_can_be_exercised_without_generation_boundary(self):
        """代役の呼び出し側からモデル契約を直接試せる。"""
        request = GenerationModelRequest(self.image, {"quality": "draft"})
        model = RecordingModel(GenerationModelResult(b"test mesh", "obj", {"quality": "draft"}))

        result = model.generate(request)

        self.assertEqual(model.requests, [request])
        self.assertEqual(result.mesh_data, b"test mesh")
        self.assertEqual(dict(result.applied_conditions), {"quality": "draft"})

    def test_conditions_are_snapshotted_and_read_only_across_boundary(self):
        """実行開始時の条件がモデル側の変更で書き換わらない。"""
        source_conditions = {"quality": "draft"}
        model = RecordingModel(GenerationModelResult(b"mesh", "obj", {"quality": "draft"}))
        boundary = GenerationBoundary(model)

        boundary.generate(self.image, source_conditions)

        with self.assertRaises(TypeError):
            model.requests[0].conditions["quality"] = "final"
        self.assertEqual(source_conditions, {"quality": "draft"})

    def test_invalid_model_output_is_rejected_at_boundary(self):
        """型契約外のモデル応答を結果として返さない。"""
        boundary = GenerationBoundary(RecordingModel({"mesh": b"not typed"}))

        with self.assertRaisesRegex(TypeError, "GenerationModelResult"):
            boundary.generate(self.image, {})

    def test_empty_output_format_identifier_is_rejected(self):
        with self.assertRaisesRegex(TypeError, "output_format_identifier"):
            GenerationModelResult(b"mesh", "   ", {})


if __name__ == "__main__":
    unittest.main()
