CREATE TABLE relay_identities (
    issuer TEXT NOT NULL,
    subject TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('viewer','operator')),
    customer_id INTEGER NOT NULL REFERENCES customers(customer_id),
    PRIMARY KEY (issuer, subject)
);
ALTER TABLE sessions ADD COLUMN issuer TEXT;
ALTER TABLE sessions ADD COLUMN subject TEXT;
