"""收益看板的增量响应。游标失效时由完整快照恢复。"""
from collections import OrderedDict
import hashlib
import json
import threading


class RevenueSnapshotHistory:
    def __init__(self, max_entries=128):
        self._max_entries = max_entries
        self._history = OrderedDict()
        self._lock = threading.Lock()

    def changes(self, scope, cursor, *, rows, prices):
        sections = {
            "rows": {row["job_id"]: row for row in rows},
            "orders": {price["order_id"]: price for price in prices},
        }
        fingerprints = {
            section: {
                key: hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()
                for key, value in values.items()
            }
            for section, values in sections.items()
        }
        revision = hashlib.sha256(json.dumps(fingerprints, sort_keys=True).encode()).hexdigest()
        with self._lock:
            base = self._history.get((scope, cursor))
            key = (scope, revision)
            self._history[key] = fingerprints
            self._history.move_to_end(key)
            if len(self._history) > self._max_entries:
                self._history.popitem(last=False)
        response = {"cursor": revision, "full": base is None}
        for section, values in sections.items():
            previous = base[section] if base is not None else {}
            response[section] = [
                value for key, value in values.items()
                if fingerprints[section][key] != previous.get(key)
            ]
            response[f"removed_{section}"] = sorted(previous.keys() - values.keys())
        return response
