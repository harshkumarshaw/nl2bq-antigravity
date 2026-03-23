"""
Seed script — creates sample datasets in BigQuery for the NL2BQ demo.
Run once: python data/seed_bigquery.py --project YOUR_PROJECT_ID --dataset nl2bq_demo
"""

import argparse
import random
from datetime import date, timedelta
from google.cloud import bigquery

CATEGORIES = ["Electronics", "Clothing", "Food & Beverage", "Home & Garden", "Sports", "Books", "Toys", "Automotive"]
REGIONS = ["North", "South", "East", "West", "Central"]
SALES_REPS = [f"Rep_{i:02d}" for i in range(1, 21)]
PRODUCTS = {
    "Electronics":    [("Laptop Pro", 1200), ("Wireless Earbuds", 89), ("Smart Watch", 299), ("Tablet", 499)],
    "Clothing":       [("Winter Jacket", 149), ("Running Shoes", 79), ("Formal Suit", 299), ("Casual Tee", 25)],
    "Food & Beverage":[("Organic Coffee", 22), ("Protein Bars", 35), ("Green Tea Box", 18), ("Olive Oil", 28)],
    "Home & Garden":  [("Air Purifier", 199), ("Garden Hose", 45), ("LED Bulbs Pack", 29), ("Sofa Cover", 59)],
    "Sports":         [("Yoga Mat", 39), ("Dumbbells Set", 89), ("Cycling Helmet", 69), ("Tennis Racket", 119)],
    "Books":          [("Python Cookbook", 45), ("Business Strategy", 35), ("Fiction Novel", 18), ("Atlas", 55)],
    "Toys":           [("LEGO Set", 79), ("Board Game", 35), ("RC Car", 59), ("Puzzle 1000pc", 25)],
    "Automotive":     [("Car Polish Kit", 39), ("Dash Cam", 149), ("Floor Mats", 55), ("Jump Starter", 89)],
}


def random_date(start: date, end: date) -> date:
    return start + timedelta(days=random.randint(0, (end - start).days))


def generate_sales_rows(n: int = 50000) -> list[dict]:
    rows = []
    start = date(2023, 1, 1)
    end = date(2024, 12, 31)
    for _ in range(n):
        cat = random.choice(CATEGORIES)
        product, base_price = random.choice(PRODUCTS[cat])
        qty = random.randint(1, 20)
        discount = round(random.uniform(0, 0.3), 2)
        unit_price = round(base_price * (1 - discount), 2)
        rows.append({
            "sale_date":    str(random_date(start, end)),
            "category":     cat,
            "product":      product,
            "region":       random.choice(REGIONS),
            "sales_rep":    random.choice(SALES_REPS),
            "quantity":     qty,
            "unit_price":   unit_price,
            "discount_pct": discount,
            "revenue":      round(unit_price * qty, 2),
            "cost":         round(base_price * 0.6 * qty, 2),
        })
    return rows


def generate_customer_rows(n: int = 5000) -> list[dict]:
    rows = []
    start = date(2022, 1, 1)
    end = date(2024, 12, 31)
    for i in range(n):
        rows.append({
            "customer_id":  f"CUST_{i+1:05d}",
            "segment":      random.choice(["Enterprise", "SMB", "Consumer"]),
            "region":       random.choice(REGIONS),
            "signup_date":  str(random_date(start, end)),
            "total_orders": random.randint(1, 200),
            "lifetime_value": round(random.uniform(50, 15000), 2),
            "is_active":    random.choice([True, True, True, False]),
        })
    return rows


SALES_SCHEMA = [
    bigquery.SchemaField("sale_date",    "DATE"),
    bigquery.SchemaField("category",     "STRING"),
    bigquery.SchemaField("product",      "STRING"),
    bigquery.SchemaField("region",       "STRING"),
    bigquery.SchemaField("sales_rep",    "STRING"),
    bigquery.SchemaField("quantity",     "INTEGER"),
    bigquery.SchemaField("unit_price",   "FLOAT"),
    bigquery.SchemaField("discount_pct", "FLOAT"),
    bigquery.SchemaField("revenue",      "FLOAT"),
    bigquery.SchemaField("cost",         "FLOAT"),
]

CUSTOMER_SCHEMA = [
    bigquery.SchemaField("customer_id",    "STRING"),
    bigquery.SchemaField("segment",        "STRING"),
    bigquery.SchemaField("region",         "STRING"),
    bigquery.SchemaField("signup_date",    "DATE"),
    bigquery.SchemaField("total_orders",   "INTEGER"),
    bigquery.SchemaField("lifetime_value", "FLOAT"),
    bigquery.SchemaField("is_active",      "BOOLEAN"),
]


def seed(project: str, dataset_id: str):
    client = bigquery.Client(project=project)
    dataset_ref = bigquery.Dataset(f"{project}.{dataset_id}")
    dataset_ref.location = "US"
    client.create_dataset(dataset_ref, exists_ok=True)
    print(f"Dataset {dataset_id} ready.")

    for table_id, schema, rows in [
        ("sales", SALES_SCHEMA, generate_sales_rows(50000)),
        ("customers", CUSTOMER_SCHEMA, generate_customer_rows(5000)),
    ]:
        table_ref = f"{project}.{dataset_id}.{table_id}"
        table = bigquery.Table(table_ref, schema=schema)

        if table_id == "sales":
            table.time_partitioning = bigquery.TimePartitioning(field="sale_date")
            table.clustering_fields = ["category", "region"]

        client.create_table(table, exists_ok=True)
        errors = client.insert_rows_json(table_ref, rows)
        if errors:
            print(f"Errors inserting {table_id}: {errors[:3]}")
        else:
            print(f"  Inserted {len(rows):,} rows into {table_id}.")

    print("\nSeeding complete. Tables: sales, customers")
    print(f"Dataset: {project}.{dataset_id}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True)
    parser.add_argument("--dataset", default="nl2bq_demo")
    args = parser.parse_args()
    seed(args.project, args.dataset)
