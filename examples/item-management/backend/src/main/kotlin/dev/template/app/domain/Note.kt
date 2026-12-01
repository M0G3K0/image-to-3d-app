package dev.template.app.domain
import java.util.UUID

object NoteName {
    private val grapheme = java.util.regex.Pattern.compile("\\X")

    // ECMAScript の trim と同じ空白を前後から除く。
    fun normalize(value: String): String = value.trim { c ->
        c in '\u0009'..'\u000D' || c == '\u0020' || c == '\u00A0' || c == '\u1680' ||
            c in '\u2000'..'\u200A' || c == '\u2028' || c == '\u2029' || c == '\u202F' ||
            c == '\u205F' || c == '\u3000' || c == '\uFEFF'
    }
    fun isValid(value: String): Boolean {
        val normalized = normalize(value)
        return normalized.isNotEmpty() && grapheme.matcher(normalized).results().limit(201).count() <= 200
    }
}

/**
 * 名前と完了状態を持つ項目の集約。
 * 名前は前後の空白を除いた後、書記素クラスタで1〜200文字である。
 * 空白だけの名前と200文字を超える名前は受け付けない。
 * 生成時に検証するが、直接コンストラクタに渡した名前は正規化しない。
 *
 * @property id 項目を識別する ID。
 * @property content 項目の名前。登録・名前変更の操作では前後の空白を除く。
 * @property completed 完了状態。true は完了、false は未完了を表す。
 * @throws IllegalArgumentException 名前が条件を満たさない場合。
 */
data class Note(val id: UUID, val content: String, val completed: Boolean = false) {
    init { require(NoteName.isValid(content)) { "Content must contain 1 to 200 characters" } }
    /**
     * 名前を変更した項目を返す。ID と完了状態は維持する。
     * @param content 新しい名前。前後の空白を除いた後に1〜200文字であること。
     * @throws IllegalArgumentException 名前が空白のみか、200文字を超える場合。
     */
    fun rename(content: String): Note = copy(content = NoteName.normalize(content))
    /** 完了状態にした項目を返す。既に完了していても受け付け、ID と名前を維持する。 */
    fun complete(): Note = copy(completed = true)
    /** 未完了にした項目を返す。既に未完了でも受け付け、ID と名前を維持する。 */
    fun reopen(): Note = copy(completed = false)
    companion object {
        /**
         * 新しい ID を割り当て、未完了の項目を作る。名前の前後の空白は除く。
         * @param content 項目の名前。前後の空白を除いた後に1〜200文字であること。
         * @throws IllegalArgumentException 名前が空白のみか、200文字を超える場合。
         */
        fun create(content: String) = Note(UUID.randomUUID(), NoteName.normalize(content))
    }
}
interface NoteRepository {
    fun save(note: Note): Note
    fun updateContent(id: UUID, content: String): Note?
    fun updateCompleted(id: UUID, completed: Boolean): Note?
    fun deleteIncomplete(id: UUID): Boolean
    fun findById(id: UUID): Note?
    fun findAll(): List<Note>
}
