package dev.template.app.job

import java.util.UUID

/** 一回の処理を識別する値。 */
@JvmInline
value class ExecutionId(val value: UUID)

/** 利用可能な結果を識別する値。 */
@JvmInline
value class ResultId(val value: UUID)

/** 実行する処理の名前。値の一覧や外部表現は、この型では定めない。 */
@JvmInline
value class ProcessingKind(val value: String) {
    init {
        require(value.isNotBlank()) { "処理の種類は空にできない" }
    }
}

/** 確定済み出力を指す不透明な参照。ファイル形式や配置は保存側の契約が担う。 */
@JvmInline
value class FinalizedOutputReference(val value: String) {
    init {
        require(value.isNotBlank()) { "確定済み出力の参照は空にできない" }
    }
}

/** 個々の実行で確認された状態。未確認・追跡不能は終端状態ではない。 */
enum class ExecutionStatus(val isTerminal: Boolean) {
    RUNNING(false),
    OUTCOME_UNKNOWN(false),
    UNTRACKABLE(false),
    SUCCEEDED(true),
    FAILED(true),
    CANCELLED(true),
    INTERRUPTED(true)
}

/** 実行失敗のうち、利用者や照合へ安全に示せる定型理由。 */
enum class ExecutionFailureReason(val code: String) {
    NORMAL_UNDETERMINED("normal_undetermined"),
    WORKER_BUSY("worker_busy"),
    WORKER_UNAVAILABLE("worker_unavailable"),
    WORKER_REJECTED("worker_rejected");

    companion object {
        fun fromCode(code: String?): ExecutionFailureReason? =
            code?.let { value -> entries.singleOrNull { it.code == value } ?: error("未知の実行失敗理由") }
    }
}

/**
 * 成功して確定した出力を後続処理や書き出しに使う結果。idはこの版の識別子も兼ねる。
 * @property id 利用可能な結果と版を識別するID。
 * @property jobId 結果を所有するジョブ。
 * @property executionId 結果を確定した実行。
 * @property output 保存境界で確定した出力。
 * @property inputVersionId 処理の入力にした版。初回生成など親版がない場合はnull。
 * @property processingKind 実行した操作の種類。
 * @property operationConditions 実行開始時に固定した操作条件。
 * @property outputFormatIdentifier 保存した成果物の形式識別子。旧記録ではnull。
 * @property appliedConditions アダプタが実際に適用した条件。
 */
data class AvailableResult(
    val id: ResultId,
    val jobId: JobId,
    val executionId: ExecutionId,
    val output: FinalizedOutputReference,
    val inputVersionId: ResultId?,
    val processingKind: ProcessingKind,
    val operationConditions: Map<String, String>,
    /** 保存境界を越えたメッシュの形式識別子。旧記録には存在しない。 */
    val outputFormatIdentifier: String? = null,
    /** アダプタが実際に適用したモデル固有条件。 */
    val appliedConditions: Map<String, String> = emptyMap()
) {
    init {
        require(outputFormatIdentifier == null || outputFormatIdentifier.isNotBlank()) {
            "結果形式の識別子は空にできない"
        }
    }
}

/**
 * 一回の処理と、その開始時に固定された入力を表す記録。
 *
 * 状態は一度だけ終端状態へ進む。未確認は終端状態にせず、後から当該実行の結果を確認できた場合に限り確定する。
 * 利用者向け操作とワーカー停止処理は扱わない。キャンセル要求の記録と、停止確認後の結果確定を分けて担う。
 *
 * @property id 実行の識別子。
 * @property jobId 入力と処理の親となるジョブ。
 * @property input 実行開始時に固定した入力スナップショット。
 * @property processingKind 実行した処理の種類。
 * @property inputVersionId 実行の入力にした版。親版がない場合はnull。
 * @property operationConditions 実行開始時に固定した操作条件。
 * @property status 当該実行について最後に確認した状態。
 * @property resultId 成功して確定した場合の利用可能な結果の識別子。それ以外はnull。
 * @property failureReason 安全な定型理由を確定できた失敗の場合の理由。それ以外はnull。
 * @property cancellationRequested 停止確認前にキャンセル要求を出した状態か。
 */
