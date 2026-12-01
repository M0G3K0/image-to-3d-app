package dev.template.app.domain

import java.util.UUID

/** 貸出状態が操作の前提に合わない場合。 */
class InvalidLoanState : RuntimeException()

/**
 * 貸出状態を持つ備品の集約。
 * 名前と借り手は、前後の空白を除いて1〜200コードポイントである。
 * 利用可能な備品は借り手と貸出IDがともにnullで、貸出中は両方が存在する。
 * コンストラクタとcopyは状態を検証するが、遷移の順序や正規化は強制しない。
 * 状態変更には操作メソッドを使う。
 *
 * @property id 備品を識別するID。
 * @property name 備品の名前。生成の入口で前後の空白を除く。
 * @property borrower 借り手の名前。利用可能な場合はnull。
 * @property loanId 現在の貸出を識別するID。利用可能な場合はnull。
 * @throws IllegalArgumentException 名前や貸出状態が条件を満たさない場合。
 */
data class Equipment(val id: UUID, val name: String, val borrower: String?, val loanId: UUID?) {
    init {
        validName(name)
        require((borrower == null) == (loanId == null)) { "借り手と貸出IDは両方必要です" }
        if (borrower != null) validName(borrower)
    }

    /** 利用可能な備品の名前を正規化して変更する。貸出中は失敗する。 */
    fun rename(name: String): Equipment {
        val normalized = validName(name)
        if (loanId != null) throw InvalidLoanState()
        return copy(name = normalized)
    }

    /**
     * 利用可能な備品から貸出後の候補を作る。DBは更新しない。
     * 貸出の確定には保存側の条件付き更新が必要である。
     * @param borrower 借り手。前後の空白を除いた後に1〜200コードポイントであること。
     * @return 正規化した借り手と新しい貸出IDを持つ候補。
     * @throws IllegalArgumentException 借り手の名前が条件を満たさない場合。
     * @throws InvalidLoanState 既に貸出中の場合。
     */
    fun lend(borrower: String): Equipment {
        val normalized = validName(borrower)
        if (loanId != null) throw InvalidLoanState()
        return copy(borrower = normalized, loanId = UUID.randomUUID())
    }

    /**
     * 指定された貸出の返却後の候補を作る。DBは更新しない。
     * @param loanId 現在の貸出ID。
     * @return 借り手と貸出IDがnullの候補。
     * @throws InvalidLoanState 貸出IDが現在の貸出と一致しない場合。
     */
    fun returnLoan(loanId: UUID): Equipment {
        if (this.loanId != loanId) throw InvalidLoanState()
        return copy(borrower = null, loanId = null)
    }

    companion object {
        /**
         * 名前の前後の空白を除き、利用可能な新しい備品を作る。
         * @param name 備品名。空白を除いた後に1〜200コードポイントであること。
         * @return 新しいIDを持つ利用可能な備品。
         * @throws IllegalArgumentException 名前が条件を満たさない場合。
         */
        fun create(name: String) = Equipment(UUID.randomUUID(), validName(name), null, null)
    }
}

/** 前後の空白を除き、1〜200コードポイントの名前を返す。 */
fun validName(value: String): String {
    val name = value.trim()
    require(name.isNotEmpty() && name.codePointCount(0, name.length) <= 200) { "名前は1〜200文字で入力してください" }
    return name
}

interface EquipmentRepository {
    fun list(): List<Equipment>
    fun create(equipment: Equipment): Equipment
    fun findById(id: UUID): Equipment?
    /** 利用可能な備品の名前を更新し、保存後の状態を返す。条件に合う行がなければnull。 */
    fun renameIfAvailable(id: UUID, name: String): Equipment?
    /** 利用可能な備品を更新し、保存後の状態を返す。条件に合う行がなければnull。 */
    fun lendIfAvailable(id: UUID, borrower: String, loanId: UUID): Equipment?
    /** 貸出IDが一致する備品を返却し、保存後の状態を返す。条件に合う行がなければnull。 */
    fun returnIfLoanMatches(id: UUID, loanId: UUID): Equipment?
}
