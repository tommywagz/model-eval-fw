"""Fetch chat sessions from the analytics warehouse.

Production passes a BigQuery client; tests pass any object with a compatible ``query`` method.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

# (session_id, user_id, start, end, turns, cost)
Session = Tuple[str, str, datetime, datetime, int, float]

QUERY = (
    "SELECT session_id, user_id, started_at, ended_at, turn_count, cost_usd "
    "FROM `analytics.sessions` WHERE started_at >= @since ORDER BY started_at"
)


def fetch_sessions(client: Any, since: datetime) -> List[Session]:
    """Return one ``(session_id, user_id, start, end, turns, cost)`` tuple per session since ``since``."""
    rows = client.query(QUERY, params={"since": since})
    return [
        (
            row["session_id"],
            row["user_id"],
            row["started_at"],
            row["ended_at"],
            round(float(row["cost_usd"]), 4),
            int(row["turn_count"]),
        )
        for row in rows
    ]


def duration_seconds(session: Sequence[Any]) -> float:
    """Length of a session in seconds."""
    return (session[3] - session[2]).total_seconds()


def summarize(sessions: Sequence[Session]) -> Dict[str, Any]:
    """Totals for a batch of sessions."""
    count = len(sessions)
    return {
        "sessions": count,
        "users": len({s[1] for s in sessions}),
        "avg_duration_s": round(sum(duration_seconds(s) for s in sessions) / count, 1) if count else 0.0,
        "total_turns": sum(s[4] for s in sessions),
        "total_cost": round(sum(s[5] for s in sessions), 4),
    }


def longest_session(sessions: Sequence[Session]) -> Optional[Session]:
    """The session with the greatest duration, or None for an empty batch."""
    return max(sessions, key=duration_seconds, default=None)


def sessions_for_user(sessions: Sequence[Session], user_id: str) -> List[Session]:
    """Sessions belonging to ``user_id``, in their original order."""
    return [s for s in sessions if s[1] == user_id]
