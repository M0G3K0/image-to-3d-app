import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path

from worker.generation_model import GenerationBoundary, GenerationModelRequest
from worker.triposr_model import (
    MARCHING_CUBES_RESOLUTION,
    MODEL_CONFIG_NAME,
    MODEL_WEIGHT_NAME,
    OUTPUT_FORMAT_IDENTIFIER,
    RENDERER_CHUNK_SIZE,
    TripoSRGenerationModel,
)


class FakeImage:
    format = "PNG"
    mode = "RGB"

    def __init__(self):
        self.loaded = False

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def load(self):
        self.loaded = True


class FakeMesh:
    def __init__(self, data):
        self.data = data

    def export(self, destination, *_args, **_kwargs):
        Path(destination).write_bytes(self.data)


class FakeRenderer:
    def __init__(self):
        self.chunk_sizes = []

    def set_chunk_size(self, value):
        self.chunk_sizes.append(value)


class FakeTripoSR:
    def __init__(self, mesh):
        self.mesh = mesh
        self.renderer = FakeRenderer()
        self.devices = []
        self.inference_images = []
        self.extract_arguments = []
        self.scene_codes = object()

    def to(self, device):
        self.devices.append(device)
        return self

    def __call__(self, images, *, device):
        self.inference_images.append((images, device))
        return self.scene_codes

    def extract_mesh(self, scene_codes, *, has_vertex_color, resolution):
        self.extract_arguments.append((scene_codes, has_vertex_color, resolution))
        return [self.mesh]


class TripoSRGenerationModelTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.model_directory = self.root / "model"
        self.model_directory.mkdir()
        (self.model_directory / MODEL_CONFIG_NAME).write_text("{}", encoding="utf-8")
        (self.model_directory / MODEL_WEIGHT_NAME).write_bytes(b"local weights")
        self.generated_image = self.root / "generated.png"
        self.generated_image.write_bytes(b"generated PNG placeholder")

    def tearDown(self):
        self.directory.cleanup()

    def test_boundary_passes_unmodified_rgb_png_and_returns_obj_with_recorded_conditions(self):
        obj_bytes = b"# Wavefront OBJ with vertex colors\nv 0 0 0 1 0 0\n"
        image = FakeImage()
        model = FakeTripoSR(FakeMesh(obj_bytes))
        load_calls = []

        def load_model(directory, requested_device):
            load_calls.append((directory, requested_device))
            return model, "cpu", nullcontext

        adapter = TripoSRGenerationModel(
            self.model_directory,
            runtime_loader=load_model,
            image_opener=lambda path: self._open_expected_image(path, image),
        )

        result = GenerationBoundary(adapter).generate(
            self.generated_image,
            {},
        )

        self.assertEqual(load_calls, [(self.model_directory, "auto")])
        self.assertTrue(image.loaded)
        self.assertEqual(model.inference_images, [([image], "cpu")])
        self.assertEqual(model.renderer.chunk_sizes, [RENDERER_CHUNK_SIZE])
        self.assertEqual(model.devices, ["cpu"])
        self.assertEqual(
            model.extract_arguments,
            [(model.scene_codes, True, MARCHING_CUBES_RESOLUTION)],
        )
        self.assertEqual(result.mesh_data, obj_bytes)
        self.assertEqual(result.output_format_identifier, OUTPUT_FORMAT_IDENTIFIER)
        self.assertEqual(
            dict(result.applied_conditions),
            {
                "model": "TripoSR",
                "device": "cpu",
                "rendererChunkSize": "8192",
                "marchingCubesResolution": "256",
                "vertexColor": "true",
                "textureBaking": "false",
                "backgroundRemoval": "disabled",
                "adapterPreprocessing": "none",
            },
        )

    def test_requested_extraction_resolution_reaches_model_and_is_reported_as_applied(self):
        image = FakeImage()
        model = FakeTripoSR(FakeMesh(b"obj"))
        adapter = TripoSRGenerationModel(
            self.model_directory,
            runtime_loader=lambda *_args: (model, "cpu", nullcontext),
            image_opener=lambda path: self._open_expected_image(path, image),
        )

        result = adapter.generate(
            GenerationModelRequest(self.generated_image, {"marchingCubesResolution": "128"})
        )

        self.assertEqual(model.extract_arguments[0][2], 128)
        self.assertEqual(result.applied_conditions["marchingCubesResolution"], "128")

    def test_unknown_or_invalid_extraction_condition_fails_before_loading_model(self):
        calls = []
        adapter = TripoSRGenerationModel(
            self.model_directory,
            runtime_loader=lambda *_args: calls.append("loaded"),
            image_opener=lambda path: nullcontext(FakeImage()),
        )

        for conditions in (
            {"quality": "candidate"},
            {"marchingCubesResolution": "0"},
            {"marchingCubesResolution": "1.5"},
        ):
            with self.subTest(conditions=conditions), self.assertRaises(ValueError):
                adapter.generate(GenerationModelRequest(self.generated_image, conditions))
        self.assertEqual(calls, [])

    def test_missing_local_weights_fail_before_runtime_loader_without_download_fallback(self):
        (self.model_directory / MODEL_WEIGHT_NAME).unlink()
        calls = []
        adapter = TripoSRGenerationModel(
            self.model_directory,
            runtime_loader=lambda *_args: calls.append("loaded"),
            image_opener=lambda _path: nullcontext(FakeImage()),
        )

        with self.assertRaisesRegex(FileNotFoundError, MODEL_WEIGHT_NAME):
            adapter.generate(GenerationModelRequest(self.generated_image, {}))
        self.assertEqual(calls, [])

    def test_adapter_rejects_non_rgb_or_non_png_without_converting_it(self):
        image = FakeImage()
        image.mode = "RGBA"
        model = FakeTripoSR(FakeMesh(b"obj"))
        adapter = TripoSRGenerationModel(
            self.model_directory,
            runtime_loader=lambda *_args: (model, "cpu", nullcontext),
            image_opener=lambda path: self._open_expected_image(path, image),
        )

        with self.assertRaisesRegex(ValueError, "RGB PNG"):
            adapter.generate(GenerationModelRequest(self.generated_image, {}))
        self.assertEqual(model.inference_images, [])

    def _open_expected_image(self, path, image):
        self.assertEqual(path, self.generated_image)
        return image


if __name__ == "__main__":
    unittest.main()
