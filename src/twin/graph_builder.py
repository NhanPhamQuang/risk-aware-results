# src/twin/graph_builder.py
from __future__ import annotations

from pathlib import Path
import networkx as nx
import sumolib


class GraphBuilder:
    """
    Digital Twin Layer: Graph Builder Module.

    Builds directed traffic graph G=(V,E) from SUMO network file.
    Nodes are SUMO junctions.
    Directed edges are SUMO road segments.

    MultiDiGraph is used to avoid overwriting parallel SUMO edges between the same nodes.
    """

    def __init__(self, net_file: str):
        self.net_file = net_file

    def build(self) -> nx.MultiDiGraph:
        if not Path(self.net_file).exists():
            raise FileNotFoundError(f"SUMO network file not found: {self.net_file}")

        net = sumolib.net.readNet(self.net_file)
        G = nx.MultiDiGraph()

        for edge in net.getEdges():
            edge_id = edge.getID()

            # Ignore internal SUMO edges.
            if edge_id.startswith(":"):
                continue

            from_node = edge.getFromNode().getID()
            to_node = edge.getToNode().getID()
            lanes = [lane.getID() for lane in edge.getLanes()]

            length = float(edge.getLength())
            free_flow_speed = float(edge.getSpeed())

            G.add_node(from_node, node_id=from_node)
            G.add_node(to_node, node_id=to_node)

            G.add_edge(
                from_node,
                to_node,
                key=edge_id,
                edge_id=edge_id,
                from_node=from_node,
                to_node=to_node,
                lanes=lanes,
                length=length,
                free_flow_speed=free_flow_speed,

                # Dynamic traffic state X(t)
                vehicle_count=0,
                density=0.0,
                mean_speed=0.0,
                speed_std=0.0,
                halting_count=0,
                queue_length=0.0,
                queue_occupancy=0.0,
                travel_time=0.0,
                traffic_light_id=None,
                signal_phase=None,

                # Risk state R(t)
                congestion_risk=0.0,
                instability_risk=0.0,
                spillback_risk=0.0,
                total_risk=0.0,
                risk_level="stable",
            )

        print(f"[GRAPH] Built graph with {G.number_of_nodes()} nodes and {G.number_of_edges()} edges")
        return G
