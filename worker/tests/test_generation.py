import tempfile
import unittest
from pathlib import Path

from worker.execution import Execution, ProcessingResult
from worker.generation import GenerationProcessor
from worker.generation_model import GenerationModelResult
from worker.processing import ProcessingHandler


class FakeModel:
    def __init__(self):
        self.calls = []

    def generate(self, request):
        self.calls.append((request.generated_image.read_bytes(), dict(request.conditions)))
        return GenerationModelResult(b"# generated mesh\n", "obj", {"marchingCubesResolution": "128"})


class GenerationProcessorTest(unittest.TestCase):
    def test_worker_route_uses_snapshot_png_and_passes_conditions_to_adapter(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory) / "workspaces" / "generation-1"
            (workspace / "inputs").mkdir(parents=True)
            (workspace / "outputs").mkdir()
            image = workspace / "inputs" / "generated.png"
            image.write_bytes(b"stored input snapshot")
            model = FakeModel()
            handler = ProcessingHandler(generation=GenerationProcessor(model))
            execution = Execution(
                "generation-1",
                processing_kind="generation",
                input_references={"generatedImage": "inputs/generated.png"},
                operation_conditions={"marchingCubesResolution": "128"},
                workspace_directory=str(workspace),
            )

            result = handler(execution)

            self.assertIsInstance(result, ProcessingResult)
            self.assertEqual(model.calls, [(b"stored input snapshot", {"marchingCubesResolution": "128"})])
            self.assertEqual(result.output_references, ("outputs/generated-mesh.obj",))
            self.assertEqual(result.output_format_identifier, "obj")
            self.assertEqual(result.applied_conditions, {"marchingCubesResolution": "128"})
            self.assertEqual((workspace / "outputs/generated-mesh.obj").read_bytes(), b"# generated mesh\n")

    def test_generation_route_rejects_missing_image_reference(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory) / "workspaces" / "generation-2"
            (workspace / "inputs").mkdir(parents=True)
            (workspace / "outputs").mkdir()
            handler = ProcessingHandler(generation=GenerationProcessor(FakeModel()))
            execution = Execution("generation-2", processing_kind="generation", workspace_directory=str(workspace))

            with self.assertRaisesRegex(ValueError, "generated image input"):
                handler(execution)


if __name__ == "__main__":
    unittest.main()
