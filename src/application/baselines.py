# src/application/baselines.py
from __future__ import annotations

import traci

from config.parameters import MIN_GREEN, MAX_GREEN, MIN_SWITCH_INTERVAL
from src.application.control import SafeSignalTransitionMixin, _safe_call


class FixedTimeController:
    """
    Baseline 1: Fixed-time control.

    SUMO's existing signal plan is left unchanged. This controller intentionally
    returns no intervention, so SUMO's default phase program, including yellow
    phases, remains active.
    """

    def decide(self, twin_state, risks):
        return {}

    def apply(self, actions):
        return None


class QueueBasedController(SafeSignalTransitionMixin):
    """
    Baseline 2: Local queue-based adaptive control.

    Selects the phase serving the largest local queue occupancy.
    Uses the same yellow + all-red safe transition mechanism as the proposed
    controller to avoid unfairly skipping signal safety intervals.
    """

    def __init__(self, min_green: int = MIN_GREEN, max_green: int = MAX_GREEN, min_switch_interval: int = MIN_SWITCH_INTERVAL):
        super().__init__(min_green=min_green, max_green=max_green, min_switch_interval=min_switch_interval)

    def decide(self, twin_state, risks):
        actions = {}

        for tl_id in traci.trafficlight.getIDList():
            phase_to_edges = self.build_phase_map(tl_id)
            if not phase_to_edges:
                continue

            best_phase = None
            best_score = -1.0
            best_edges = set()

            for phase_idx, edges in phase_to_edges.items():
                score = 0.0
                for edge_id in edges:
                    if twin_state.has_edge_id(edge_id):
                        score += twin_state.get_edge_data(edge_id).get("queue_occupancy", 0.0)

                if score > best_score:
                    best_score = score
                    best_phase = phase_idx
                    best_edges = edges

            if best_phase is not None:
                green = int(self.min_green + min(best_score, 1.0) * (self.max_green - self.min_green))
                actions[tl_id] = {
                    "target_phase": int(best_phase),
                    "green_time": int(green),
                    "phase_score": float(best_score),
                    "served_edges": sorted(best_edges),
                }

        return actions


class MaxPressureController(SafeSignalTransitionMixin):
    """
    Baseline 3: Simplified max-pressure control.

    pressure(edge) = local queue occupancy - average downstream queue occupancy
    Uses yellow + all-red safe transition before moving to a selected green phase.
    """

    def __init__(self, min_green: int = MIN_GREEN, max_green: int = MAX_GREEN, min_switch_interval: int = MIN_SWITCH_INTERVAL):
        super().__init__(min_green=min_green, max_green=max_green, min_switch_interval=min_switch_interval)

    def edge_pressure(self, twin_state, edge_id: str) -> float:
        data = twin_state.get_edge_data(edge_id)
        local_q = data.get("queue_occupancy", 0.0)

        downstream = twin_state.downstream_edges(edge_id)
        if not downstream:
            return local_q

        down_q = sum(d.get("queue_occupancy", 0.0) for _, d in downstream) / len(downstream)
        return local_q - down_q

    def decide(self, twin_state, risks):
        actions = {}

        for tl_id in traci.trafficlight.getIDList():
            phase_to_edges = self.build_phase_map(tl_id)
            if not phase_to_edges:
                continue

            best_phase = None
            best_score = float("-inf")
            best_edges = set()

            for phase_idx, edges in phase_to_edges.items():
                score = sum(
                    self.edge_pressure(twin_state, e)
                    for e in edges
                    if twin_state.has_edge_id(e)
                )

                if score > best_score:
                    best_score = score
                    best_phase = phase_idx
                    best_edges = edges

            if best_phase is not None:
                green = int(self.min_green + min(max(best_score, 0.0), 1.0) * (self.max_green - self.min_green))
                actions[tl_id] = {
                    "target_phase": int(best_phase),
                    "green_time": int(green),
                    "phase_score": float(best_score),
                    "served_edges": sorted(best_edges),
                }

        return actions
