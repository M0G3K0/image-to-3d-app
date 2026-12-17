"""SAM-based mask candidate inference exposed through the existing worker API."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Callable, Protocol

PROCESSING_KIND = "mask_candidate"
IMAGE_INPUT_NAME = "image"
INCLUDE_POINTS_CONDITION = "includePoints"
EXCLUDE_POINTS_CONDITION = "excludePoints"
CHECKPOINT_ENVIRONMENT_VARIABLE = "APP_SAM_VIT_B_CHECKPOINT"
OUTPUT_NAME = "mask-candidate.png"


class Predictor(Protocol):
    def set_image(self, image): ...

    def predict(self, *, point_coords, point_labels, multimask_output): ...


ImageLoader = Callable[[Path], object]
MaskWriter = Callable[[object, object], None]
PredictorFactory = Callable[[], Predictor]


class CandidateInferenceError(RuntimeError):
    """A candidate could not be produced; callers must preserve existing edits."""


class Sam1VitBPredictorFactory:
    """Load the selected official SAM 1 ViT-B implementation on first use."""

    def __init__(self, checkpoint_path: str | Path | None = None):
        self._checkpoint_path = checkpoint_path

    def __call__(self) -> Predictor:
        configured_path = self._checkpoint_path or os.environ.get(CHECKPOINT_ENVIRONMENT_VARIABLE)
        if not configured_path:
            raise CandidateInferenceError("SAM checkpoint path is not configured")
        checkpoint = Path(configured_path).expanduser()
        if not checkpoint.is_file():
            raise CandidateInferenceError("SAM checkpoint file is unavailable")

        try:
            import torch
            from segment_anything import SamPredictor, sam_model_registry
        except ImportError as error:
            raise CandidateInferenceError("SAM runtime dependencies are unavailable") from error

        try:
            model = sam_model_registry["vit_b"](checkpoint=str(checkpoint))
            model.to(device="cuda" if torch.cuda.is_available() else "cpu")
            return SamPredictor(model)
        except Exception as error:
            raise CandidateInferenceError("SAM model could not be initialized") from error


def load_oriented_rgb_image(path: Path):
    """Decode the source image as RGB after applying its orientation metadata."""
    try:
        import numpy as np
        from PIL import Image, ImageOps
    except ImportError as error:
        raise CandidateInferenceError("image decoding dependencies are unavailable") from error

    try:
        with Image.open(path) as source:
            oriented = ImageOps.exif_transpose(source)
            return np.asarray(oriented.convert("RGB"), dtype=np.uint8)
    except Exception as error:
        raise CandidateInferenceError("source image could not be decoded") from error


def write_mask_png(mask, stream) -> None:
    """Write the ephemeral worker candidate as a grayscale PNG file."""
    try:
        import numpy as np
        from PIL import Image
    except ImportError as error:
        raise CandidateInferenceError("image encoding dependencies are unavailable") from error

    try:
        pixels = np.asarray(mask, dtype=np.bool_)
        if pixels.ndim != 2 or pixels.size == 0:
            raise ValueError("candidate mask must be a non-empty two-dimensional array")
        image = Image.fromarray(pixels.astype(np.uint8) * 255)
        image.save(stream, format="PNG")
    except Exception as error:
        raise CandidateInferenceError("candidate mask could not be encoded") from error


def _parse_points(raw_value: str | None, *, required: bool, width: int, height: int, name: str):
    if raw_value is None:
        points = []
    else:
        try:
            points = json.loads(raw_value)
        except (TypeError, json.JSONDecodeError) as error:
            raise CandidateInferenceError(f"{name} must be a JSON array") from error
    if not isinstance(points, list):
        raise CandidateInferenceError(f"{name} must be a JSON array")
    if required and not points:
        raise CandidateInferenceError("at least one include point is required")

    parsed = []
    for point in points:
        if (
            not isinstance(point, list)
            or len(point) != 2
            or any(isinstance(value, bool) or not isinstance(value, (int, float)) for value in point)
        ):
            raise CandidateInferenceError(f"{name} must contain x/y coordinate pairs")
        x, y = (float(value) for value in point)
        if not math.isfinite(x) or not math.isfinite(y):
            raise CandidateInferenceError(f"{name} coordinates must be finite")
        if not (0 <= x < width and 0 <= y < height):
            raise CandidateInferenceError(f"{name} coordinates must be within the oriented image")
        parsed.append((x, y))
    return parsed


class MaskCandidateProcessor:
    """Estimate one separate candidate from include/exclude clicks."""

    def __init__(
        self,
        predictor_factory: PredictorFactory | None = None,
        image_loader: ImageLoader = load_oriented_rgb_image,
        mask_writer: MaskWriter = write_mask_png,
    ):
        self._predictor_factory = predictor_factory or Sam1VitBPredictorFactory()
        self._image_loader = image_loader
        self._mask_writer = mask_writer
        self._predictor: Predictor | None = None

    def __call__(self, execution):
        if execution.processing_kind != PROCESSING_KIND:
            raise CandidateInferenceError("processing kind is not supported by this worker build")

        reference = (execution.input_references or {}).get(IMAGE_INPUT_NAME)
        if not reference:
            raise CandidateInferenceError("image input reference is required")
        image_path = execution.workspace.input_file(reference)
        image = self._image_loader(image_path)
        shape = getattr(image, "shape", None)
        if not isinstance(shape, tuple) or len(shape) != 3 or shape[2] != 3:
            raise CandidateInferenceError("oriented image must contain RGB pixels")
        height, width = shape[:2]
        if width <= 0 or height <= 0:
            raise CandidateInferenceError("oriented image dimensions must be positive")

        conditions = execution.operation_conditions or {}
        include_points = _parse_points(
            conditions.get(INCLUDE_POINTS_CONDITION),
            required=True,
            width=width,
            height=height,
            name=INCLUDE_POINTS_CONDITION,
        )
        exclude_points = _parse_points(
            conditions.get(EXCLUDE_POINTS_CONDITION),
            required=False,
            width=width,
            height=height,
            name=EXCLUDE_POINTS_CONDITION,
        )

        try:
            import numpy as np
        except ImportError as error:
            raise CandidateInferenceError("SAM runtime dependencies are unavailable") from error
        point_coords = np.asarray(include_points + exclude_points, dtype=np.float32)
        point_labels = np.asarray([1] * len(include_points) + [0] * len(exclude_points), dtype=np.int32)

        if self._predictor is None:
            self._predictor = self._predictor_factory()
        try:
            self._predictor.set_image(image)
            masks, scores, _ = self._predictor.predict(
                point_coords=point_coords,
                point_labels=point_labels,
                multimask_output=True,
            )
        except Exception as error:
            raise CandidateInferenceError("SAM candidate inference failed") from error

        try:
            masks = np.asarray(masks, dtype=np.bool_)
            scores = np.asarray(scores, dtype=np.float64)
            if masks.ndim != 3 or masks.shape[0] == 0 or scores.ndim != 1 or len(scores) != len(masks):
                raise ValueError("SAM returned no candidate masks")
            if masks.shape[1:] != (height, width):
                raise ValueError("SAM candidate dimensions do not match the oriented image")
            if not np.isfinite(scores).all():
                raise ValueError("SAM returned a non-finite candidate score")
            selected = int(np.argmax(scores))
            candidate = masks[selected]
        except Exception as error:
            raise CandidateInferenceError("SAM returned no usable candidate") from error

        output_reference = execution.workspace.write_output(
            OUTPUT_NAME,
            lambda stream: self._mask_writer(candidate, stream),
        )
        return [output_reference]


def create_processing_handler() -> MaskCandidateProcessor:
    """Provide candidate inference as the first supported worker processor."""
    return MaskCandidateProcessor()
