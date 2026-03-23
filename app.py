"""
NL2BQ — Natural Language to BigQuery
Streamlit UI with rate limiting
"""

from __future__ import annotations
import os
import sys
import time
import hashlib
import pandas as pd
import streamlit as st

sys.path.insert(0, os.path.dirname(__file__))

from agents.graph import run_agent
from middleware.rate_limiter import RateLimiter, RateLimitExceeded

# ---------------------------------------------------------------------------
# Page config
# ---------------------------------------------------------------------------
st.set_page_config(
    page_title="NL2BQ — BigQuery Agent",
    page_icon="🔍",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown("""
<style>
[data-testid="stSidebar"] { background: #f8f9fb; }
.sql-block {
    background: #1e1e2e; color: #cdd6f4;
    padding: 1rem 1.25rem; border-radius: 10px;
    font-family: 'JetBrains Mono', monospace; font-size: 13px;
    line-height: 1.6; white-space: pre-wrap; word-break: break-word;
}
.summary-box {
    background: #eef2ff; border-left: 4px solid #4f8ef7;
    border-radius: 0 10px 10px 0; padding: 1rem 1.25rem;
    font-size: 15px; line-height: 1.7; color: #1a1a2e;
}
.step-item { display:flex; align-items:center; gap:8px; padding:5px 0; font-size:13px; }
.step-dot { width:8px; height:8px; border-radius:50%; background:#4f8ef7; flex-shrink:0; }
.rate-badge {
    display:inline-block; padding:2px 8px; border-radius:99px; font-size:11px;
    background:#e0f2fe; color:#0369a1; margin-left:6px;
}
</style>
""", unsafe_allow_html=True)

# ---------------------------------------------------------------------------
# Session state
# ---------------------------------------------------------------------------
if "history" not in st.session_state:
    st.session_state.history = []
if "last_result" not in st.session_state:
    st.session_state.last_result = None

# ---------------------------------------------------------------------------
# Rate limiter — single instance per session
# ---------------------------------------------------------------------------
@st.cache_resource
def get_rate_limiter() -> RateLimiter:
    return RateLimiter()

rl = get_rate_limiter()

# Derive a stable user ID from the Anthropic API key (never log the key itself)
def get_user_id(api_key: str) -> str:
    return "user_" + hashlib.sha256(api_key.encode()).hexdigest()[:12]

# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------
with st.sidebar:
    st.title("🔍 NL2BQ")
    st.caption("Natural Language → BigQuery")
    st.divider()

    st.subheader("🔧 Configuration")
    project = st.text_input("GCP Project ID", value=os.getenv("GCP_PROJECT", ""), placeholder="my-gcp-project")
    dataset = st.text_input("BigQuery Dataset", value=os.getenv("BQ_DATASET", "nl2bq_demo"))
    api_key = st.text_input("Anthropic API Key", type="password", value=os.getenv("ANTHROPIC_API_KEY", ""))
    max_gb  = st.slider("Max GB per query", 1, 500, 100)

    # Show live rate limit usage
    if api_key:
        uid = get_user_id(api_key)
        try:
            usage = rl.get_usage_report(uid)
            st.divider()
            st.subheader("📊 Rate limit usage")
            m = usage["per_user_per_minute"]
            h = usage["per_user_per_hour"]
            g = usage["global_per_day"]
            st.progress(m["used"] / m["limit"], text=f"Per minute: {m['used']}/{m['limit']}")
            st.progress(h["used"] / h["limit"], text=f"Per hour: {h['used']}/{h['limit']}")
            st.progress(g["used"] / g["limit"], text=f"Global today: {g['used']}/{g['limit']}")
        except Exception:
            pass

    st.divider()
    st.subheader("💡 Example prompts")
    examples = [
        "Show me last quarter's total revenue by category",
        "Which region had the highest sales in 2024?",
        "Top 5 products by revenue in Q3 2023",
        "Compare monthly revenue trends for 2024",
        "Which sales reps exceeded $50k last quarter?",
        "Average discount by category over the last year",
        "Customer segments with highest lifetime value",
        "Revenue vs cost margin by category in 2024",
    ]
    for ex in examples:
        if st.button(ex, key=ex, use_container_width=True):
            st.session_state.prefill = ex

    st.divider()
    st.subheader("📋 Recent queries")
    for h in list(reversed(st.session_state.history[-6:])):
        st.caption(f"↳ {h[:60]}{'…' if len(h)>60 else ''}")

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
st.title("🔍 Natural Language → BigQuery")
st.caption("Ask anything about your data in plain English. The agent writes, validates, and optimises the SQL.")

prefill = st.session_state.pop("prefill", "")
prompt = st.text_area(
    "Your question",
    value=prefill,
    placeholder="e.g. Show me last quarter's revenue by category with profit margins",
    height=90,
    label_visibility="collapsed",
)

col_run, col_clear = st.columns([6, 1])
with col_run:
    run_btn = st.button("▶ Run", type="primary", use_container_width=True,
                        disabled=not (project and api_key and prompt.strip()))
with col_clear:
    if st.button("🗑", help="Clear"):
        st.session_state.last_result = None
        st.rerun()

if not project or not api_key:
    st.info("👈 Enter your GCP Project ID and Anthropic API Key in the sidebar to get started.")

# ---------------------------------------------------------------------------
# Run agent
# ---------------------------------------------------------------------------
if run_btn and prompt.strip() and project and api_key:
    os.environ["ANTHROPIC_API_KEY"] = api_key
    uid = get_user_id(api_key)

    # Rate limit check
    try:
        rl.check_and_record(uid)
    except RateLimitExceeded as e:
        st.error(f"⏱ **Rate limit reached** — {e}\n\nPlease wait before sending another request.")
        st.stop()

    with st.status("🤖 Agent working...", expanded=True) as status:
        st.write("📐 Fetching schema...")
        t0 = time.time()

        try:
            result = run_agent(prompt.strip(), project, dataset, max_gb)
            elapsed = round(time.time() - t0, 1)

            for step in result.get("steps", []):
                st.write(f"✓ {step}")

            if result.get("error"):
                status.update(label="❌ Agent failed", state="error")
            else:
                status.update(label=f"✅ Done in {elapsed}s", state="complete")

            st.session_state.last_result = result
            st.session_state.history.append(prompt.strip())

        except Exception as e:
            status.update(label="❌ Error", state="error")
            st.error(f"Unexpected error: {e}")
            st.session_state.last_result = None

# ---------------------------------------------------------------------------
# Display results
# ---------------------------------------------------------------------------
result = st.session_state.get("last_result")
if result:
    st.divider()
    if result.get("error"):
        st.error(f"**Agent Error:** {result['error']}")
    else:
        qr  = result.get("query_result")
        dry = result.get("dry_run")

        tab_summary, tab_data, tab_query, tab_trace = st.tabs(
            ["📊 Summary", "📋 Data", "🧑‍💻 SQL Query", "🔬 Agent Trace"]
        )

        with tab_summary:
            st.markdown("#### Insight")
            st.markdown(f'<div class="summary-box">{result.get("summary","No summary.")}</div>', unsafe_allow_html=True)
            if qr and qr.ok and qr.df is not None and not qr.df.empty:
                st.markdown("#### Quick visualisation")
                df = qr.df
                num_cols = df.select_dtypes("number").columns.tolist()
                cat_cols = df.select_dtypes(["object","string"]).columns.tolist()
                if num_cols and cat_cols:
                    st.bar_chart(df[[cat_cols[0]] + num_cols[:2]].head(20).set_index(cat_cols[0]))
                elif num_cols:
                    st.line_chart(df[num_cols].head(50))

        with tab_data:
            if qr and qr.ok and qr.df is not None:
                df = qr.df
                c1,c2,c3,c4 = st.columns(4)
                c1.metric("Rows", f"{len(df):,}")
                c2.metric("Columns", len(df.columns))
                c3.metric("GB scanned", f"{qr.gb_processed:.3f}")
                c4.metric("Query time", f"{qr.elapsed_ms}ms")
                st.download_button("⬇ Download CSV", df.to_csv(index=False).encode(), "results.csv", "text/csv")
                st.dataframe(df, use_container_width=True, height=420)
            else:
                st.warning("No data returned.")

        with tab_query:
            sql = result.get("generated_sql","")
            st.markdown("#### Generated SQL")
            st.code(sql, language="sql")
            if dry:
                d1,d2,d3 = st.columns(3)
                d1.metric("Bytes scanned", f"{dry.bytes_processed:,}")
                d2.metric("GB scanned", f"{dry.gb_processed:.4f}")
                d3.metric("Est. cost", f"${dry.estimated_cost_usd:.5f}")
            retries = result.get("retry_count", 0)
            if retries:
                st.info(f"ℹ️ Query was optimised after {retries} retry(ies) to stay under {max_gb} GB.")

        with tab_trace:
            st.markdown("#### Agent execution steps")
            for step in result.get("steps",[]):
                st.markdown(f'<div class="step-item"><div class="step-dot"></div>{step}</div>', unsafe_allow_html=True)
