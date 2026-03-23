"""
Local SQLite database for offline testing.
Mirrors the BigQuery schema exactly so tests run without GCP credentials.

Usage:
    python tests/local_db.py --reset   # wipe and re-seed
    python tests/local_db.py --show    # print row counts
"""

from __future__ import annotations
import argparse
import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

DB_PATH = Path(__file__).parent / "fixtures" / "test.db"

# ---------------------------------------------------------------------------
# Schema — mirrors BigQuery exactly (minus partitioning metadata)
# ---------------------------------------------------------------------------
LOCAL_SCHEMA = {
    "sales": """
        CREATE TABLE IF NOT EXISTS sales (
            sale_date    TEXT,
            category     TEXT,
            product      TEXT,
            region       TEXT,
            sales_rep    TEXT,
            quantity     INTEGER,
            unit_price   REAL,
            discount_pct REAL,
            revenue      REAL,
            cost         REAL
        )
    """,
    "customers": """
        CREATE TABLE IF NOT EXISTS customers (
            customer_id    TEXT,
            segment        TEXT,
            region         TEXT,
            signup_date    TEXT,
            total_orders   INTEGER,
            lifetime_value REAL,
            is_active      INTEGER
        )
    """,
}

# ---------------------------------------------------------------------------
# Seed data generators
# ---------------------------------------------------------------------------
CATEGORIES = ["Electronics", "Clothing", "Food & Beverage", "Home & Garden", "Sports", "Books"]
REGIONS = ["North", "South", "East", "West", "Central"]
PRODUCTS = {
    "Electronics":    [("Laptop Pro", 1200), ("Wireless Earbuds", 89)],
    "Clothing":       [("Winter Jacket", 149), ("Running Shoes", 79)],
    "Food & Beverage":[("Organic Coffee", 22), ("Protein Bars", 35)],
    "Home & Garden":  [("Air Purifier", 199), ("Garden Hose", 45)],
    "Sports":         [("Yoga Mat", 39), ("Dumbbells Set", 89)],
    "Books":          [("Python Cookbook", 45), ("Business Strategy", 35)],
}


def _random_date(start: date, end: date) -> str:
    return str(start + timedelta(days=random.randint(0, (end - start).days)))


def _generate_sales(n: int = 2000) -> list[dict]:
    rows = []
    start, end = date(2023, 1, 1), date(2024, 12, 31)
    reps = [f"Rep_{i:02d}" for i in range(1, 11)]
    for _ in range(n):
        cat = random.choice(CATEGORIES)
        product, base = random.choice(PRODUCTS[cat])
        qty = random.randint(1, 20)
        disc = round(random.uniform(0, 0.3), 2)
        price = round(base * (1 - disc), 2)
        rows.append({
            "sale_date":    _random_date(start, end),
            "category":     cat,
            "product":      product,
            "region":       random.choice(REGIONS),
            "sales_rep":    random.choice(reps),
            "quantity":     qty,
            "unit_price":   price,
            "discount_pct": disc,
            "revenue":      round(price * qty, 2),
            "cost":         round(base * 0.6 * qty, 2),
        })
    return rows


def _generate_customers(n: int = 500) -> list[dict]:
    rows = []
    start, end = date(2022, 1, 1), date(2024, 12, 31)
    for i in range(n):
        rows.append({
            "customer_id":    f"CUST_{i+1:05d}",
            "segment":        random.choice(["Enterprise", "SMB", "Consumer"]),
            "region":         random.choice(REGIONS),
            "signup_date":    _random_date(start, end),
            "total_orders":   random.randint(1, 200),
            "lifetime_value": round(random.uniform(50, 15000), 2),
            "is_active":      random.choice([1, 1, 1, 0]),
        })
    return rows


# ---------------------------------------------------------------------------
# DB management
# ---------------------------------------------------------------------------
def get_connection(db_path: Path = DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    return conn


def reset_db(db_path: Path = DB_PATH) -> None:
    """Drop and recreate all tables, then seed with fresh data."""
    conn = get_connection(db_path)
    for table in LOCAL_SCHEMA:
        conn.execute(f"DROP TABLE IF EXISTS {table}")
    for ddl in LOCAL_SCHEMA.values():
        conn.execute(ddl)
    conn.commit()

    sales = _generate_sales(2000)
    for row in sales:
        conn.execute(
            "INSERT INTO sales VALUES (:sale_date,:category,:product,:region,:sales_rep,:quantity,:unit_price,:discount_pct,:revenue,:cost)",
            row,
        )

    customers = _generate_customers(500)
    for row in customers:
        conn.execute(
            "INSERT INTO customers VALUES (:customer_id,:segment,:region,:signup_date,:total_orders,:lifetime_value,:is_active)",
            row,
        )

    conn.commit()
    conn.close()
    print(f"DB seeded at {db_path}: {len(sales)} sales, {len(customers)} customers.")


def show_counts(db_path: Path = DB_PATH) -> None:
    conn = get_connection(db_path)
    for table in LOCAL_SCHEMA:
        count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        print(f"  {table}: {count:,} rows")
    conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true")
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    if args.reset:
        reset_db()
    if args.show:
        show_counts()
    if not args.reset and not args.show:
        parser.print_help()