class JobExecution private constructor(
    val id: ExecutionId,
    val jobId: JobId,
    val input: JobInputSnapshot,
    val processingKind: ProcessingKind,
    val inputVersionId: ResultId?,
    operationConditions: Map<String, String>,
    val status: ExecutionStatus,
    val resultId: ResultId?,
    val cancellationRequested: Boolean,
    val failureReason: ExecutionFailureReason?
) {
    /** 実行開始時に固定した処理条件。後から呼び出し側が渡したMapを変更しても変わらない。 */
    val operationConditions: Map<String, String> = operationConditions.toMap()

    init {
        require((status == ExecutionStatus.SUCCEEDED) == (resultId != null)) {
            "成功状態と結果識別子の有無を一致させる"
        }
        require(status == ExecutionStatus.FAILED || failureReason == null) {
            "定型の失敗理由は失敗状態の実行だけに記録する"
        }
        require(!status.isTerminal || !cancellationRequested) {
            "終端状態の実行にキャンセル要求中の状態を残さない"
        }
    }

    /**
     * 一時的に結果を確認できないことを記録する。成功・失敗・中止・中断とは扱わない。
     *
     * @throws IllegalStateException 実行が既に終端状態の場合。
     */
    fun markOutcomeUnknown(): JobExecution {
        check(!status.isTerminal) { "終端状態の実行は変更できない" }
        return transitionTo(ExecutionStatus.OUTCOME_UNKNOWN)
    }

    /** 継続して追跡できないことを確認したが、停止・結果を確定できない実行を保留する。 */
    fun markUntrackable(): JobExecution {
        check(!status.isTerminal) { "終端状態の実行は変更できない" }
        return transitionTo(ExecutionStatus.UNTRACKABLE)
    }

    /** 起動時照会で処理中を確認した実行の状態を反映する。 */
    fun confirmRunning(): JobExecution {
        check(!status.isTerminal) { "終端状態の実行は変更できない" }
        return transitionTo(ExecutionStatus.RUNNING)
    }

    /**
     * キャンセル要求を出した事実を記録する。処理の停止や利用者向け操作は行わない。
     *
     * @throws IllegalStateException 実行が既に終端状態の場合。
     */
    fun markCancellationRequested(): JobExecution {
        check(!status.isTerminal) { "終端状態の実行へキャンセル要求は記録できない" }
        if (cancellationRequested) return this
        return transitionTo(status, nextCancellationRequested = true)
    }

    /**
     * 保存境界で確定を確認した出力を、当該実行の利用可能な結果として登録する状態を返す。
     *
     * @throws IllegalArgumentException 結果が別のジョブまたは実行に属する場合。
     * @throws IllegalStateException 実行が既に終端状態の場合。
     */
    fun succeed(result: AvailableResult): JobExecution {
        checkCanFinish()
        require(result.jobId == jobId && result.executionId == id) {
            "結果は当該実行とジョブに属していなければならない"
        }
        require(
            result.inputVersionId == inputVersionId &&
                result.processingKind == processingKind &&
                result.operationConditions == operationConditions
        ) {
            "版の親、処理、条件は実行開始時に固定した値と一致しなければならない"
        }
        return transitionTo(ExecutionStatus.SUCCEEDED, result.id)
    }

    /** 実際の処理失敗を確認した当該実行を失敗で終端させる。 */
    fun fail(failureReason: ExecutionFailureReason? = null): JobExecution {
        checkCanFinish()
        return transitionTo(ExecutionStatus.FAILED, nextFailureReason = failureReason)
    }

    /**
     * キャンセル要求を記録した当該実行について、停止確認後に中止で終端させる。
     * 要求の記録だけ、または要求のない停止確認では、この操作を確定できない。
     */
    fun cancelAfterStopConfirmed(): JobExecution {
        checkCanFinish()
        check(cancellationRequested) { "キャンセル要求が記録されていない実行は中止にできない" }
        return transitionTo(ExecutionStatus.CANCELLED)
    }

    /** キャンセル要求のない実行について、停止を確認した後に中断として終端させる。 */
    fun interruptAfterStopConfirmed(): JobExecution {
        checkCanFinish()
        check(!cancellationRequested) { "キャンセル要求済みの実行は中断ではなく中止にする" }
        return transitionTo(ExecutionStatus.INTERRUPTED)
    }

    private fun checkCanFinish() {
        check(!status.isTerminal) { "終端状態の実行は変更できない" }
    }

    private fun transitionTo(
        next: ExecutionStatus,
        nextResultId: ResultId? = null,
        nextCancellationRequested: Boolean = !next.isTerminal && cancellationRequested,
        nextFailureReason: ExecutionFailureReason? = null
    ) = JobExecution(
        id = id,
        jobId = jobId,
        input = input,
        processingKind = processingKind,
        inputVersionId = inputVersionId,
        operationConditions = operationConditions,
        status = next,
        resultId = nextResultId,
        cancellationRequested = nextCancellationRequested,
        failureReason = nextFailureReason
    )

    companion object {
        /** #100 で記録したジョブの固定入力を使って、処理中の実行を作る。 */
        fun start(
            id: ExecutionId,
            job: JobRecord,
            processingKind: ProcessingKind,
            inputVersionId: ResultId?,
            operationConditions: Map<String, String> = emptyMap()
        ) = JobExecution(
            id = id,
            jobId = job.id,
            input = job.input,
            processingKind = processingKind,
            inputVersionId = inputVersionId,
            operationConditions = operationConditions,
            status = ExecutionStatus.RUNNING,
            resultId = null,
            cancellationRequested = false,
            failureReason = null
        )

        /** 永続化された実行状態を読み戻す。フィールド間の不変条件は通常の生成時と同じく検証する。 */
        internal fun restore(
            id: ExecutionId,
            jobId: JobId,
            input: JobInputSnapshot,
            processingKind: ProcessingKind,
            inputVersionId: ResultId?,
            operationConditions: Map<String, String>,
            status: ExecutionStatus,
            resultId: ResultId?,
            cancellationRequested: Boolean,
            failureReason: ExecutionFailureReason? = null
        ) = JobExecution(
            id,
            jobId,
            input,
            processingKind,
            inputVersionId,
            operationConditions,
            status,
            resultId,
            cancellationRequested,
            failureReason
        )
    }
}

