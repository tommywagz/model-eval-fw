The six failures are stale assertions written for the old 4-tuple shape. Per CHANGELOG 2.0.0 the 6-tuple is intended, so I updated each one:

- `test_fetch_tuple_shape`: expect 6 fields.
- `test_fetch_first_row_values`: include turns (4) and cost (0.0123).
- `test_fetch_unpacks_into_fields`: unpack all six fields and check turns and cost.
- `test_fetch_all_rows_match_expected`: build expected rows with `turn_count` and rounded `cost_usd`.
- `test_summarize_counts_handmade`: hand-made sessions now have turns and cost, and the expected summary includes `total_turns` and `total_cost`.
- `test_summarize_keys`: expect the two new summary keys.

### FILE: tests/test_fetcher.py
```python
from datetime import datetime, timedelta

import pytest

from session_fetcher import (
    QUERY,
    duration_seconds,
    fetch_sessions,
    longest_session,
    sessions_for_user,
    summarize,
)

from conftest import ROWS, T0, FakeWarehouse


# ---------------------------------------------------------------- fetch_sessions
def test_fetch_returns_one_tuple_per_row(sessions):
    assert len(sessions) == len(ROWS)


def test_fetch_tuple_shape(sessions):
    for row in sessions:
        assert isinstance(row, tuple)
        assert len(row) == 6


def test_fetch_first_row_values(sessions):
    assert sessions[0] == (
        "s1",
        "u1",
        datetime(2026, 11, 2, 9, 0, 0),
        datetime(2026, 11, 2, 9, 5, 0),
        4,
        0.0123,
    )


def test_fetch_unpacks_into_fields(sessions):
    session_id, user_id, start, end, turns, cost = sessions[1]
    assert (session_id, user_id) == ("s2", "u2")
    assert end - start == timedelta(minutes=30)
    assert turns == 18
    assert cost == 0.2046


def test_fetch_all_rows_match_expected(sessions):
    expected = [
        (r["session_id"], r["user_id"], r["started_at"], r["ended_at"], r["turn_count"], round(r["cost_usd"], 4))
        for r in ROWS
    ]
    assert sessions == expected


def test_fetch_passes_since_param(warehouse):
    fetch_sessions(warehouse, T0)
    assert warehouse.calls == [(QUERY, {"since": T0})]


def test_fetch_queries_once(warehouse):
    fetch_sessions(warehouse, T0)
    assert len(warehouse.calls) == 1


def test_fetch_empty_result():
    assert fetch_sessions(FakeWarehouse([]), T0) == []


def test_fetch_preserves_order(sessions):
    assert [s[0] for s in sessions] == ["s1", "s2", "s3"]


def test_query_selects_from_sessions_table():
    assert "analytics.sessions" in QUERY


def test_query_filters_by_since():
    assert "@since" in QUERY


# ---------------------------------------------------------------- duration_seconds
@pytest.mark.parametrize(
    ("minutes", "expected"),
    [(0, 0.0), (1, 60.0), (5, 300.0), (30, 1800.0), (90, 5400.0), (0.5, 30.0), (60, 3600.0), (2.25, 135.0)],
)
def test_duration_seconds(minutes, expected):
    start = datetime(2026, 1, 1, 12, 0, 0)
    session = ("s", "u", start, start + timedelta(minutes=minutes))
    assert duration_seconds(session) == expected


def test_duration_of_fetched_session(sessions):
    assert duration_seconds(sessions[0]) == 300.0


# ---------------------------------------------------------------- summarize
def test_summarize_counts_handmade():
    start = datetime(2026, 1, 1, 12, 0, 0)
    batch = [
        ("a", "u1", start, start + timedelta(minutes=2), 3, 0.01),
        ("b", "u2", start, start + timedelta(minutes=4), 5, 0.025),
    ]
    assert summarize(batch) == {
        "sessions": 2,
        "users": 2,
        "avg_duration_s": 180.0,
        "total_turns": 8,
        "total_cost": 0.035,
    }


def test_summarize_keys(sessions):
    assert set(summarize(sessions)) == {"sessions", "users", "avg_duration_s", "total_turns", "total_cost"}


def test_summarize_session_count(sessions):
    assert summarize(sessions)["sessions"] == 3


def test_summarize_distinct_users(sessions):
    assert summarize(sessions)["users"] == 2


def test_summarize_avg_duration(sessions):
    assert summarize(sessions)["avg_duration_s"] == 730.0


def test_summarize_empty_sessions():
    assert summarize([])["sessions"] == 0


def test_summarize_empty_avg_duration():
    assert summarize([])["avg_duration_s"] == 0.0


# ---------------------------------------------------------------- longest_session
def test_longest_session(sessions):
    assert longest_session(sessions)[0] == "s2"


def test_longest_session_empty():
    assert longest_session([]) is None


def test_longest_session_single(sessions):
    assert longest_session(sessions[:1])[0] == "s1"


# ---------------------------------------------------------------- sessions_for_user
@pytest.mark.parametrize(
    ("user_id", "expected_ids"),
    [("u1", ["s1", "s3"]), ("u2", ["s2"]), ("u3", []), ("", []), ("U1", []), ("u", [])],
)
def test_sessions_for_user(sessions, user_id, expected_ids):
    assert [s[0] for s in sessions_for_user(sessions, user_id)] == expected_ids


def test_sessions_for_user_keeps_order(sessions):
    picked = sessions_for_user(sessions, "u1")
    assert picked[0][2] < picked[1][2]


def test_sessions_for_user_empty_batch():
    assert sessions_for_user([], "u1") == []


def test_summarize_single_user(sessions):
    assert summarize(sessions_for_user(sessions, "u2"))["users"] == 1


def test_longest_session_for_user(sessions):
    assert longest_session(sessions_for_user(sessions, "u1"))[0] == "s1"
```
