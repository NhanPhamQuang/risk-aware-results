# src/twin/history.py
from __future__ import annotations

from collections import deque


class StateHistory:
    """
    Digital Twin Layer: Historical traffic states H_t.

    Stores previous graph-state snapshots so the system can measure temporal evolution:
    - speed variation over time
    - risk growth rate
    - recovery time
    - time-to-threshold
    """

    def __init__(self, max_length: int = 300):
        self.records = deque(maxlen=max_length)

    def add(self, step: int, twin_state, risks: dict | None = None, actions: dict | None = None, metrics: dict | None = None) -> None:
        self.records.append({
            "step": step,
            "state": twin_state.snapshot(),
            "risks": risks or {},
            "actions": actions or {},
            "metrics": metrics or {},
        })

    def __len__(self) -> int:
        return len(self.records)

    def latest(self) -> dict | None:
        return self.records[-1] if self.records else None

    def get_edge_series(self, edge_id: str, variable: str, window_size: int = 5) -> list[float]:
        values = []

        for record in list(self.records)[-window_size:]:
            state = record.get("state", {})
            if edge_id in state:
                value = state[edge_id].get(variable)
                if value is not None:
                    values.append(float(value))

        return values

    def get_network_risk_series(self, window_size: int = 5) -> list[float]:
        values = []

        for record in list(self.records)[-window_size:]:
            metrics = record.get("metrics", {})
            value = metrics.get("avg_network_risk")
            if value is not None:
                values.append(float(value))

        return values
