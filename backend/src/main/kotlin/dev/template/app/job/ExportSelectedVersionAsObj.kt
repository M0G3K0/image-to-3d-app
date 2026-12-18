package dev.template.app.job

import dev.template.app.mesh.GeometryOnlyObjExporter
import dev.template.app.mesh.ObjExportException

/** A downloadable OBJ created from one explicitly selected, finalized version. */
data class ObjExportFile(val fileName: String, val contents: ByteArray)

/** Reads and exports the requested version ID; it never follows the mutable current-version pointer. */
class ExportSelectedVersionAsObj(
    private val results: FinalizedResultReader,
    private val exporter: GeometryOnlyObjExporter = GeometryOnlyObjExporter()
) {
    /** Returns null when the job or successful version is not registered. */
    fun execute(jobId: JobId, selectedVersionId: ResultId): ObjExportFile? {
        val source = results.readAvailableResult(jobId, selectedVersionId) ?: return null
        if (source.outputFormatIdentifier != null && source.outputFormatIdentifier != "obj") {
            throw ObjExportException("OBJ以外の確定結果は書き出せない: ${source.outputFormatIdentifier}")
        }
        return ObjExportFile("mesh-${selectedVersionId.value}.obj", exporter.export(source.contents))
    }
}
