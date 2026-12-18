package dev.template.app.job

/** One explicitly identified, finalized OBJ version for the 3D viewport. */
sealed interface MeshVersionReadResult {
    data class Found(val contents: ByteArray) : MeshVersionReadResult
    data object NotFound : MeshVersionReadResult
    data class UnsupportedFormat(val format: String) : MeshVersionReadResult
}

/** Reads a finalized mesh by its immutable version ID without following the current-version pointer. */
class GetMeshVersion(private val results: FinalizedResultReader) {
    fun execute(jobId: JobId, versionId: ResultId): MeshVersionReadResult {
        val file = results.readAvailableResult(jobId, versionId) ?: return MeshVersionReadResult.NotFound
        val format = file.outputFormatIdentifier
        if (format != null && format != OBJ_FORMAT) {
            return MeshVersionReadResult.UnsupportedFormat(format)
        }
        return MeshVersionReadResult.Found(file.contents)
    }

    private companion object {
        const val OBJ_FORMAT = "obj"
    }
}
