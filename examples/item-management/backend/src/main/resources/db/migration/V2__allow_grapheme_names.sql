-- 一つの見た目の文字が複数のコードポイントから成るため、DBの文字数制限を外す。
ALTER TABLE notes ALTER COLUMN content TYPE TEXT;
