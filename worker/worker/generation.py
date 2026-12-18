"""Generation route through the model-neutral boundary and worker contract."""

from __future__ import annotations

import os
from pathlib import Path

from worker.execution import Execution, ProcessingResult
from worker.generation_model import GenerationBoundary, GenerationModel
from worker.triposr_model import TripoSRGenerationModel

PROCESSING_KIND = "generation"
GENERATED_IMAGE_INPUT = "generatedImage"
MODEL_DIRECTORY_ENVIRONMENT_VARIABLE = "APP_TRIPOSR_MODEL_DIR"
DEVICE_ENVIRONMENT_VARIABLE = "APP_TRIPOSR_DEVICE"
OUTPUT_NAME = "generated-mesh.obj"


class GenerationProcessor:
    """Run a generation adapter and publish its opaque result in the workspace."""

    def __init__(
        self,
        model: GenerationModel | None = None,
        *,
        model_directory: Path | None = None,
        device: str | None = None,
    ) -> None:
        if model is not None and model_directory is not None:
            raise ValueError("provide either a model or a model directory")
        if model is None:
            directory = model_directory or Path(
                os.environ.get(
                    MODEL_DIRECTORY_ENVIRONMENT_VARIABLE,
                    ".triposr-model-directory-not-configured",
                )
            )
            model = TripoSRGenerationModel(
                directory,
                device=device or os.environ.get(DEVICE_ENVIRONMENT_VARIABLE, "auto"),
            )
        self._boundary = GenerationBoundary(model)

    def __call__(self, execution: Execution) -> ProcessingResult:
        if execution.processing_kind != PROCESSING_KIND:
            raise ValueError("processing kind is not supported by this generation processor")
        reference = (execution.input_references or {}).get(GENERATED_IMAGE_INPUT)
        if not reference:
            raise ValueError("generated image input is required")
        image_path = execution.workspace.input_file(reference)
        generated = self._boundary.generate(image_path, execution.operation_conditions or {})
        output_reference = execution.workspace.write_output(
            OUTPUT_NAME,
            lambda stream: stream.write(generated.mesh_data),
        )
        return ProcessingResult(
            output_references=(output_reference,),
            output_format_identifier=generated.output_format_identifier,
            applied_conditions=generated.applied_conditions,
        )
