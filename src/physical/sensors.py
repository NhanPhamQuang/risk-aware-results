# src/physical/sensors.py
from __future__ import annotations

import numpy as np
import traci

from config.parameters import AVERAGE_VEHICLE_SPACE


def _safe_call(default, func, *args):
    try:
        return func(*args)
    except Exception:
        return default


def _edge_id_from_lane(lane_id: str) -> str | None:
    return _safe_call(None, traci.lane.getEdgeID, lane_id)


def build_signal_lookup() -> dict[str, dict]:
    """
    Build an edge-level signal lookup from traffic-light controlled lanes.

    Returns:
        {
            edge_id: {
                "traffic_light_id": tl_id,
                "phase": current_phase
            }
        }
    """
    lookup: dict[str, dict] = {}

    for tl_id in traci.trafficlight.getIDList():
        phase = _safe_call(None, traci.trafficlight.getPhase, tl_id)
        lanes = _safe_call([], traci.trafficlight.getControlledLanes, tl_id)

        for lane_id in lanes:
            edge_id = _edge_id_from_lane(lane_id)
            if edge_id and not edge_id.startswith(":"):
                lookup[edge_id] = {
                    "traffic_light_id": tl_id,
                    "phase": phase,
                }

    return lookup


def collect_edge_observations(twin_state) -> dict[str, dict]:
    """
    Extract O(t) from SUMO/TraCI and return edge-level observations.

    The report defines inputs such as:
    - vehicle count
    - average speed
    - individual vehicle speeds / speed variation
    - halted vehicle count
    - edge length
    - signal state
    - network topology

    This function collects measurable variables and derives:
    - density = vehicle_count / edge_length
    - queue_length = halting_count * average_vehicle_space
    - queue_occupancy = queue_length / edge_length
    """
    signal_lookup = build_signal_lookup()
    observations: dict[str, dict] = {}

    for edge_id, data in twin_state.iter_edges():
        if edge_id.startswith(":"):
            continue

        length = float(data.get("length", 0.0) or 0.0)
        if length <= 0:
            length = 1.0

        vehicle_count = int(_safe_call(0, traci.edge.getLastStepVehicleNumber, edge_id))
        mean_speed = float(_safe_call(0.0, traci.edge.getLastStepMeanSpeed, edge_id))
        halting_count = int(_safe_call(0, traci.edge.getLastStepHaltingNumber, edge_id))
        travel_time = float(_safe_call(0.0, traci.edge.getTraveltime, edge_id))
        vehicle_ids = _safe_call([], traci.edge.getLastStepVehicleIDs, edge_id)

        vehicle_speeds = []
        for veh_id in vehicle_ids:
            speed = _safe_call(None, traci.vehicle.getSpeed, veh_id)
            if speed is not None:
                vehicle_speeds.append(float(speed))

        speed_std = float(np.std(vehicle_speeds)) if len(vehicle_speeds) >= 2 else 0.0
        density = vehicle_count / length

        queue_length = halting_count * AVERAGE_VEHICLE_SPACE
        queue_occupancy = min(queue_length / length, 1.0)

        signal = signal_lookup.get(edge_id, {})

        observations[edge_id] = {
            "vehicle_count": vehicle_count,
            "mean_speed": mean_speed,
            "speed_std": speed_std,
            "halting_count": halting_count,
            "queue_length": queue_length,
            "queue_occupancy": queue_occupancy,
            "density": density,
            "length": length,
            "travel_time": travel_time,
            "vehicle_ids": list(vehicle_ids),
            "traffic_light_id": signal.get("traffic_light_id"),
            "signal_phase": signal.get("phase"),
        }

    return observations
