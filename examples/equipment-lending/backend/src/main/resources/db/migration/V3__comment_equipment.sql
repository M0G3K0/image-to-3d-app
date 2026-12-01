COMMENT ON TABLE equipment IS '備品と現在の貸出状態を保存する';
COMMENT ON COLUMN equipment.id IS '備品を識別するID';
COMMENT ON COLUMN equipment.name IS '備品の名前。登録時にサーバーで前後の空白を除き検証する';
COMMENT ON COLUMN equipment.borrower IS '現在の借り手の名前。利用可能な場合はnull';
COMMENT ON COLUMN equipment.loan_id IS '現在の貸出を識別するID。利用可能な場合はnull';
