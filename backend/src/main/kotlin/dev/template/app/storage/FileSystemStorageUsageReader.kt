package dev.template.app.storage

import dev.template.app.job.JobId
import java.io.IOException
import java.nio.file.FileVisitResult
import java.nio.file.Files
import java.nio.file.NoSuchFileException
import java.nio.file.Path
import java.nio.file.SimpleFileVisitor
import java.nio.file.attribute.BasicFileAttributes
import java.nio.file.LinkOption.NOFOLLOW_LINKS
import java.util.UUID

/** 論理ルート以下の通常ファイルのサイズを、ジョブ別とその他に分類して読む。 */
class FileSystemStorageUsageReader(root: Path) : StorageUsageReader {
    private val root = root.toAbsolutePath().normalize()

    override fun read(): StorageUsage {
        val rootAttributes = try {
            Files.readAttributes(root, BasicFileAttributes::class.java, NOFOLLOW_LINKS)
        } catch (_: NoSuchFileException) {
            return emptyUsage()
        } catch (_: IOException) {
            return unknownRootUsage()
        }

        if (!rootAttributes.isDirectory || rootAttributes.isSymbolicLink) return unknownRootUsage()

        val collector = UsageCollector(root)
        try {
            Files.walkFileTree(root, collector)
        } catch (_: IOException) {
            // walkFileTreeが継続不能なI/O例外を投げた場合、未走査部分を正確な合計に含めない。
            collector.markUnclassifiedFailure()
        }
        return collector.toUsage()
    }

    private fun emptyUsage() = StorageUsage(
        rootDirectory = root,
        total = StorageMeasurement(0, isComplete = true),
        jobs = emptyList(),
        other = StorageMeasurement(0, isComplete = true),
        jobListingIsComplete = true
    )

    private fun unknownRootUsage() = StorageUsage(
        rootDirectory = root,
        total = StorageMeasurement(0, isComplete = false),
        jobs = emptyList(),
        other = StorageMeasurement(0, isComplete = false),
        jobListingIsComplete = false
    )

    private class UsageCollector(private val root: Path) : SimpleFileVisitor<Path>() {
        private val total = MutableMeasurement()
        private val other = MutableMeasurement()
        private val perJob = mutableMapOf<JobId, MutableMeasurement>()
        private var jobListingIsComplete = true

        override fun preVisitDirectory(dir: Path, attrs: BasicFileAttributes): FileVisitResult {
            val relative = root.relativize(dir)
            if (relative.nameCount == 2 && relative.getName(0).toString() == JOBS_DIRECTORY) {
                parseJobId(relative.getName(1).toString())?.let { perJob.getOrPut(it) { MutableMeasurement() } }
            }
            return FileVisitResult.CONTINUE
        }

        override fun visitFile(file: Path, attrs: BasicFileAttributes): FileVisitResult {
            val bucket = bucketFor(file)
            if (attrs.isRegularFile && !attrs.isSymbolicLink) {
                total.add(attrs.size())
                bucket.add(attrs.size())
            } else {
                total.markIncomplete()
                bucket.markIncomplete()
                if (isJobsDirectory(file)) jobListingIsComplete = false
            }
            return FileVisitResult.CONTINUE
        }

        override fun visitFileFailed(file: Path, exc: IOException): FileVisitResult {
            total.markIncomplete()
            bucketFor(file).markIncomplete()
            if (isJobsDirectory(file) || file == root) jobListingIsComplete = false
            return FileVisitResult.CONTINUE
        }

        override fun postVisitDirectory(dir: Path, exc: IOException?): FileVisitResult {
            if (exc != null) {
                total.markIncomplete()
                bucketFor(dir).markIncomplete()
                if (isJobsDirectory(dir) || dir == root) jobListingIsComplete = false
            }
            return FileVisitResult.CONTINUE
        }

        fun markUnclassifiedFailure() {
            total.markIncomplete()
            other.markIncomplete()
            jobListingIsComplete = false
        }

        fun toUsage() = StorageUsage(
            rootDirectory = root,
            total = total.toMeasurement(),
            jobs = perJob.entries
                .sortedBy { it.key.value.toString() }
                .map { (jobId, measurement) -> JobStorageUsage(jobId, measurement.toMeasurement()) },
            other = other.toMeasurement(),
            jobListingIsComplete = jobListingIsComplete
        )

        private fun bucketFor(path: Path): MutableMeasurement {
            val relative = root.relativize(path)
            if (relative.nameCount >= 2 && relative.getName(0).toString() == JOBS_DIRECTORY) {
                val jobId = parseJobId(relative.getName(1).toString())
                if (jobId != null) return perJob.getOrPut(jobId) { MutableMeasurement() }
            }
            return other
        }

        private fun isJobsDirectory(path: Path): Boolean =
            root.relativize(path).let { it.nameCount == 1 && it.getName(0).toString() == JOBS_DIRECTORY }

        private fun parseJobId(value: String): JobId? {
            if (value.length != UUID_TEXT_LENGTH) return null
            return runCatching { UUID.fromString(value) }
                .getOrNull()
                ?.takeIf { it.toString().equals(value, ignoreCase = true) }
                ?.let(::JobId)
        }
    }

    private class MutableMeasurement {
        private var knownBytes = 0L
        private var isComplete = true

        fun add(bytes: Long) {
            try {
                knownBytes = Math.addExact(knownBytes, bytes)
            } catch (_: ArithmeticException) {
                // 表現できる範囲の測定値を保ち、完全な合計とは扱わない。
                isComplete = false
            }
        }

        fun markIncomplete() {
            isComplete = false
        }

        fun toMeasurement() = StorageMeasurement(knownBytes, isComplete)
    }

    private companion object {
        const val JOBS_DIRECTORY = "jobs"
        const val UUID_TEXT_LENGTH = 36
    }
}
