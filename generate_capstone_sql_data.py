import random
from datetime import datetime, timedelta
import argparse
import os
import sqlite3

# ---------- CONFIG ----------
NUM_CUSTOMERS = 120
NUM_TICKETS = 1000
NUM_INCIDENTS = 50
NUM_ARTICLES = 120

# ----------------------------

def random_date(start_year=2023, end_year=2026):
    start = datetime(start_year, 1, 1)
    end = datetime(end_year, 12, 31)
    return start + timedelta(days=random.randint(0, (end - start).days))

def random_recent_datetime():
    now = datetime.now()
    return now - timedelta(days=random.randint(0, 180),
                           hours=random.randint(0, 23))

def determine_escalation(severity, sla):
    if severity == "Critical":
        return True
    if severity == "High" and sla == "Priority":
        return True
    return False

def populate(conn, sqlite=False):
    cur = conn.cursor()
    def execute(statement, values):
        return cur.execute(statement.replace("%s","?") if sqlite else statement,values)


    customer_ids = []

    # -------- Customers --------
    for i in range(NUM_CUSTOMERS):
        execute("""
            INSERT INTO customers
            (company_name, subscription_tier, account_status,
             sla_level, renewal_date, region, created_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s)
            RETURNING customer_id
        """, (
            f"Company_{i}",
            random.choice(["Free", "Standard", "Premium", "Enterprise"]),
            random.choice(["Active", "Suspended", "Trial", "Cancelled"]),
            random.choice(["Basic", "Enhanced", "Priority"]),
            random_date(2025, 2026),
            random.choice(["US", "EU", "APAC", "MEA"]),
            random_date(2023, 2024)
        ))
        customer_ids.append(cur.fetchone()[0])

    # -------- Support Tickets --------
    for _ in range(NUM_TICKETS):
        customer_id = random.choice(customer_ids)
        severity = random.choice(["Low", "Medium", "High", "Critical"])
        sla = random.choice(["Basic", "Enhanced", "Priority"])
        escalation = determine_escalation(severity, sla)

        created = random_recent_datetime()
        resolved = None
        status = random.choice(["Open", "In Progress", "Resolved"])

        if status == "Resolved":
            resolved = created + timedelta(hours=random.randint(2, 72))

        execute("""
            INSERT INTO support_tickets
            (customer_id, issue_category, severity_level,
             ticket_status, created_at, resolved_at,
             assigned_team, escalation_flag)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
        """, (
            customer_id,
            random.choice([
                "Usage",
                "Integration",
                "Billing",
                "Performance",
                "Security"
            ]),
            severity,
            status,
            created,
            resolved,
            random.choice(["L1", "L2", "Engineering", "Security"]),
            escalation
        ))

    # -------- Incident Logs --------
    for _ in range(NUM_INCIDENTS):
        start_time = random_recent_datetime()
        end_time = None
        resolution_status = random.choice(["Open", "Investigating", "Resolved"])

        if resolution_status == "Resolved":
            end_time = start_time + timedelta(hours=random.randint(1, 48))

        severity = random.choice(["Medium", "High", "Critical"])
        escalation_flag = severity == "Critical"

        execute("""
            INSERT INTO incident_logs
            (incident_type, severity, affected_region,
             start_time, end_time, resolution_status,
             root_cause, escalation_flag)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
        """, (
            random.choice([
                "Outage",
                "API Failure",
                "Data Loss",
                "Security Alert"
            ]),
            severity,
            random.choice(["US", "EU", "APAC", "MEA"]),
            start_time,
            end_time,
            resolution_status,
            "Synthetic generated incident root cause",
            escalation_flag
        ))

    # -------- Knowledge Articles --------
    for i in range(NUM_ARTICLES):
        execute("""
            INSERT INTO knowledge_article_usage
            (article_title, product_version, category,
             last_updated, known_issue_flag, internal_confidence_score)
            VALUES (%s,%s,%s,%s,%s,%s)
        """, (
            f"Article_{i}_Troubleshooting_Guide",
            random.choice(["v1.0", "v2.1", "v3.0", "v3.2"]),
            random.choice([
                "Installation",
                "Configuration",
                "API",
                "Security"
            ]),
            random_date(2024, 2026),
            random.choice([True, False]),
            round(random.uniform(0.70, 0.99), 2)
        ))

    conn.commit()
    cur.close()


    print("Enterprise Support dataset generated successfully.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--sqlite", help="Create a new isolated Relay benchmark database")
    args = parser.parse_args()
    random.seed(42)
    if args.sqlite:
        from pathlib import Path
        from storage import initialize
        path=Path(args.sqlite)
        path.touch(exist_ok=False)
        os.environ["SUPPORT_DB"]=str(path)
        initialize()
        connection=sqlite3.connect(path)
    else:
        import psycopg
        target = os.getenv("SUPPORT_DB", "")
        if not target.startswith(("postgresql://", "postgres://")):
            parser.error("Set SUPPORT_DB to an initialized PostgreSQL database URI or use --sqlite")
        connection = psycopg.connect(target)
    try:
        populate(connection,bool(args.sqlite))
    finally:
        connection.close()