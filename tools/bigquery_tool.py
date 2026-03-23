"""
BigQuery tool — used by agents to interact with BigQuery.
Handles schema fetching, dry-run validation, and query execution.
"""

from __future__ import annotations
import os
from dataclasses import dataclass
from typing import Any
import pandas as pd
from google.cloud import bigquery
from google.api_core.exceptions import GoogleAPIError


@dataclass
class DryRunResult:
    ok: bool
    bytes_processed: int
    gb_processed: float
    estimated_cost_usd: float
    error: str | None = None


@dataclass
class QueryResult:
    ok: bool
    df: pd.DataFrame | None
    bytes_processed: int
    gb_processed: float
    elapsed_ms: int
    error: str | None = None


class BigQueryTool:
    # BigQuery on-demand pricing: $6.25 per TB
    PRICE_PER_TB = 6.25
    MAX_GB_DEFAULT = 100.0

    def __init__(self, project: str, dataset: str, max_gb: float = MAX_GB_DEFAULT):
        self.project = project
        self.dataset = dataset
        self.max_gb = max_gb
        self.client = bigquery.Client(project=project)

    # ------------------------------------------------------------------
    # Schema
    # ------------------------------------------------------------------
    def get_schema(self, table: str | None = None) -> str:
        """Return schema as a formatted string for the LLM prompt."""
        if table:
            tables = [table]
        else:
            tables = [t.table_id for t in self.client.list_tables(f"{self.project}.{self.dataset}")]

        lines = []
        for tbl in tables:
            ref = f"{self.project}.{self.dataset}.{tbl}"
            bq_table = self.client.get_table(ref)
            lines.append(f"TABLE: `{self.project}.{self.dataset}.{tbl}`")

            if bq_table.time_partitioning:
                lines.append(f"  PARTITIONED BY: {bq_table.time_partitioning.field} (use WHERE clause on this column to reduce cost)")
            if bq_table.clustering_fields:
                lines.append(f"  CLUSTERED BY: {', '.join(bq_table.clustering_fields)}")

            lines.append("  COLUMNS:")
            for field in bq_table.schema:
                lines.append(f"    {field.name}  {field.field_type}  {field.mode}")
            lines.append("")
        return "\n".join(lines)

    def get_table_sample(self, table: str, limit: int = 3) -> pd.DataFrame:
        """Return a few sample rows so the LLM understands data shape."""
        query = f"SELECT * FROM `{self.project}.{self.dataset}.{table}` LIMIT {limit}"
        return self.client.query(query).to_dataframe()

    # ------------------------------------------------------------------
    # Dry run
    # ------------------------------------------------------------------
    def dry_run(self, sql: str) -> DryRunResult:
        """Estimate cost without running the query."""
        job_config = bigquery.QueryJobConfig(dry_run=True, use_query_cache=False)
        try:
            job = self.client.query(sql, job_config=job_config)
            gb = job.total_bytes_processed / 1e9
            cost = (gb / 1000) * self.PRICE_PER_TB
            return DryRunResult(
                ok=gb <= self.max_gb,
                bytes_processed=job.total_bytes_processed,
                gb_processed=round(gb, 4),
                estimated_cost_usd=round(cost, 6),
                error=None if gb <= self.max_gb else f"Query scans {gb:.2f} GB, exceeds limit of {self.max_gb} GB",
            )
        except GoogleAPIError as e:
            return DryRunResult(ok=False, bytes_processed=0, gb_processed=0, estimated_cost_usd=0, error=str(e))

    # ------------------------------------------------------------------
    # Execute
    # ------------------------------------------------------------------
    def execute(self, sql: str) -> QueryResult:
        """Run query and return results as a DataFrame."""
        import time
        job_config = bigquery.QueryJobConfig(use_query_cache=True)
        try:
            start = time.time()
            job = self.client.query(sql, job_config=job_config)
            df = job.to_dataframe()
            elapsed = int((time.time() - start) * 1000)
            gb = (job.total_bytes_processed or 0) / 1e9
            return QueryResult(
                ok=True,
                df=df,
                bytes_processed=job.total_bytes_processed or 0,
                gb_processed=round(gb, 4),
                elapsed_ms=elapsed,
            )
        except GoogleAPIError as e:
            return QueryResult(ok=False, df=None, bytes_processed=0, gb_processed=0, elapsed_ms=0, error=str(e))

    # ------------------------------------------------------------------
    # Cache (Phase 3 — materialised view logging)
    # ------------------------------------------------------------------
    def log_query(self, natural_language: str, sql: str, gb: float, elapsed_ms: int):
        """Log successful queries for Phase 3 self-improvement."""
        import json, hashlib
        from datetime import datetime
        table_ref = f"{self.project}.{self.dataset}.query_log"
        rows = [{
            "logged_at": datetime.utcnow().isoformat(),
            "nl_hash": hashlib.md5(natural_language.encode()).hexdigest(),
            "natural_language": natural_language,
            "sql": sql,
            "gb_scanned": gb,
            "elapsed_ms": elapsed_ms,
        }]
        try:
            schema = [
                bigquery.SchemaField("logged_at", "TIMESTAMP"),
                bigquery.SchemaField("nl_hash", "STRING"),
                bigquery.SchemaField("natural_language", "STRING"),
                bigquery.SchemaField("sql", "STRING"),
                bigquery.SchemaField("gb_scanned", "FLOAT"),
                bigquery.SchemaField("elapsed_ms", "INTEGER"),
            ]
            table = bigquery.Table(table_ref, schema=schema)
            self.client.create_table(table, exists_ok=True)
            self.client.insert_rows_json(table_ref, rows)
        except Exception:
            pass  # non-critical
