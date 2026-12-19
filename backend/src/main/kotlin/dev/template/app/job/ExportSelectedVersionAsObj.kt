package dev.template.app.job

import dev.template.app.mesh.GeometryOnlyObjExporter
import dev.template.app.mesh.ObjExportException

/** A downloadable OBJ created from one explicitly selected, finalized version. */
data class ObjExportFile(val fileName: String, val contents: ByteArray)

/** Reads and materializes the requested version ID under the job lock; it never follows the current-version pointer. */
class ExportSelectedVersionAsObj(
    private val results: FinalizedResultReader,
    private val exporter: GeometryOnlyObjExporter = GeometryOnlyObjExporter(),
    private val writes: JobWriteCoordinator = NoOpJobWriteCoordinator
) {
    /** Returns null when the job or successful version is not registered. The lock covers file reads and conversion. */
    fun execute(jobId: JobId, selectedVersionId: ResultId): ObjExportFile? = writes.withJobWriteLock(jobId) {
        val source = results.readAvailableResult(jobId, selectedVersionId) ?: return@withJobWriteLock null
        if (source.outputFormatIdentifier != null && source.outputFormatIdentifier != "obj") {
            throw ObjExportException("OBJ以外の確定結果は書き出せない: ${source.outputFormatIdentifier}")
        }
        ObjExportFile("mesh-${selectedVersionId.value}.obj", exporter.export(source.contents))
    }
}
