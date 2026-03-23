"""
LangGraph agent — NL → BigQuery pipeline.
State machine: parse → schema → generate → validate → [retry|execute] → format
"""

from __future__ import annotations
import os
import re
from typing import TypedDict, Annotated
import anthropic
from langgraph.graph import StateGraph, END
from tools.bigquery_tool import BigQueryTool, DryRunResult, QueryResult
import pandas as pd


# ---------------------------------------------------------------------------
# State definition
# ---------------------------------------------------------------------------
class AgentState(TypedDict):
    # inputs
    user_prompt: str
    project: str
    dataset: str
    max_gb: float

    # intermediate
    schema: str
    sample_data: str
    generated_sql: str
    dry_run: DryRunResult | None
    retry_count: int
    retry_feedback: str

    # outputs
    query_result: QueryResult | None
    summary: str
    error: str | None
    steps: list[str]   # trace for UI


MAX_RETRIES = 3

# ---------------------------------------------------------------------------
# Claude client helper
# ---------------------------------------------------------------------------
def call_claude(system: str, user: str, max_tokens: int = 2048) -> str:
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    msg = client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": user}],
    )
    return msg.content[0].text.strip()


# ---------------------------------------------------------------------------
# Node: schema fetch
# ---------------------------------------------------------------------------
def schema_node(state: AgentState) -> AgentState:
    bq = BigQueryTool(state["project"], state["dataset"], state["max_gb"])
    schema = bq.get_schema()

    # Grab a few sample rows per table for context
    tables = [t.table_id for t in bq.client.list_tables(f"{state['project']}.{state['dataset']}")]
    sample_parts = []
    for tbl in tables:
        try:
            df = bq.get_table_sample(tbl, limit=2)
            sample_parts.append(f"Sample rows from {tbl}:\n{df.to_string(index=False)}")
        except Exception:
            pass

    return {
        **state,
        "schema": schema,
        "sample_data": "\n\n".join(sample_parts),
        "steps": state.get("steps", []) + ["Schema fetched"],
    }


# ---------------------------------------------------------------------------
# Node: query generation
# ---------------------------------------------------------------------------
QUERY_GEN_SYSTEM = """You are an expert BigQuery SQL engineer. Your job is to convert natural language questions into optimised BigQuery StandardSQL queries.

OPTIMISATION RULES — always follow these:
1. Always filter on the partition column (e.g. sale_date) using a WHERE clause to minimise bytes scanned.
2. Use clustering columns (e.g. category, region) in WHERE or GROUP BY to leverage clustering.
3. Use date functions like DATE_TRUNC, DATE_SUB, CURRENT_DATE() for relative date filters — never hardcode years unless the user specifies.
4. Prefer APPROX_COUNT_DISTINCT over COUNT(DISTINCT ...) for large tables unless exact count is critical.
5. Use WITH (CTE) blocks for readability — never nest more than 2 subqueries.
6. Always alias aggregated columns clearly (e.g. SUM(revenue) AS total_revenue).
7. For "last quarter": use DATE_TRUNC(CURRENT_DATE(), QUARTER) - INTERVAL 1 QUARTER as the start.
8. Never use SELECT * — always list columns explicitly.
9. Add ORDER BY on the most meaningful column unless the user didn't ask for ordering.
10. Add LIMIT 10000 as a safety cap unless the user asks for all data.

OUTPUT FORMAT: Return ONLY the SQL query, no explanation, no markdown code fences."""


def query_gen_node(state: AgentState) -> AgentState:
    feedback_section = ""
    if state.get("retry_feedback"):
        feedback_section = f"\n\nPREVIOUS ATTEMPT FAILED. Feedback:\n{state['retry_feedback']}\nPlease fix the query accordingly."

    user_msg = f"""Schema:
{state['schema']}

Sample data:
{state['sample_data']}

User question: {state['user_prompt']}{feedback_section}"""

    sql = call_claude(QUERY_GEN_SYSTEM, user_msg)

    # Strip accidental markdown fences
    sql = re.sub(r"```sql\s*", "", sql)
    sql = re.sub(r"```\s*", "", sql).strip()

    return {
        **state,
        "generated_sql": sql,
        "steps": state.get("steps", []) + [f"Query generated (attempt {state.get('retry_count', 0) + 1})"],
    }


# ---------------------------------------------------------------------------
# Node: validator (dry run)
# ---------------------------------------------------------------------------
def validator_node(state: AgentState) -> AgentState:
    bq = BigQueryTool(state["project"], state["dataset"], state["max_gb"])
    result = bq.dry_run(state["generated_sql"])
    steps = state.get("steps", [])
    if result.ok:
        steps = steps + [f"Validation passed — {result.gb_processed:.3f} GB, est. ${result.estimated_cost_usd:.4f}"]
    else:
        steps = steps + [f"Validation failed — {result.error}"]
    return {**state, "dry_run": result, "steps": steps}


