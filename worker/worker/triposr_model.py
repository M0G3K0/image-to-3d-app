"""TripoSR adapter for the model-neutral generation boundary.

The adapter requires the TripoSR config and checkpoint in a local model
directory before calling the upstream loader, so it does not fall back to
downloading TripoSR weights. The upstream image tokenizer separately resolves
its DINO config through Hugging Face Hub; its cache/setup belongs to #167.
"""

from __future__ import annotations

from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Callable, ContextManager, Protocol

from worker.generation_model import GenerationModelRequest, GenerationModelResult

OUTPUT_FORMAT_IDENTIFIER = "obj"
MODEL_CONFIG_NAME = "config.yaml"
MODEL_WEIGHT_NAME = "model.ckpt"
MARCHING_CUBES_RESOLUTION = 256
MARCHING_CUBES_RESOLUTION_CONDITION = "marchingCubesResolution"
RENDERER_CHUNK_SIZE = 8192


class _Renderer(Protocol):
    def set_chunk_size(self, chunk_size: int) -> None: ...


class _Mesh(Protocol):
    def export(self, file_obj, *args, **kwargs): ...


class _TripoSRRuntime(Protocol):
    renderer: _Renderer

    def to(self, device: str): ...

    def __call__(self, images, *, device: str): ...

    def extract_mesh(self, scene_codes, *, has_vertex_color: bool, resolution: int): ...


RuntimeLoader = Callable[[Path, str], tuple[_TripoSRRuntime, str, Callable[[], ContextManager]]]
ImageOpener = Callable[[Path], object]


def _default_runtime_loader(
    model_directory: Path, requested_device: str
) -> tuple[_TripoSRRuntime, str, Callable[[], ContextManager]]:
    try:
        import torch
        from tsr.system import TSR
    except ImportError as error:
        raise RuntimeError("TripoSRの実行依存が準備されていない") from error

    device = requested_device
    if requested_device == "auto":
        # TripoSR's official run.py defaults to CUDA and falls back to CPU.
        device = "cuda:0" if torch.cuda.is_available() else "cpu"

    model = TSR.from_pretrained(
        str(model_directory),
        config_name=MODEL_CONFIG_NAME,
        weight_name=MODEL_WEIGHT_NAME,
    )
    return model, device, torch.no_grad


def _open_png(path: Path):
    try:
        from PIL import Image
    except ImportError as error:
        raise RuntimeError("TripoSRの画像読込依存が準備されていない") from error
    return Image.open(path)


class TripoSRGenerationModel:
    """Run the official TripoSR model without run.py's background-removal path."""

    def __init__(
        self,
        model_directory: Path,
        *,
        device: str = "auto",
        runtime_loader: RuntimeLoader | None = None,
        image_opener: ImageOpener | None = None,
    ) -> None:
        if not isinstance(model_directory, Path):
            raise TypeError("model_directory must be a Path")
        if not isinstance(device, str) or not device.strip():
            raise ValueError("device must be a non-empty string")
        self._model_directory = model_directory
        self._requested_device = device
        self._runtime_loader = runtime_loader or _default_runtime_loader
        self._image_opener = image_opener or _open_png
        self._runtime: _TripoSRRuntime | None = None
        self._device: str | None = None
        self._inference_context: Callable[[], ContextManager] = nullcontext

    def _load_model(self) -> tuple[_TripoSRRuntime, str]:
        if self._runtime is not None:
            return self._runtime, self._device or self._requested_device

        if not self._model_directory.is_dir():
            raise FileNotFoundError("TripoSRのローカルモデルフォルダがない")
        for file_name in (MODEL_CONFIG_NAME, MODEL_WEIGHT_NAME):
            if not (self._model_directory / file_name).is_file():
                raise FileNotFoundError(f"TripoSRのローカルモデルファイルがない: {file_name}")

        model, device, inference_context = self._runtime_loader(
            self._model_directory, self._requested_device
        )
        model.renderer.set_chunk_size(RENDERER_CHUNK_SIZE)
        model.to(device)
        self._runtime = model
        self._device = device
        self._inference_context = inference_context
        return model, device

    def generate(self, request: GenerationModelRequest) -> GenerationModelResult:
        unsupported = set(request.conditions) - {MARCHING_CUBES_RESOLUTION_CONDITION}
        if unsupported:
            raise ValueError("TripoSR条件に未対応のキーがある")
        raw_resolution = request.conditions.get(MARCHING_CUBES_RESOLUTION_CONDITION)
        if raw_resolution is None:
            resolution = MARCHING_CUBES_RESOLUTION
        else:
            try:
                resolution = int(raw_resolution)
            except ValueError as error:
                raise ValueError("marchingCubesResolutionは正の整数でなければならない") from error
            if resolution <= 0 or str(resolution) != raw_resolution:
                raise ValueError("marchingCubesResolutionは正の整数でなければならない")

        model, device = self._load_model()
        with self._image_opener(request.generated_image) as image:
            image.load()
            if image.format != "PNG" or image.mode != "RGB":
                raise ValueError("TripoSRには#97のRGB PNG生成用画像が必要")

            # Do not call remove_background, resize_foreground, convert, or
            # composite here. TSR performs its own model-input resize internally.
            with self._inference_context():
                scene_codes = model([image], device=device)
                meshes = model.extract_mesh(
                    scene_codes,
                    has_vertex_color=True,
                    resolution=resolution,
                )

        if not meshes:
            raise RuntimeError("TripoSRがメッシュを返さなかった")
        mesh: _Mesh = meshes[0]
        with TemporaryDirectory(prefix="triposr-export-") as directory:
            output_path = Path(directory) / "mesh.obj"
            # This is TripoSR's upstream Trimesh OBJ export path. The resulting
            # bytes are not reparsed or converted before crossing the boundary.
            mesh.export(str(output_path))
            mesh_data = output_path.read_bytes()

        return GenerationModelResult(
            mesh_data=mesh_data,
            output_format_identifier=OUTPUT_FORMAT_IDENTIFIER,
            applied_conditions={
                "model": "TripoSR",
                "device": device,
                "rendererChunkSize": str(RENDERER_CHUNK_SIZE),
                "marchingCubesResolution": str(resolution),
                "vertexColor": "true",
                "textureBaking": "false",
                "backgroundRemoval": "disabled",
                "adapterPreprocessing": "none",
            },
        )
