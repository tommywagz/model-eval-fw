from inventory_api.data import ITEMS
from inventory_api.handlers import get_item, get_items, render


def test_get_items_returns_everything():
    status, body = get_items({})
    assert status == 200
    assert body["count"] == len(ITEMS)
    assert len(body["items"]) == len(ITEMS)


def test_get_items_ordered_by_id():
    _, body = get_items({})
    ids = [i["id"] for i in body["items"]]
    assert ids == sorted(ids)


def test_get_items_fields():
    _, body = get_items({})
    assert set(body["items"][0]) == {"id", "name", "category", "qty"}


def test_get_items_without_params_argument():
    assert get_items() == get_items({})


def test_get_item_found():
    status, body = get_item(1)
    assert status == 200
    assert body["id"] == 1


def test_get_item_missing():
    status, body = get_item(999)
    assert status == 404
    assert "error" in body


def test_render_is_compact_json():
    assert render(200, {"a": 1}) == '{"a":1}'
