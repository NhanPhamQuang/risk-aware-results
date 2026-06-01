# src/twin/state.py
from __future__ import annotations

import copy
import networkx as nx


class TrafficGraphState:
    """
    Digital Twin Layer: Graph State Modeling Module.

    Represents X(t): graph-based traffic state at the current simulation time.
    """

    def __init__(self, graph: nx.MultiDiGraph):
        self.G = graph
        self.edge_index = self._build_edge_index()

    def _build_edge_index(self) -> dict[str, tuple]:
        index = {}
        for u, v, k, data in self.G.edges(keys=True, data=True):
            edge_id = data["edge_id"]
            index[edge_id] = (u, v, k)
        return index

    def has_edge_id(self, edge_id: str) -> bool:
        return edge_id in self.edge_index

    def get_edge_data(self, edge_id: str) -> dict:
        u, v, k = self.edge_index[edge_id]
        return self.G[u][v][k]

    def iter_edges(self):
        for _, _, _, data in self.G.edges(keys=True, data=True):
            yield data["edge_id"], data

    def update_edge_state(self, observations: dict[str, dict]) -> None:
        """
        Map O(t) into X(t).
        """
        for edge_id, obs in observations.items():
            if not self.has_edge_id(edge_id):
                continue

            data = self.get_edge_data(edge_id)
            for key, value in obs.items():
                if key in data:
                    data[key] = value

    def update_edge_risk(self, edge_id: str, risk: dict) -> None:
        if not self.has_edge_id(edge_id):
            return

        data = self.get_edge_data(edge_id)
        data["congestion_risk"] = risk.get("congestion", 0.0)
        data["instability_risk"] = risk.get("instability", 0.0)
        data["spillback_risk"] = risk.get("spillback", 0.0)
        data["total_risk"] = risk.get("total", 0.0)
        data["risk_level"] = risk.get("level", "stable")

    def downstream_edges(self, edge_id: str) -> list[tuple[str, dict]]:
        """
        N+(e): edges leaving the downstream node of e.
        """
        if not self.has_edge_id(edge_id):
            return []

        _, downstream_node, _ = self.edge_index[edge_id]
        result = []

        for _, v2, k2, data in self.G.out_edges(downstream_node, keys=True, data=True):
            if data["edge_id"] != edge_id:
                result.append((data["edge_id"], data))

        return result

    def upstream_edges(self, edge_id: str) -> list[tuple[str, dict]]:
        """
        N-(e): edges entering the upstream node of e.
        """
        if not self.has_edge_id(edge_id):
            return []

        upstream_node, _, _ = self.edge_index[edge_id]
        result = []

        for u2, _, k2, data in self.G.in_edges(upstream_node, keys=True, data=True):
            if data["edge_id"] != edge_id:
                result.append((data["edge_id"], data))

        return result

    def snapshot(self) -> dict[str, dict]:
        """
        Lightweight snapshot for H_t.
        """
        snap = {}
        keys = [
            "vehicle_count",
            "density",
            "mean_speed",
            "speed_std",
            "halting_count",
            "queue_length",
            "queue_occupancy",
            "travel_time",
            "traffic_light_id",
            "signal_phase",
            "congestion_risk",
            "instability_risk",
            "spillback_risk",
            "total_risk",
            "risk_level",
        ]

        for edge_id, data in self.iter_edges():
            snap[edge_id] = {key: copy.deepcopy(data.get(key)) for key in keys}

        return snap
