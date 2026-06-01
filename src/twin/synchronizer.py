# src/twin/synchronizer.py
from __future__ import annotations

import time

from src.physical.sensors import collect_edge_observations


class StateSynchronizer:
    """
    Digital Twin Layer: State synchronization.

    Converts physical observations O(t) into graph-based state X(t).
    Also measures delta_t_sync for synchronization timeliness evaluation.
    """

    def sync(self, twin_state):
        start = time.perf_counter()

        observations = collect_edge_observations(twin_state)
        twin_state.update_edge_state(observations)

        end = time.perf_counter()
        delta_t_sync = end - start

        return observations, delta_t_sync
