# src/application/risks.py
from __future__ import annotations

import numpy as np

from config.parameters import (
    JAM_DENSITY,
    EPSILON_DOWNSTREAM_CONGESTION,
    DELTA_UPSTREAM_INSTABILITY,
    WEIGHT_CONGESTION,
    WEIGHT_INSTABILITY,
    WEIGHT_SPILLBACK,
)


def _safe_ratio(a: float, b: float, eps: float = 1e-6) -> float:
    return float(a) / (float(b) + eps)


def _bounded_component(value: float, upper: float = 1.0) -> float:
    """
    Bound local normalized components, while still allowing graph-aware
    total risk to exceed 1 through spatial contribution terms.
    """
    return max(0.0, min(float(value), upper))


def classify_risk(total: float) -> str:
    if total < 0.60:
        return "stable"
    if total < 0.80:
        return "near_critical"
    return "high"


class RiskManager:
    """
    Application Layer: Traffic Risk Assessment Module.

    Computes graph-aware risk indicators:
    - congestion risk
    - instability risk
    - spillback risk

    Output:
        R(t) = {edge_id: {congestion, instability, spillback, total, level}}
    """

    def __init__(
        self,
        jam_density: float = JAM_DENSITY,
        epsilon: float = EPSILON_DOWNSTREAM_CONGESTION,
        delta: float = DELTA_UPSTREAM_INSTABILITY,
        speed_window: int = 5,
    ):
        self.jam_density = jam_density
        self.epsilon = epsilon
        self.delta = delta
        self.speed_window = speed_window

    def _local_density_ratio(self, density: float) -> float:
        return _bounded_component(_safe_ratio(density, self.jam_density))

    def _local_instability(self, edge_id: str, data: dict, history) -> float:
        """
        Instability is estimated from temporal mean-speed history.
        If history is too short, fall back to the current cross-vehicle speed_std.
        """
        speed_series = history.get_edge_series(edge_id, "mean_speed", self.speed_window) if history else []

        if len(speed_series) >= 2:
            std = float(np.std(speed_series))
            mean = float(np.mean(speed_series))
            return _bounded_component(_safe_ratio(std, mean))

        return _bounded_component(_safe_ratio(data.get("speed_std", 0.0), data.get("mean_speed", 0.0)))

    def _downstream_congestion_effect(self, twin_state, edge_id: str) -> float:
        downstream = twin_state.downstream_edges(edge_id)
        if not downstream:
            return 0.0

        ratios = [
            self._local_density_ratio(data.get("density", 0.0))
            for _, data in downstream
        ]
        return max(ratios) if ratios else 0.0

    def _upstream_instability_effect(self, twin_state, edge_id: str, history) -> float:
        upstream = twin_state.upstream_edges(edge_id)
        if not upstream:
            return 0.0

        weight = 1.0 / max(len(upstream), 1)
        value = 0.0

        for upstream_edge_id, upstream_data in upstream:
            value += weight * self._local_instability(upstream_edge_id, upstream_data, history)

        return value

    def _downstream_spillback_effect(self, twin_state, edge_id: str) -> float:
        """
        Spillback affecting edge e is mainly caused by downstream queue occupation.
        If no downstream edge exists, use local queue occupancy as a fallback.
        """
        downstream = twin_state.downstream_edges(edge_id)

        if not downstream:
            data = twin_state.get_edge_data(edge_id)
            return _bounded_component(data.get("queue_occupancy", 0.0))

        occupancies = [
            _bounded_component(data.get("queue_occupancy", 0.0))
            for _, data in downstream
        ]
        return max(occupancies) if occupancies else 0.0

    def compute(self, twin_state, history=None) -> dict[str, dict]:
        risks: dict[str, dict] = {}

        for edge_id, data in twin_state.iter_edges():
            local_congestion = self._local_density_ratio(data.get("density", 0.0))
            downstream_congestion = self._downstream_congestion_effect(twin_state, edge_id)
            congestion = local_congestion + self.epsilon * downstream_congestion

            local_instability = self._local_instability(edge_id, data, history)
            upstream_instability = self._upstream_instability_effect(twin_state, edge_id, history)
            instability = local_instability + self.delta * upstream_instability

            spillback = self._downstream_spillback_effect(twin_state, edge_id)

            total = (
                WEIGHT_CONGESTION * congestion
                + WEIGHT_INSTABILITY * instability
                + WEIGHT_SPILLBACK * spillback
            ) / (WEIGHT_CONGESTION + WEIGHT_INSTABILITY + WEIGHT_SPILLBACK)

            risk = {
                "congestion": float(congestion),
                "instability": float(instability),
                "spillback": float(spillback),
                "total": float(total),
                "level": classify_risk(total),
            }

            risks[edge_id] = risk
            twin_state.update_edge_risk(edge_id, risk)

        return risks
