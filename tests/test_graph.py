"""
Pytest test suite for NL2BQ.
Run: pytest tests/ -v

Tests are designed to run WITHOUT GCP credentials or an Anthropic API key.
Agent nodes that call Claude or BigQuery are tested with mocks.
"""

from __future__ import annotations
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def make_test_state(**overrides) -> dict:
    """Return a minimal valid AgentState for testing individual nodes."""
    base = {
        "user_prompt":    "Show me revenue by category last quarter",
        "project":        "test-project",
        "dataset":        "test-dataset",
        "max_gb":         100.0,
        "schema":         "TABLE: `test-project.test-dataset.sales`\n  COLUMNS:\n    sale_date DATE\n    category STRING\n    revenue FLOAT\n",
        "sample_data":    "sale_date  category  revenue\n2024-01-15 Electronics 1200.0",
        "generated_sql":  "SELECT category, SUM(revenue) AS total_revenue FROM `test-project.test-dataset.sales` WHERE sale_date >= '2024-01-01' GROUP BY category ORDER BY total_revenue DESC LIMIT 10000",
        "dry_run":        None,
        "retry_count":    0,
        "retry_feedback": "",
        "query_result":   None,
        "summary":        "",
        "error":          None,
        "steps":          [],
    }
    base.update(overrides)
    return base


# ---------------------------------------------------------------------------
# Rate limiter tests
# ---------------------------------------------------------------------------
class TestRateLimiter:
    """Tests for middleware/rate_limiter.py"""

    @pytest.fixture
    def rl(self, tmp_path):
        from middleware.rate_limiter import RateLimiter, RATE_LIMITS
        # Use temp dir so tests don't interfere with real DB
        db = tmp_path / "test_rl.db"
        return RateLimiter(db_path=db, limits={
            "per_user_per_minute": 3,
            "per_user_per_hour":   10,
            "global_per_day":      20,
        })

    def test_allows_requests_within_limit(self, rl):
        for _ in range(3):
            rl.check_and_record("user1")  # should not raise

    def test_blocks_per_user_per_minute(self, rl):
        from middleware.rate_limiter import RateLimitExceeded
        for _ in range(3):
            rl.check_and_record("user1")
        with pytest.raises(RateLimitExceeded) as exc:
            rl.check_and_record("user1")
        assert "per_user_per_minute" in str(exc.value)

    def test_different_users_independent(self, rl):
        for _ in range(3):
            rl.check_and_record("user1")
        # user2 should still be fine
        rl.check_and_record("user2")

    def test_global_limit_blocks_all_users(self, rl):
        from middleware.rate_limiter import RateLimitExceeded
        # Use limit=20, distribute across users to avoid per-user-per-minute (3)
        for i in range(20):
            rl.check_and_record(f"user{i}")
        with pytest.raises(RateLimitExceeded) as exc:
            rl.check_and_record("new_user")
        assert "global_per_day" in str(exc.value)

    def test_reset_user(self, rl):
        from middleware.rate_limiter import RateLimitExceeded
        for _ in range(3):
            rl.check_and_record("user1")
        rl.reset_user("user1")
        rl.check_and_record("user1")  # should not raise after reset

    def test_reset_all(self, rl):
        for i in range(5):
            rl.check_and_record(f"user{i}")
        rl.reset_all()
        for i in range(5):
            rl.check_and_record(f"user{i}")  # should not raise

    def test_usage_report(self, rl):
        rl.check_and_record("user1")
        rl.check_and_record("user1")
        report = rl.get_usage_report("user1")
        assert report["per_user_per_minute"]["used"] == 2
        assert report["per_user_per_minute"]["limit"] == 3

    def test_retry_after_is_positive(self, rl):
        from middleware.rate_limiter import RateLimitExceeded
        for _ in range(3):
            rl.check_and_record("user1")
        with pytest.raises(RateLimitExceeded) as exc:
            rl.check_and_record("user1")
        assert exc.value.retry_after >= 1


