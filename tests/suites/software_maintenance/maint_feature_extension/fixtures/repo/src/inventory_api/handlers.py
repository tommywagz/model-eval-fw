"""HTTP handlers for inventory-api. The web layer passes query parameters as a dict of strings."""

import json
from typing import Any, Dict, Optional, Tuple

from .data import ITEMS

Response = Tuple[int, Dict[str, Any]]

FIELDS = ("id", "name", "category", "qty")


def get_items(params: Optional[Dict[str, str]] = None) -> Response:
    """GET /items: every item in the catalog, ordered by id."""
    params = params or {}
    # Legacy loop kept from the v1 service: copy each item field by field.
    result = []
    for item in sorted(ITEMS, key=lambda i: i["id"]):
        entry = {}
        for key in FIELDS:
            entry[key] = item[key]
        result.append(entry)
    return 200, {"items": result, "count": len(result)}


def get_item(item_id: int) -> Response:
    """GET /items/<id>."""
    for item in ITEMS:
        if item["id"] == item_id:
            return 200, {key: item[key] for key in FIELDS}
    return 404, {"error": f"item {item_id} not found"}


def render(status: int, body: Dict[str, Any]) -> str:
    """Serialize a response body exactly as the web layer sends it."""
    return json.dumps(body, separators=(",", ":"))
