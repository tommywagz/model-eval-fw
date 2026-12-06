from datetime import datetime

import pytest

T0 = datetime(2026, 11, 2, 9, 0, 0)

ROWS = [
    {"session_id": "s1", "user_id": "u1", "started_at": datetime(2026, 11, 2, 9, 0, 0),
     "ended_at": datetime(2026, 11, 2, 9, 5, 0), "turn_count": 4, "cost_usd": 0.0123},
    {"session_id": "s2", "user_id": "u2", "started_at": datetime(2026, 11, 2, 9, 10, 0),
     "ended_at": datetime(2026, 11, 2, 9, 40, 0), "turn_count": 18, "cost_usd": 0.20456},
    {"session_id": "s3", "user_id": "u1", "started_at": datetime(2026, 11, 2, 10, 0, 0),
     "ended_at": datetime(2026, 11, 2, 10, 1, 30), "turn_count": 2, "cost_usd": 0.0031},
]


class FakeWarehouse:
    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    def query(self, sql, params=None):
        self.calls.append((sql, params))
        return list(self.rows)


@pytest.fixture
def warehouse():
    return FakeWarehouse(ROWS)


@pytest.fixture
def sessions(warehouse):
    from session_fetcher import fetch_sessions

    return fetch_sessions(warehouse, T0)
