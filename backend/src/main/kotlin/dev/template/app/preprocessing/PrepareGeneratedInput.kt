package dev.template.app.preprocessing

import dev.template.app.job.JobId
import dev.template.app.storage.FileSystemJobStore
import dev.template.app.storage.GeneratedInputId

/**
 * ジョブの確定入力から変換し、生成用画像と条件を一組で保存する。
 *
 * @property jobs PNGと条件の原子的な登録・読み戻しを担う保存境界。
 * @property transformer 画像画素と確定マスクを変換するコア。
 */
class PrepareGeneratedInput(
    private val jobs: FileSystemJobStore,
    private val transformer: MaskToGeneratedImageTransformer = MaskToGeneratedImageTransformer()
) {
    /**
     * 所有ジョブの固定入力参照を検証し、変換結果を保存する。
     *
     * @param jobId 入力を所有するジョブ。
     * @param image 参照解決・向き補正済みの画像画素。
     * @param mask 確定済みの論理マスク被覆率。
     * @return 後続処理で保存済みの生成用画像と条件を取得する識別子。
     */
    fun prepare(jobId: JobId, image: OrientedRgbImage, mask: ConfirmedMaskCoverage): GeneratedInputId {
        val job = jobs.findById(jobId) ?: throw NoSuchElementException("所有ジョブが見つからない: $jobId")
        require(job.input.image == image.reference) { "変換画像の参照がジョブの固定入力と一致しない" }
        require(job.input.confirmedMask == mask.reference) { "確定マスクの参照がジョブの固定入力と一致しない" }

        val prepared = transformer.transform(image, mask)
        return jobs.registerGeneratedInput(jobId, prepared.png, prepared.conditions)
    }
}
