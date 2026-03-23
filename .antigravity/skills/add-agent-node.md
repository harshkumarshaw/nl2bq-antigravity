# Skill: Add a new agent node to the LangGraph graph

Use this skill whenever the user asks to add a new step, agent, or capability to the pipeline.

## Step 1 — Define the node function in `agents/graph.py`

Every node function follows this exact signature:

```python
def my_new_node(state: AgentState) -> AgentState:
    """One-line description of what this node does."""
    # ... your logic ...
    return {
        **state,
        "some_field": result,
        "steps": state.get("steps", []) + ["My node ran — key result here"],
    }
```

Rules:
- Always return `{**state, ...}` — never mutate state directly.
- Always append to `steps` with a short human-readable string.
- If the node calls Claude, use the `call_claude(system, user)` helper already in the file.
- If the node calls BigQuery, import and use `BigQueryTool` from `tools/bigquery_tool.py`.

## Step 2 — Add the node to the graph builder

In the `build_graph()` function, add:

```python
g.add_node("my_new_node", my_new_node)
```

Then wire it with edges:

```python
g.add_edge("previous_node", "my_new_node")
g.add_edge("my_new_node", "next_node")
```

For conditional routing, use:

```python
def my_routing_fn(state: AgentState) -> str:
    if state["some_field"] == "good":
        return "next_node"
    return "fallback_node"

g.add_conditional_edges("my_new_node", my_routing_fn, {
    "next_node":    "next_node",
    "fallback_node": "fallback_node",
})
```

## Step 3 — Add the new field to AgentState

If your node reads or writes a new field, add it to the `AgentState` TypedDict:

```python
class AgentState(TypedDict):
    # ... existing fields ...
    my_new_field: str   # add your field here with a type hint
```

Also add the initial value to the `initial_state` dict in `run_agent()`:

```python
"my_new_field": "",  # or None, [], etc.
```

## Step 4 — Write a test

In `tests/test_graph.py`, add:

```python
def test_my_new_node():
    """Test that my_new_node does X given Y."""
    from agents.graph import my_new_node
    state = make_test_state()  # use the helper already in the test file
    result = my_new_node(state)
    assert "my_new_field" in result
    assert result["my_new_field"] != ""
    assert any("My node ran" in s for s in result["steps"])
```

## Step 5 — Update the graph diagram comment

At the top of `agents/graph.py` there is a comment block showing the graph flow. Update it to include your new node.

## Common mistakes to avoid
- Forgetting to add the field to `AgentState` → TypedDict will not catch this at runtime, but tests will fail.
- Forgetting to add the initial value to `run_agent()` → KeyError at runtime.
- Not appending to `steps` → the UI trace tab will be missing your node.
- Calling BigQuery directly from a node instead of through `BigQueryTool` → bypasses dry-run safety.
