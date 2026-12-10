"""Render the leaderboard."""

from typing import Dict, List


def ranking(board: Dict[str, float]) -> List[str]:
    """Model names, best first; ties broken alphabetically."""
    return sorted(board, key=lambda m: (-board[m], m))


def render_table(board: Dict[str, float]) -> str:
    """Plain-text leaderboard, one model per line."""
    lines = [f"{i}. {model:<10} {board[model]:5.1f}%" for i, model in enumerate(ranking(board), start=1)]
    return "\n".join(lines)
