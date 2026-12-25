"""Tests for the resume / retry logic of step 8 (no database needed)."""

import json

import src.cardinality.collect_counts as cc


def setup(tmp_path, monkeypatch, cards, status):
    monkeypatch.setattr(cc, "CARDS_DIR", tmp_path / "cards")
    monkeypatch.setattr(cc, "STATUS_DIR", tmp_path / "status")
    cc.write_json(tmp_path / "cards" / "q.json", cards)
    cc.write_json(tmp_path / "status" / "q.json", status)


def test_todo_skips_done_and_failed(tmp_path, monkeypatch):
    cards = {k: {"pg_est": 1, "true": None} for k in ["a", "a-b", "b", "c", "d", "e"]}
    cards["a"]["true"] = 5                                         # done
    status = {"b": {"status": "timeout", "limit_s": 60},           # retry at 600
              "c": {"status": "error", "limit_s": 60},             # never retried
              "d": {"status": "too_big", "limit_s": 60},           # never retried
              "e": {"status": "timeout", "limit_s": 600}}          # already tried at 600
    setup(tmp_path, monkeypatch, cards, status)
    assert cc.todo("q", 60) == ["a-b"]
    assert cc.todo("q", 600) == ["b", "a-b"]                       # small sub-queries first
    assert cc.todo("q", 3600) == ["b", "e", "a-b"]


def test_write_json_leaves_no_temp_file(tmp_path):
    path = tmp_path / "x.json"
    cc.write_json(path, {"a": 1})
    assert json.loads(path.read_text()) == {"a": 1}
    assert list(tmp_path.iterdir()) == [path]
