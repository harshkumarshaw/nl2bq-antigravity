# Skill: Add a new table to the demo dataset

Use this when the user asks to add more data, tables, or expand the sample schema.

## Step 1 — Add the data generator to `data/seed_bigquery.py`

```python
def generate_my_table_rows(n: int = 10000) -> list[dict]:
    """Generate n rows for the my_table table."""
    rows = []
    for i in range(n):
        rows.append({
            "field_one": ...,
            "field_two": ...,
            # match the schema exactly
        })
    return rows

MY_TABLE_SCHEMA = [
    bigquery.SchemaField("field_one", "STRING"),
    bigquery.SchemaField("field_two", "INTEGER"),
    # DATE fields that are used for time-filtering should be partitioned (see below)
]
```

In the `seed()` function, add your table to the loop:

```python
("my_table", MY_TABLE_SCHEMA, generate_my_table_rows(10000)),
```

If the table has a DATE column that will be used for filtering, add partitioning:

```python
if table_id == "my_table":
    table.time_partitioning = bigquery.TimePartitioning(field="my_date_column")
    table.clustering_fields = ["most_filtered_col", "second_most_filtered_col"]
```

## Step 2 — Add the SQLite equivalent for local testing

In `tests/local_db.py`, add the table to `LOCAL_SCHEMA`:

```python
LOCAL_SCHEMA["my_table"] = """
    CREATE TABLE IF NOT EXISTS my_table (
        field_one TEXT,
        field_two INTEGER
    )
"""
```

And add sample rows to `LOCAL_SEED_DATA`:

```python
LOCAL_SEED_DATA["my_table"] = [
    {"field_one": "A", "field_two": 1},
    # at least 10 rows so tests are meaningful
]
```

## Step 3 — Re-run the seeder

```bash
# For BigQuery (real):
python data/seed_bigquery.py --project YOUR_PROJECT --dataset nl2bq_demo

# For local SQLite (tests):
python tests/local_db.py --reset
```

## Step 4 — Test that the schema agent picks it up

```bash
python -c "
from tools.bigquery_tool import BigQueryTool
bq = BigQueryTool('YOUR_PROJECT', 'nl2bq_demo')
print(bq.get_schema())
"
```

Your new table should appear in the output. The schema is passed verbatim to Claude, so good column names and a comment explaining what the table contains will improve query quality.

## Step 5 — Add example prompts for the new table

In `app.py`, add at least one example prompt that exercises the new table so users can discover it:

```python
examples = [
    # ... existing examples ...
    "Show me [something from my_table] for last quarter",
]
```