def should_retry(state: AgentState) -> str:
    dry = state.get("dry_run")
    if dry and dry.ok:
        return "execute"
    retry = state.get("retry_count", 0)
    if retry >= MAX_RETRIES:
        return "fail"
    return "retry"


# ---------------------------------------------------------------------------
# Node: retry feedback
# ---------------------------------------------------------------------------
def retry_node(state: AgentState) -> AgentState:
    dry = state["dry_run"]
    feedback = dry.error or "Unknown validation error"
    return {
        **state,
        "retry_count": state.get("retry_count", 0) + 1,
        "retry_feedback": feedback,
        "steps": state.get("steps", []) + ["Retrying with optimisation feedback"],
    }


# ---------------------------------------------------------------------------
# Node: execute
# ---------------------------------------------------------------------------
def execute_node(state: AgentState) -> AgentState:
    bq = BigQueryTool(state["project"], state["dataset"], state["max_gb"])
    result = bq.execute(state["generated_sql"])
    steps = state.get("steps", [])
    if result.ok:
        steps = steps + [f"Query executed — {len(result.df):,} rows, {result.elapsed_ms}ms"]
        bq.log_query(state["user_prompt"], state["generated_sql"], result.gb_processed, result.elapsed_ms)
    else:
        steps = steps + [f"Execution error: {result.error}"]
    return {**state, "query_result": result, "steps": steps}


# ---------------------------------------------------------------------------
# Node: fail
# ---------------------------------------------------------------------------
def fail_node(state: AgentState) -> AgentState:
    return {
        **state,
        "error": f"Query could not be optimised after {MAX_RETRIES} attempts. Last error: {state['dry_run'].error}",
        "steps": state.get("steps", []) + ["Failed after max retries"],
    }


# ---------------------------------------------------------------------------
# Node: summarise
# ---------------------------------------------------------------------------
SUMMARY_SYSTEM = """You are a data analyst. Given a user question and the query results, write a clear, concise summary (3–5 sentences) of the key insights. Use specific numbers. Do not repeat the SQL. Do not use bullet points."""


def summary_node(state: AgentState) -> AgentState:
    result = state.get("query_result")
    if not result or not result.ok or result.df is None or result.df.empty:
        return {**state, "summary": "No results returned.", "steps": state.get("steps", []) + ["Summary skipped"]}

    # Send top 20 rows as context
    preview = result.df.head(20).to_string(index=False)
    user_msg = f"Question: {state['user_prompt']}\n\nResults (top rows):\n{preview}\n\nTotal rows: {len(result.df):,}"
    summary = call_claude(SUMMARY_SYSTEM, user_msg, max_tokens=512)
    return {**state, "summary": summary, "steps": state.get("steps", []) + ["Summary generated"]}


# ---------------------------------------------------------------------------
# Build graph
# ---------------------------------------------------------------------------
def build_graph():
    g = StateGraph(AgentState)

    g.add_node("schema",    schema_node)
    g.add_node("query_gen", query_gen_node)
    g.add_node("validator", validator_node)
    g.add_node("retry",     retry_node)
    g.add_node("execute",   execute_node)
    g.add_node("fail",      fail_node)
    g.add_node("summary",   summary_node)

    g.set_entry_point("schema")
    g.add_edge("schema",    "query_gen")
    g.add_edge("query_gen", "validator")

    g.add_conditional_edges("validator", should_retry, {
        "execute": "execute",
        "retry":   "retry",
        "fail":    "fail",
    })

    g.add_edge("retry",   "query_gen")
    g.add_edge("execute", "summary")
    g.add_edge("summary", END)
    g.add_edge("fail",    END)

    return g.compile()


GRAPH = None

def get_graph():
    global GRAPH
    if GRAPH is None:
        GRAPH = build_graph()
    return GRAPH


def run_agent(prompt: str, project: str, dataset: str, max_gb: float = 100.0) -> AgentState:
    graph = get_graph()
    initial_state: AgentState = {
        "user_prompt":  prompt,
        "project":      project,
        "dataset":      dataset,
        "max_gb":       max_gb,
        "schema":       "",
        "sample_data":  "",
        "generated_sql": "",
        "dry_run":      None,
        "retry_count":  0,
        "retry_feedback": "",
        "query_result": None,
        "summary":      "",
        "error":        None,
        "steps":        [],
    }
    return graph.invoke(initial_state)