/**
 * 実行状態と利用可能な結果を保存する境界。
 *
 * 実ファイルの確定・永続化は行わない。成功時は実行の成功状態と結果を一体として記録し、既存結果を保持する。
 */
interface JobExecutionRepository {
    /** 新しい処理中の実行を保存する。実行IDの重複を受け付けない。 */
    fun saveStarted(execution: JobExecution)

    /** 識別子で実行を取得する。記録がなければnullを返す。 */
    fun findExecutionById(id: ExecutionId): JobExecution?

    /**
     * ジョブに属する実行を開始時刻の古い順に返す。
     * 画面に直近の失敗・中止・中断を返すため、この順序を保つ。
     */
    fun findExecutionsByJobId(jobId: JobId): List<JobExecution>

    /**
     * 状態、キャンセル要求の記録、結果を一体として記録する。
     * expectedStatusが保存済み状態と一致し、保存済み状態が終端前の場合だけ更新する。
     * 成功時は同じ操作で結果を追加し、以前の結果を保持する。それ以外の状態ではresultをnullにする。
     *
     * @throws IllegalStateException 開始記録がない、状態が更新済み、または終端後の場合。
     */
    fun commitOutcome(expectedStatus: ExecutionStatus, execution: JobExecution, result: AvailableResult?)

    /** ジョブに属する成功済みの利用可能な結果を返す。 */
    fun findAvailableResultsByJobId(jobId: JobId): List<AvailableResult>
}

/** 登録済み版の確定出力を、版IDで固定して読み出す保存境界。 */
data class FinalizedResultFile(val outputFormatIdentifier: String?, val contents: ByteArray)

fun interface FinalizedResultReader {
    /**
     * 同じジョブに登録された成功結果の出力を返す。版がなければnullを返す。
     * 現在位置や結果配列の末尾から版を推測しない。
     */
    fun readAvailableResult(jobId: JobId, resultId: ResultId): FinalizedResultFile?
}
