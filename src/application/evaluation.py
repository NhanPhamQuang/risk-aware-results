# src/application/evaluation.py
from __future__ import annotations

from pathlib import Path
import numpy as np
import pandas as pd
import traci

from config.parameters import RISK_THRESHOLD, FREE_FLOW_DELAY
from src.utils.io import ensure_dir


def _safe_call(default, func, *args):
    try:
        return func(*args)
    except Exception:
        return default


def _mean(values) -> float:
    values = list(values)
    return float(np.mean(values)) if values else 0.0


def _max(values) -> float:
    values = list(values)
    return float(np.max(values)) if values else 0.0


def _safe_ratio(numerator: float, denominator: float, eps: float = 1e-6) -> float:
    return float(numerator) / (float(denominator) + eps)


class EvaluationManager:
    """
    Application Layer: Performance Monitoring and Feedback Module.

    This class logs M(t) and is aligned with the report's 13 evaluation metrics:

    Risk metrics:
        1. delay_risk
        2. imbalance_risk
        3. network_stress_risk
        4. avg_network_risk / mean risk
        5. max_edge_risk / max risk
        6. time_above_threshold

    Dynamic risk metrics:
        7. time_to_threshold
        8. risk_growth_rate
        9. latest_recovery_time

    MOE / traffic performance metrics:
        10. avg_travel_time
        11. avg_delay
        12. throughput_step / total_throughput

    Stability metric:
        13. speed_variance

    Additional implementation metrics are also logged:
        - sync_time
        - num_actions
        - avg density, speed, queue occupancy
        - risk components: congestion, instability, spillback
    """

    def __init__(
        self,
        risk_threshold: float = RISK_THRESHOLD,
        free_flow_delay: float = FREE_FLOW_DELAY,
    ):
        self.risk_threshold = risk_threshold
        self.free_flow_delay = free_flow_delay
        self.history: list[dict] = []

        self.first_threshold_step: int | None = None
        self.in_high_risk = False
        self.current_recovery_start: int | None = None
        self.recovery_times: list[int] = []
        self.time_above_threshold = 0

    # =========================================================
    # Traffic Performance / MOE Metrics
    # =========================================================
    def _traffic_metrics(self, twin_state) -> dict:
        densities = []
        speeds = []
        queue_occupancies = []
        queue_lengths = []
        travel_times = []
        speed_stds = []
        halting_counts = []

        for _, data in twin_state.iter_edges():
            densities.append(data.get("density", 0.0))
            speeds.append(data.get("mean_speed", 0.0))
            queue_occupancies.append(data.get("queue_occupancy", 0.0))
            queue_lengths.append(data.get("queue_length", 0.0))
            travel_times.append(data.get("travel_time", 0.0))
            speed_stds.append(data.get("speed_std", 0.0))
            halting_counts.append(data.get("halting_count", 0))

        vehicle_ids = _safe_call([], traci.vehicle.getIDList)
        waiting_times = [
            float(_safe_call(0.0, traci.vehicle.getWaitingTime, veh_id))
            for veh_id in vehicle_ids
        ]

        return {
            "avg_density": _mean(densities),
            "avg_speed": _mean(speeds),
            "avg_queue_occupancy": _mean(queue_occupancies),
            "avg_queue_length": _mean(queue_lengths),
            "avg_halting_count": _mean(halting_counts),
            "avg_travel_time": _mean(travel_times),
            "avg_delay": _mean(waiting_times),
            "speed_variance": float(np.var(speeds)) if speeds else 0.0,
            "avg_cross_vehicle_speed_std": _mean(speed_stds),
            "throughput_step": int(_safe_call(0, traci.simulation.getArrivedNumber)),
            "active_vehicles": int(len(vehicle_ids)),
        }

    # =========================================================
    # Risk Metrics
    # =========================================================
    def _risk_metrics(self, risks: dict[str, dict]) -> dict:
        total_risks = [r.get("total", 0.0) for r in risks.values()]
        congestion = [r.get("congestion", 0.0) for r in risks.values()]
        instability = [r.get("instability", 0.0) for r in risks.values()]
        spillback = [r.get("spillback", 0.0) for r in risks.values()]

        worst_edge_id = None
        worst_edge_risk = 0.0
        if risks:
            worst_edge_id, worst_risk = max(
                risks.items(),
                key=lambda item: item[1].get("total", 0.0),
            )
            worst_edge_risk = float(worst_risk.get("total", 0.0))

        return {
            "avg_network_risk": _mean(total_risks),          # Mean Risk
            "max_edge_risk": _max(total_risks),             # Max Risk
            "avg_congestion_risk": _mean(congestion),
            "max_congestion_risk": _max(congestion),
            "avg_instability_risk": _mean(instability),
            "max_instability_risk": _max(instability),
            "avg_spillback_risk": _mean(spillback),
            "max_spillback_risk": _max(spillback),
            "high_risk_edges": int(sum(1 for value in total_risks if value >= self.risk_threshold)),
            "worst_edge_id": worst_edge_id,
            "worst_edge_risk": worst_edge_risk,
        }

    def _delay_risk(self, avg_delay: float) -> float:
        """
        R_delay = max((D - D_free) / D_free, 0)

        D_free is configurable in config/parameters.py.
        """
        return max(0.0, _safe_ratio(avg_delay - self.free_flow_delay, self.free_flow_delay))

    def _queue_groups(self, twin_state) -> dict[str, list[float]]:
        """
        Group queue lengths by traffic light if available.
        Fallback: group by downstream node / intersection.

        This approximates directional queue competition at an intersection.
        """
        groups: dict[str, list[float]] = {}

        for _, data in twin_state.iter_edges():
            group_key = data.get("traffic_light_id") or data.get("to_node") or "network"
            groups.setdefault(str(group_key), []).append(float(data.get("queue_length", 0.0)))

        return groups

    def _imbalance_risk(self, twin_state) -> float:
        """
        R_imbalance = average_i std(Q_i,j) / mean(Q_i,j)

        Computed across queue lengths competing at the same traffic light/intersection.
        """
        group_values = []

        for queues in self._queue_groups(twin_state).values():
            if len(queues) < 2:
                continue
            mean_q = float(np.mean(queues))
            if mean_q <= 1e-6:
                group_values.append(0.0)
            else:
                group_values.append(float(np.std(queues)) / mean_q)

        return _mean(group_values)

    def _network_stress_risk(self, twin_state) -> float:
        """
        R_stress = total queue accumulation / total storage capacity.

        queue_length and length are both measured in meters, so the ratio is dimensionless.
        """
        total_queue = 0.0
        total_capacity = 0.0

        for _, data in twin_state.iter_edges():
            total_queue += float(data.get("queue_length", 0.0))
            total_capacity += max(float(data.get("length", 0.0)), 0.0)

        return max(0.0, min(_safe_ratio(total_queue, total_capacity), 1.0))

    def _report_risk_metrics(self, twin_state, traffic_metrics: dict, risk_metrics: dict) -> dict:
        """
        Report-level risk indicators from Chapter 9.
        """
        return {
            "delay_risk": self._delay_risk(traffic_metrics["avg_delay"]),
            "imbalance_risk": self._imbalance_risk(twin_state),
            "network_stress_risk": self._network_stress_risk(twin_state),
            "mean_risk": risk_metrics["avg_network_risk"],
            "max_risk": risk_metrics["max_edge_risk"],
        }

    # =========================================================
    # Dynamic Risk Metrics
    # =========================================================
    def _dynamic_risk_metrics(self, step: int, avg_risk: float) -> dict:
        previous_avg = self.history[-1]["avg_network_risk"] if self.history else None
        risk_growth_rate = 0.0 if previous_avg is None else avg_risk - previous_avg

        if avg_risk >= self.risk_threshold:
            self.time_above_threshold += 1

        if avg_risk >= self.risk_threshold and self.first_threshold_step is None:
            self.first_threshold_step = step

        if avg_risk >= self.risk_threshold and not self.in_high_risk:
            self.in_high_risk = True
            self.current_recovery_start = step

        if avg_risk < self.risk_threshold and self.in_high_risk:
            self.in_high_risk = False
            if self.current_recovery_start is not None:
                self.recovery_times.append(step - self.current_recovery_start)
            self.current_recovery_start = None

        return {
            "time_above_threshold": int(self.time_above_threshold),
            "risk_growth_rate": float(risk_growth_rate),
            "time_to_threshold": self.first_threshold_step,
            "latest_recovery_time": self.recovery_times[-1] if self.recovery_times else None,
        }

    # =========================================================
    # Public API
    # =========================================================
    def log(self, step: int, twin_state, risks: dict, actions: dict, sync_time: float) -> dict:
        traffic_metrics = self._traffic_metrics(twin_state)
        risk_metrics = self._risk_metrics(risks)
        report_risk_metrics = self._report_risk_metrics(twin_state, traffic_metrics, risk_metrics)
        dynamic_metrics = self._dynamic_risk_metrics(step, risk_metrics["avg_network_risk"])

        entry = {
            "step": int(step),
            "sync_time": float(sync_time),
            "num_actions": int(len(actions)),
            **traffic_metrics,
            **risk_metrics,
            **report_risk_metrics,
            **dynamic_metrics,
        }

        self.history.append(entry)
        return entry

    def summarize(self) -> dict:
        if not self.history:
            return {}

        df = pd.DataFrame(self.history)

        summary = {
            # MOE / performance
            "avg_speed": float(df["avg_speed"].mean()),
            "avg_queue_occupancy": float(df["avg_queue_occupancy"].mean()),
            "avg_queue_length": float(df["avg_queue_length"].mean()),
            "avg_delay": float(df["avg_delay"].mean()),
            "avg_travel_time": float(df["avg_travel_time"].mean()),
            "total_throughput": int(df["throughput_step"].sum()),
            "speed_variance": float(df["speed_variance"].mean()),

            # report-level risk metrics
            "delay_risk": float(df["delay_risk"].mean()),
            "imbalance_risk": float(df["imbalance_risk"].mean()),
            "network_stress_risk": float(df["network_stress_risk"].mean()),
            "mean_risk": float(df["mean_risk"].mean()),
            "max_risk": float(df["max_risk"].max()),
            "time_above_threshold": int(df["time_above_threshold"].max()),

            # original risk components
            "avg_network_risk": float(df["avg_network_risk"].mean()),
            "max_edge_risk": float(df["max_edge_risk"].max()),
            "avg_congestion_risk": float(df["avg_congestion_risk"].mean()),
            "max_congestion_risk": float(df["max_congestion_risk"].max()),
            "avg_instability_risk": float(df["avg_instability_risk"].mean()),
            "max_instability_risk": float(df["max_instability_risk"].max()),
            "avg_spillback_risk": float(df["avg_spillback_risk"].mean()),
            "max_spillback_risk": float(df["max_spillback_risk"].max()),

            # dynamic
            "time_to_threshold": self.first_threshold_step,
            "avg_risk_growth_rate": float(df["risk_growth_rate"].mean()),
            "max_risk_growth_rate": float(df["risk_growth_rate"].max()),
            "avg_recovery_time": float(np.mean(self.recovery_times)) if self.recovery_times else None,

            # synchronization
            "avg_sync_time": float(df["sync_time"].mean()),
            "max_sync_time": float(df["sync_time"].max()),
        }

        return summary

    def export_csv(self, path: str = "outputs/metrics/run_metrics.csv") -> None:
        ensure_dir(Path(path).parent)
        pd.DataFrame(self.history).to_csv(path, index=False)
        print(f"[EVAL] Metrics exported to {path}")

    @staticmethod
    def risk_reduction(baseline_risk: float, proposed_risk: float) -> float:
        if baseline_risk <= 0:
            return 0.0
        return (baseline_risk - proposed_risk) / baseline_risk * 100.0
