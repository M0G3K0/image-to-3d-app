CREATE TABLE equipment (
    id uuid PRIMARY KEY,
    name text NOT NULL CHECK (length(trim(name)) > 0),
    borrower text,
    loan_id uuid,
    CONSTRAINT loan_complete CHECK ((borrower IS NULL AND loan_id IS NULL) OR
        (borrower IS NOT NULL AND length(trim(borrower)) > 0 AND loan_id IS NOT NULL))
);
