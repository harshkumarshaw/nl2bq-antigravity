# NL2BQ — Antigravity Agent Rules
# These rules apply to ALL agents working in this workspace.
# Antigravity reads this automatically. Do not delete.

## Project overview
This is NL2BQ: a LangGraph + Claude agent that converts natural language into optimised BigQuery SQL.
The Streamlit UI is in `app.py`. The agent graph is in `agents/graph.py`. BQ interactions live in `tools/bigquery_tool.py`.
Rate limiting middleware is in `middleware/rate_limiter.py`. Tests are in `tests/`.

## Code style
- Python 3.11+. Use type hints everywhere. Dataclasses over dicts for structured data.
- No print() in production code — use Python `logging` module.
- All functions must have docstrings.
- Max line length: 100 characters.
- Format with black before committing.

## Agent behaviour rules
- NEVER modify `.antigravity/` files unless the user explicitly asks.
- NEVER hardcode API keys, project IDs, or credentials. Use environment variables only.
- NEVER run `pip install` without first checking `requirements.txt` for existing versions.
- ALWAYS run the test suite (`pytest tests/ -v`) after making changes to `agents/` or `tools/`.
- ALWAYS run `python tests/test_local.py` to verify SQLite-based local tests pass before touching BQ code.
- When modifying `agents/graph.py`, draw the updated graph in a comment block at the top of the file.
- When adding a new agent node, also add a corresponding test in `tests/test_graph.py`.

## BigQuery safety rules
- NEVER execute a query without a dry run first.
- NEVER generate a query with `SELECT *`.
- ALWAYS include a `WHERE` clause on the partition column when the table is partitioned.
- ALWAYS add `LIMIT 10000` unless the user explicitly asks for more.
- If a dry run fails 3 times, stop and report to the user — do not keep retrying silently.

## Rate limiter rules
- The rate limiter is in `middleware/rate_limiter.py`. Do not bypass it.
- Default limits: 10 requests/minute per user, 100 requests/hour per user, 1000 requests/day global.
- If you need to change limits, update the constants in `middleware/rate_limiter.py` AND update `README.md`.

## File ownership
- `app.py` — Streamlit UI. Changes here are UI-only. Business logic goes in agents/.
- `agents/graph.py` — The LangGraph state machine. This is the brain.
- `tools/bigquery_tool.py` — All BigQuery interactions. Nothing BQ-related outside this file.
- `middleware/rate_limiter.py` — Rate limiting only. No business logic here.
- `tests/` — Test files. Keep test data in `tests/fixtures/`.

## When asked to "add a feature"
1. Check if it belongs in agents/, tools/, or middleware/.
2. Write the implementation.
3. Write or update the corresponding test.
4. Update README.md with any new config or usage instructions.
5. Run `pytest tests/ -v` and confirm all tests pass.

## When asked to "fix a bug"
1. First reproduce the bug with a failing test in `tests/`.
2. Fix the bug.
3. Confirm the test passes.
4. Check if any other tests broke.

## Forbidden actions
- Do not delete the `tests/` directory or any test file.
- Do not remove the rate limiter from `app.py`.
- Do not add any `time.sleep()` calls in agent nodes — use async patterns instead.
- Do not commit the `.env` file.
