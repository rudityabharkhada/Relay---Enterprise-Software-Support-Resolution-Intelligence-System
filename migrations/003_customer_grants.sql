CREATE TABLE relay_customer_grants (
    issuer TEXT NOT NULL,
    subject TEXT NOT NULL,
    customer_id INTEGER NOT NULL REFERENCES customers(customer_id) ON DELETE CASCADE,
    PRIMARY KEY (issuer, subject, customer_id),
    FOREIGN KEY (issuer, subject) REFERENCES relay_identities(issuer, subject) ON DELETE CASCADE
);
