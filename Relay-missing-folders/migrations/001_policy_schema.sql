CREATE TABLE policy_documents (
    policy_id TEXT PRIMARY KEY NOT NULL,
    source_file TEXT NOT NULL UNIQUE,
    version TEXT,
    effective_date DATE
);

CREATE TABLE policy_sla_response (
    policy_id TEXT NOT NULL REFERENCES policy_documents(policy_id),
    sla_level TEXT NOT NULL,
    severity_level TEXT NOT NULL CHECK (severity_level IN ('Critical','High','Medium','Low')),
    first_response_minutes INTEGER NOT NULL CHECK (first_response_minutes > 0),
    source_page INTEGER NOT NULL CHECK (source_page > 0),
    PRIMARY KEY (policy_id, sla_level, severity_level)
);

CREATE TABLE policy_escalation_rules (
    policy_id TEXT NOT NULL REFERENCES policy_documents(policy_id),
    trigger_code TEXT NOT NULL,
    trigger_condition TEXT NOT NULL,
    required_action TEXT NOT NULL,
    sla_threshold_percent INTEGER CHECK (sla_threshold_percent BETWEEN 1 AND 100),
    action_within_minutes INTEGER CHECK (action_within_minutes >= 0),
    source_page INTEGER NOT NULL CHECK (source_page > 0),
    PRIMARY KEY (policy_id, trigger_code)
);

CREATE TABLE policy_security_response (
    policy_id TEXT NOT NULL REFERENCES policy_documents(policy_id),
    severity_level TEXT NOT NULL CHECK (severity_level IN ('Critical','High','Medium','Low')),
    response_under_minutes INTEGER NOT NULL CHECK (response_under_minutes > 0),
    total_patch_under_hours INTEGER NOT NULL CHECK (total_patch_under_hours > 0),
    response_source_page INTEGER NOT NULL CHECK (response_source_page > 0),
    patch_source_page INTEGER NOT NULL CHECK (patch_source_page > 0),
    PRIMARY KEY (policy_id, severity_level)
);

INSERT INTO policy_documents VALUES
    ('support_sla', 'SLA_Support_Operation_Policy.pdf', NULL, NULL),
    ('security_response', 'Security_Vulnerability_Response_Policy.pdf', '2.1', '2026-01-01');

INSERT INTO policy_sla_response VALUES
    ('support_sla','Basic','Critical',240,1),
    ('support_sla','Basic','High',480,1),
    ('support_sla','Basic','Medium',1440,1),
    ('support_sla','Basic','Low',2880,1),
    ('support_sla','Enhanced','Critical',60,1),
    ('support_sla','Enhanced','High',240,1),
    ('support_sla','Enhanced','Medium',480,1),
    ('support_sla','Enhanced','Low',1440,1),
    ('support_sla','Priority','Critical',30,1),
    ('support_sla','Priority','High',60,1),
    ('support_sla','Priority','Medium',240,1),
    ('support_sla','Priority','Low',480,1),
    ('support_sla','Enterprise','Critical',15,1),
    ('support_sla','Enterprise','High',30,1),
    ('support_sla','Enterprise','Medium',120,1),
    ('support_sla','Enterprise','Low',240,1);

INSERT INTO policy_escalation_rules VALUES
    ('support_sla','time_elapsed','SLA breach imminent','Auto-escalate to next tier',80,NULL,3),
    ('support_sla','severity_upgrade','Issue becomes more severe during resolution','Reassign to appropriate queue',NULL,NULL,3),
    ('support_sla','customer_request','Customer explicitly requests escalation','Manager review',NULL,60,3),
    ('support_sla','complex_issue','Requires specialized expertise','Engage subject matter expert',NULL,NULL,3),
    ('support_sla','no_progress','No meaningful update for the threshold share of the SLA','Supervisor intervention',50,NULL,3),
    ('support_sla','vip_customer','Enterprise tier or strategic account','Notify technical account manager immediately',NULL,0,3);

INSERT INTO policy_security_response VALUES
    ('security_response','Critical',15,8,1,2),
    ('security_response','High',60,36,1,2),
    ('security_response','Medium',1440,168,1,2),
    ('security_response','Low',10080,720,1,2);
