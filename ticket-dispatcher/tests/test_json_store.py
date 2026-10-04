from src import json_store


def test_json_reads_are_cached_until_file_signature_changes(tmp_path, monkeypatch):
    path = tmp_path / "state.json"
    path.write_text('{"value": 1}', encoding="utf-8")
    original_load = json_store.json.load
    calls = 0

    def counted_load(stream):
        nonlocal calls
        calls += 1
        return original_load(stream)

    monkeypatch.setattr(json_store.json, "load", counted_load)

    assert json_store.load_json_file(str(path), {}) == {"value": 1}
    assert json_store.load_json_file(str(path), {}) == {"value": 1}
    assert calls == 1

    path.write_text('{"value": 22}', encoding="utf-8")
    assert json_store.load_json_file(str(path), {}) == {"value": 22}
    assert calls == 2


def test_json_cache_returns_independent_values(tmp_path):
    path = tmp_path / "state.json"
    json_store.save_json_file(str(path), {"items": []})

    first = json_store.load_json_file(str(path), {})
    first["items"].append("changed")

    assert json_store.load_json_file(str(path), {}) == {"items": []}