# ---------------------------------------------------------------------------
# Agent graph unit tests (mocked Claude + BQ)
# ---------------------------------------------------------------------------
class TestGraphNodes:
    """Unit tests for individual LangGraph nodes."""

    def test_query_gen_strips_markdown_fences(self):
        """query_gen_node should strip ```sql ... ``` fences from Claude output."""
        from agents.graph import query_gen_node

        with patch("agents.graph.call_claude", return_value="```sql\nSELECT 1\n```"):
            state = make_test_state()
            result = query_gen_node(state)
        assert result["generated_sql"] == "SELECT 1"

    def test_query_gen_appends_to_steps(self):
        from agents.graph import query_gen_node
        with patch("agents.graph.call_claude", return_value="SELECT 1"):
            result = query_gen_node(make_test_state(steps=["Schema fetched"]))
        assert len(result["steps"]) == 2
        assert "Query generated" in result["steps"][-1]

    def test_validator_passes_on_ok_dry_run(self):
        from agents.graph import validator_node
        from tools.bigquery_tool import DryRunResult

        ok_result = DryRunResult(ok=True, bytes_processed=1000, gb_processed=0.001, estimated_cost_usd=0.000006)
        mock_bq = MagicMock()
        mock_bq.dry_run.return_value = ok_result

        with patch("agents.graph.BigQueryTool", return_value=mock_bq):
            result = validator_node(make_test_state())

        assert result["dry_run"].ok is True
        assert any("passed" in s for s in result["steps"])

    def test_validator_fails_on_bad_dry_run(self):
        from agents.graph import validator_node
        from tools.bigquery_tool import DryRunResult

        bad_result = DryRunResult(ok=False, bytes_processed=0, gb_processed=999, estimated_cost_usd=6.0, error="Exceeds 100 GB limit")
        mock_bq = MagicMock()
        mock_bq.dry_run.return_value = bad_result

        with patch("agents.graph.BigQueryTool", return_value=mock_bq):
            result = validator_node(make_test_state())

        assert result["dry_run"].ok is False
        assert any("failed" in s for s in result["steps"])

    def test_should_retry_routes_to_execute_on_ok(self):
        from agents.graph import should_retry
        from tools.bigquery_tool import DryRunResult

        state = make_test_state(dry_run=DryRunResult(ok=True, bytes_processed=1000, gb_processed=0.001, estimated_cost_usd=0.0))
        assert should_retry(state) == "execute"

    def test_should_retry_routes_to_retry_on_failure(self):
        from agents.graph import should_retry
        from tools.bigquery_tool import DryRunResult

        state = make_test_state(
            dry_run=DryRunResult(ok=False, bytes_processed=0, gb_processed=999, estimated_cost_usd=0, error="Too big"),
            retry_count=0,
        )
        assert should_retry(state) == "retry"

    def test_should_retry_routes_to_fail_after_max(self):
        from agents.graph import should_retry, MAX_RETRIES
        from tools.bigquery_tool import DryRunResult

        state = make_test_state(
            dry_run=DryRunResult(ok=False, bytes_processed=0, gb_processed=999, estimated_cost_usd=0, error="Too big"),
            retry_count=MAX_RETRIES,
        )
        assert should_retry(state) == "fail"

    def test_retry_node_increments_count(self):
        from agents.graph import retry_node
        from tools.bigquery_tool import DryRunResult

        state = make_test_state(
            dry_run=DryRunResult(ok=False, bytes_processed=0, gb_processed=0, estimated_cost_usd=0, error="Too big"),
            retry_count=1,
        )
        result = retry_node(state)
        assert result["retry_count"] == 2
        assert result["retry_feedback"] == "Too big"

    def test_summary_node_returns_text(self):
        from agents.graph import summary_node
        from tools.bigquery_tool import QueryResult
        import pandas as pd

        df = pd.DataFrame({"category": ["Electronics", "Books"], "total_revenue": [5000.0, 1200.0]})
        qr = QueryResult(ok=True, df=df, bytes_processed=1000, gb_processed=0.001, elapsed_ms=300)

        with patch("agents.graph.call_claude", return_value="Electronics led with $5,000 in revenue."):
            result = summary_node(make_test_state(query_result=qr))

        assert result["summary"] == "Electronics led with $5,000 in revenue."
        assert any("Summary" in s for s in result["steps"])

    def test_fail_node_sets_error(self):
        from agents.graph import fail_node, MAX_RETRIES
        from tools.bigquery_tool import DryRunResult

        state = make_test_state(
            dry_run=DryRunResult(ok=False, bytes_processed=0, gb_processed=0, estimated_cost_usd=0, error="Scan limit exceeded"),
            retry_count=MAX_RETRIES,
        )
        result = fail_node(state)
        assert result["error"] is not None
        assert "Scan limit exceeded" in result["error"]


# ---------------------------------------------------------------------------
# Local DB tests
# ---------------------------------------------------------------------------
class TestLocalDB:
    """Tests for the SQLite local test database."""

    @pytest.fixture(autouse=True)
    def setup_db(self, tmp_path, monkeypatch):
        from tests import local_db
        test_db = tmp_path / "test.db"
        monkeypatch.setattr(local_db, "DB_PATH", test_db)
        local_db.reset_db(test_db)
        self.db_path = test_db

    def test_sales_table_has_rows(self):
        from tests.local_db import get_connection
        conn = get_connection(self.db_path)
        count = conn.execute("SELECT COUNT(*) FROM sales").fetchone()[0]
        assert count >= 100

    def test_customers_table_has_rows(self):
        from tests.local_db import get_connection
        conn = get_connection(self.db_path)
        count = conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0]
        assert count >= 50

    def test_sales_has_expected_columns(self):
        from tests.local_db import get_connection
        conn = get_connection(self.db_path)
        row = conn.execute("SELECT * FROM sales LIMIT 1").fetchone()
        assert "category" in row.keys()
        assert "revenue" in row.keys()
        assert "sale_date" in row.keys()

    def test_revenue_values_are_positive(self):
        from tests.local_db import get_connection
        conn = get_connection(self.db_path)
        bad = conn.execute("SELECT COUNT(*) FROM sales WHERE revenue <= 0").fetchone()[0]
        assert bad == 0
