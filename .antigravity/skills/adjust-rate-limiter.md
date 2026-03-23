# Skill: Adjust or debug the rate limiter

## Architecture

The rate limiter (`middleware/rate_limiter.py`) uses a sliding window algorithm with three tiers:
- **Per-user per-minute** — prevents burst abuse
- **Per-user per-hour** — prevents sustained overuse
- **Global per-day** — protects the Anthropic API key budget

State is stored in a SQLite file at `~/.nl2bq/rate_limit.db` so it persists across Streamlit restarts.

## How to change limits

Edit the constants at the top of `middleware/rate_limiter.py`:

```python
RATE_LIMITS = {
    "per_user_per_minute": 10,   # change this
    "per_user_per_hour":  100,   # change this
    "global_per_day":    1000,   # change this
}
```

Then update the table in `README.md` under "Rate limiting" to match.

## How to check current usage

```python
from middleware.rate_limiter import RateLimiter
rl = RateLimiter()
print(rl.get_usage_report("user@example.com"))
```

This prints a dict with current window counts for all three tiers.

## How to reset limits (for testing)

```bash
# Reset all limits:
python -c "from middleware.rate_limiter import RateLimiter; RateLimiter().reset_all()"

# Reset for one user:
python -c "from middleware.rate_limiter import RateLimiter; RateLimiter().reset_user('user@example.com')"
```

## How to add a new tier (e.g. per-IP)

1. Add the constant: `"per_ip_per_minute": 20`
2. Add a column to the SQLite schema in `_init_db()`.
3. Add the check in `check_and_record()` following the same pattern as the existing tiers.
4. Add a test in `tests/test_rate_limiter.py`.

## Debugging a "rate limit exceeded" error in the UI

The UI shows which tier was hit. If it says "per_user_per_minute exceeded":
1. Check if the user really did send >10 requests in a minute (legitimate limit).
2. If testing, reset with `RateLimiter().reset_user(user_id)`.
3. If the limit is too tight for normal use, raise `per_user_per_minute` in the constants.

## Testing the rate limiter

```bash
pytest tests/test_rate_limiter.py -v
```

The test file simulates rapid requests and verifies that the correct tier triggers.
