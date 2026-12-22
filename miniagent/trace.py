"""JSONL 执行追踪。"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any


class Tracer:
    def __init__(self, data_dir: Path | str, session_id: str):
        self.dir = Path(data_dir) / "traces"
        self.session_id = session_id
        self.turn_id = ""
        self.step = 0

    def set_context(self, *, turn_id: str | None = None, step: int | None = None) -> None:
        if turn_id is not None:
            self.turn_id = turn_id
        if step is not None:
            self.step = step

    def emit(self, event_type: str, **fields: Any) -> None:
        record = {
            "ts": round(time.time(), 3),
            "session_id": self.session_id,
            "turn_id": self.turn_id,
            "step": self.step,
            "type": event_type,
            "payload": fields,
        }
        line = json.dumps(record, ensure_ascii=False, default=str)
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            with (self.dir / f"{self.session_id}.jsonl").open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            # trace 是辅助能力，落盘失败不能影响主流程
            pass


def read_trace(data_dir: Path | str, session_id: str) -> list[dict]:
    path = Path(data_dir) / "traces" / f"{session_id}.jsonl"
    if not path.is_file():
        return []
    events: list[dict] = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    except OSError:
        return []
    return events
