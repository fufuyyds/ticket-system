"""按持久化行号翻页。实时行和归档行共享来源标识，保留内容相同的不同原始行。"""
from __future__ import annotations


def read_log_page(db, *, worker_id=None, task_id=None, after_id=0, before_id=None, limit=300):
    if (worker_id is None) == (task_id is None):
        raise ValueError("日志必须限定一个实例或任务")
    if worker_id is not None:
        scope = "worker_id"
        row_id = "id"
        table = "worker_logs"
        fields = "id, line, ts, source_event_uid, source_line_index, job_id, task_id"
        key = worker_id
    else:
        scope = "task_id"
        row_id = "log_id"
        table = "cpp_task_logs"
        fields = "log_id, line, created_at, source_event_uid, source_line_index, NULL, task_id"
        key = task_id
    limit = max(1, min(int(limit), 300))
    forward = bool(after_id) and before_id is None
    params = [key]
    condition = ""
    if before_id is not None or forward:
        condition = f" AND {row_id} {'>' if forward else '<'} ?"
        params.append(after_id if forward else before_id)
    params.append(limit + 1)
    rows = db.execute(
        f"SELECT {fields} FROM {table} WHERE {scope}=?{condition} "
        f"ORDER BY {row_id} {'ASC' if forward else 'DESC'} LIMIT ?", tuple(params),
    ).fetchall()
    lines = []
    for ident, line, ts, uid, index, job, task in rows[:limit]:
        lines.append({
            "id": ident, "line": line, "ts": ts, "task_id": task, "job_id": job,
            "key": f"{uid}:{index}" if uid else f"db:{ident}",
        })
    if not forward:
        lines.reverse()
    return {"lines": lines, "has_more": len(rows) > limit}


class LogSubscription:
    """订阅只收窄日志范围，权限仍由原有接口检查。旧客户端保持原行为。"""

    def __init__(self, socket):
        self.socket = socket
        self.targeted = socket.query_params.get("targeted") == "1"
        self.worker_id = ""

    def accepts(self, event):
        return not self.targeted or bool(self.worker_id and self.worker_id == event.get("worker_id"))

    async def watch(self, disconnected):
        import json

        try:
            while True:
                frame = await self.socket.receive()
                if frame.get("type") == "websocket.disconnect":
                    break
                if not self.targeted:
                    continue
                text = frame.get("text") or ""
                if not text or len(text) > 1024:
                    continue
                try:
                    message = json.loads(text)
                except ValueError:
                    continue
                if isinstance(message, dict) and message.get("type") == "watch_logs":
                    self.worker_id = str(message.get("worker_id") or "")
        except Exception:
            pass
        finally:
            disconnected.set()
