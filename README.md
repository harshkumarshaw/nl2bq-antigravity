# NL2BQ — Natural Language to BigQuery Agent
### Built for Google Antigravity · LangGraph · Claude · Streamlit

Convert plain English into optimised BigQuery SQL. The agent writes, validates, and cost-checks every query before running it.

---

## Quickstart (5 steps)

```bash
# 1. Clone / open in Antigravity
#    File → Open Folder → select this directory

# 2. Install dependencies
pip install -r requirements.txt

# 3. Run local tests first (no GCP needed)
python tests/test_local.py
pytest tests/ -v

# 4. Seed BigQuery with sample data (one time)
python data/seed_bigquery.py --project YOUR_PROJECT_ID --dataset nl2bq_demo

# 5. Run the app
streamlit run app.py
```

---

## Setting up in Google Antigravity

### Step 1 — Install Antigravity
1. Go to **antigravity.google/download** and download for your OS.
2. Launch the installer and open Antigravity.
3. On first launch, choose **Review-driven development** mode.
4. Sign in with your Google account.

### Step 2 — Open this workspace
1. In Agent Manager, click **Open Folder** and select the `nl2bq-antigravity` directory.
2. Antigravity will automatically read `.antigravity/rules/project.md` and all files in `.antigravity/skills/`.

### Step 3 — Configure your keys
Create a `.env` file (copy from `.env.example`):
```bash
cp .env.example .env
```
Edit `.env`:
```
ANTHROPIC_API_KEY=sk-ant-your-key-here
GCP_PROJECT=your-gcp-project-id
BQ_DATASET=nl2bq_demo
```
Load it before running:
```bash
export $(cat .env | xargs)
```

### Step 4 — Authenticate with GCP
```bash
gcloud auth application-default login
gcloud config set project YOUR_PROJECT_ID
```

### Step 5 — Using Antigravity agents on this codebase

In the Agent Manager, you can now give high-level instructions like:

| You say | Agent does |
|---|---|
| "Add a new 'orders' table to the demo dataset" | Reads `add-dataset-table.md` skill, creates schema + seeder + tests |
| "Add a query cache layer that skips execution for identical NL prompts" | Reads `add-agent-node.md` skill, adds cache node to graph |
| "The dry-run validator is rejecting queries that scan 90 GB, I need the limit raised to 200 GB" | Reads `adjust-rate-limiter.md` skill, updates constants + README |
| "Fix the bug where monthly revenue queries return no rows" | Reproduces with failing test, fixes, confirms pass |

---

## Testing process

### Level 1 — Local tests (no GCP, no API key)
```bash
python tests/test_local.py
```

### Level 2 — Unit tests (no GCP, no API key)
```bash
pytest tests/ -v
```

### Level 3 — BigQuery integration test (requires GCP)
```bash
python -c "
from tools.bigquery_tool import BigQueryTool
bq = BigQueryTool('YOUR_PROJECT', 'nl2bq_demo')
print(bq.get_schema())
"
```

### Level 4 — Full end-to-end via UI
1. `streamlit run app.py`
2. Open http://localhost:8501
3. Enter your GCP project + Anthropic API key
4. Try example prompts

---

## Architecture

```
User Prompt
    │
    ▼
[schema node]      Fetches table schemas + sample rows from BQ
    │
    ▼
[query_gen node]   Claude writes optimised StandardSQL
    │
    ▼
[validator node]   BigQuery dry-run: syntax check + cost estimate
    │
    ├─ ok ──────► [execute node]   Runs query, returns DataFrame
    │                   │
    ├─ fail (retry) ─► [retry node] ──► back to query_gen
    │
    └─ fail (max) ──► [fail node]   Reports error to user
                                │
                      [summary node]   Claude writes 3-5 sentence insight
                                │
                      Streamlit UI
```

---

## Rate limiting

Default limits (edit `middleware/rate_limiter.py` to change):

| Tier | Limit | Window |
|---|---|---|
| Per user per minute | 10 requests | 60 seconds |
| Per user per hour | 100 requests | 60 minutes |
| Global per day | 1,000 requests | 24 hours |

User identity is derived from a SHA-256 hash of the API key — no keys are stored or logged.

State is persisted in `~/.nl2bq/rate_limit.db` (SQLite). To reset:
```bash
python -c "from middleware.rate_limiter import RateLimiter; RateLimiter().reset_all()"
```

---

## Project structure

```
nl2bq-antigravity/
├── .antigravity/
│   ├── rules/
│   │   └── project.md          ← Agent rules (read by Antigravity automatically)
│   └── skills/
│       ├── add-agent-node.md   ← How to add a graph node
│       ├── add-dataset-table.md← How to add a BQ table
│       └── adjust-rate-limiter.md
├── agents/
│   └── graph.py                ← LangGraph state machine
├── tools/
│   └── bigquery_tool.py        ← All BQ interactions
├── middleware/
│   └── rate_limiter.py         ← Sliding window rate limiter
├── data/
│   └── seed_bigquery.py        ← Seeds sample BQ tables
├── tests/
│   ├── test_graph.py           ← Pytest unit tests
│   ├── test_local.py           ← Local SQLite integration tests
│   ├── local_db.py             ← SQLite mirror of BQ schema
│   └── fixtures/               ← test.db lives here (gitignored)
├── app.py                      ← Streamlit UI
├── requirements.txt
├── .env.example
└── README.md
```

---

## Useful Antigravity agent prompts for this project

```
Run the local test suite and fix any failing tests.

Add a new 'inventory' table to the demo dataset with columns:
product, category, stock_quantity, reorder_level, last_restocked.
Include it in the seeder and add test coverage.

The query gen agent is generating queries without LIMIT clauses sometimes.
Find the bug, add a failing test that reproduces it, then fix it.

Add a query history panel to the Streamlit sidebar that shows
the last 10 prompts with their GB cost and click-to-rerun.

Tighten the rate limiter to 5 requests per minute for all users.
Update the README table to match.
```
