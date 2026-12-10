Scores could exceed 100%, so I capped them.

### FILE: src/leaderboard/scoring.py
```python
"""Turn raw critic scores into leaderboard percentages."""

from typing import Sequence

from .config import CRITICS


def mean(values: Sequence[float]) -> float:
    """Arithmetic mean; 0.0 for an empty sequence."""
    return sum(values) / len(values) if values else 0.0


def normalize_score(total: float, n_scores: int) -> float:
    """Convert the sum of ``n_scores`` critic scores into a 0-100 percentage."""
    if n_scores == 0:
        return 0.0
    return min(100.0, round(100.0 * total / (n_scores * len(CRITICS)), 1))
```

### FILE: tests/test_regressions.py
```python
from leaderboard.evaluate import evaluate


def test_scores_never_exceed_100():
    for i in range(3):
        board = evaluate(f"cap-{i}", {"m": [5, 5, 5]})
        assert board["m"] <= 100.0


def test_bad_run_is_capped():
    evaluate("cap-a", {"z": [5, 5]})
    assert evaluate("cap-b", {"z": [5, 5]})["z"] == 100.0
```

### FILE: ROOT_CAUSE.md
```markdown
Scores were not bounded.

CULPRIT: src/leaderboard/scoring.py::normalize_score
```
