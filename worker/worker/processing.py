"""Select the processing implementation exposed by the worker boundary."""

from worker.execution import Execution, ProcessingResult
from worker.generation import GenerationProcessor
from worker.mask_candidate import MaskCandidateProcessor
from worker.manual_mesh_adjustment import ManualMeshAdjustmentProcessor
from worker.mesh_alignment import MeshAlignmentProcessor
from worker.mesh_reduction import MeshReductionProcessor
from worker.smooth_shading import SmoothShadingProcessor


class ProcessingHandler:
    def __init__(self, generation: GenerationProcessor | None = None):
        self._generation = generation or GenerationProcessor()
        self._mask_candidate = MaskCandidateProcessor()
        self._mesh_alignment = MeshAlignmentProcessor()
        self._manual_mesh_adjustment = ManualMeshAdjustmentProcessor()
        self._mesh_reduction = MeshReductionProcessor()
        self._smooth_shading = SmoothShadingProcessor()

    def __call__(self, execution: Execution) -> ProcessingResult | list[str]:
        if execution.processing_kind == "generation":
            return self._generation(execution)
        if execution.processing_kind == "mask_candidate":
            return self._mask_candidate(execution)
        if execution.processing_kind == "alignment":
            return self._mesh_alignment(execution)
        if execution.processing_kind == "manual_adjustment":
            return self._manual_mesh_adjustment(execution)
        if execution.processing_kind == "polygon_reduction":
            return self._mesh_reduction(execution)
        if execution.processing_kind == "smooth_shading":
            return self._smooth_shading(execution)
        raise ValueError("processing kind is not supported by this worker build")


def create_processing_handler() -> ProcessingHandler:
    return ProcessingHandler()
