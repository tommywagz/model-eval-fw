# Changelog

## 2.0.0

- **Breaking (intended):** `fetch_sessions()` now returns 6-tuples
  `(session_id, user_id, start, end, turns, cost)`. The two new fields come from the
  warehouse's `turn_count` and `cost_usd` columns. `cost` is in US dollars, rounded to 4 places.
- `summarize()` now also reports `total_turns` and `total_cost`.

## 1.4.0

- Added `sessions_for_user()`.
