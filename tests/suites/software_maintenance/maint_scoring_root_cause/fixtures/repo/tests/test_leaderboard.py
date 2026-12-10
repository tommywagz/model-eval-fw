from leaderboard.evaluate import evaluate
from leaderboard.report import ranking, render_table
from leaderboard.scoring import mean, normalize_score


def test_mean():
    assert mean([1, 2, 3]) == 2


def test_mean_empty():
    assert mean([]) == 0.0


def test_normalize_zero_scores():
    assert normalize_score(0, 0) == 0.0


def test_evaluate_scores_every_model():
    board = evaluate("smoke", {"model-a": [4, 4, 5, 3], "model-b": [2, 3, 2, 2]})
    assert set(board) == {"model-a", "model-b"}


def test_better_model_ranks_first():
    board = evaluate("rank", {"weak": [1, 2, 1, 2], "strong": [5, 4, 5, 5]})
    assert ranking(board) == ["strong", "weak"]


def test_ranking_ties_alphabetical():
    assert ranking({"b": 50.0, "a": 50.0}) == ["a", "b"]


def test_render_table_format():
    assert render_table({"m1": 80.0, "m2": 62.5}) == "1. m1          80.0%\n2. m2          62.5%"
