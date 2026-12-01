COMMENT ON TABLE notes IS '項目の名前と完了状態を保存する';
COMMENT ON COLUMN notes.id IS '項目を識別するID';
COMMENT ON COLUMN notes.content IS '項目の名前。画面とサーバーで前後の空白を除いた後、見た目の文字で1〜200文字を検証する';
COMMENT ON COLUMN notes.completed IS '完了状態。trueは完了、falseは未完了';
COMMENT ON COLUMN notes.created_at IS '項目を登録した日時。タイムゾーン付き';
