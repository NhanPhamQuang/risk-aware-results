# src/application/control.py
from __future__ import annotations

import traci

from config.parameters import (
    LAMBDA_CONGESTION,
    LAMBDA_INSTABILITY,
    LAMBDA_SPILLBACK,
    MIN_GREEN,
    MAX_GREEN,
    MIN_SWITCH_INTERVAL,
    HIGH_RISK_THRESHOLD,
    YELLOW_TIME,
    ALL_RED_TIME,
)


def _safe_call(default, func, *args):
    try:
        return func(*args)
    except Exception:
        return default


class PhaseMapMixin:
    """
    Builds mapping:
        traffic light -> phase index -> served SUMO edge IDs

    This is necessary because a risk-aware controller must select the phase
    associated with high-risk incoming edges, not simply switch to current_phase + 1.

    Important implementation note:
    - This class reads phases from the original SUMO traffic-light program.
    - It does NOT create custom one-state programs with setRedYellowGreenState().
      Creating custom states can collapse the allowed phase range to [0, 0], which
      causes errors such as: "phase index 2 is not in allowed range [0,0]".
    """

    def __init__(self):
        self.phase_map: dict[str, dict[int, set[str]]] = {}
        self._phase_cache: dict[str, list] = {}
        self._yellow_phase_cache: dict[tuple[str, int], int | None] = {}
        self._all_red_phase_cache: dict[str, int | None] = {}

    def _edge_id_from_lane(self, lane_id: str) -> str | None:
        return _safe_call(None, traci.lane.getEdgeID, lane_id)

    def _logic_phases(self, tl_id: str):
        """Return the phase list from the original traffic-light program."""
        if tl_id in self._phase_cache:
            return self._phase_cache[tl_id]

        logic_defs = _safe_call([], traci.trafficlight.getCompleteRedYellowGreenDefinition, tl_id)
        if not logic_defs:
            self._phase_cache[tl_id] = []
            return []

        phases = list(logic_defs[0].phases)
        self._phase_cache[tl_id] = phases
        return phases

    def _phase_count(self, tl_id: str) -> int:
        phases = self._logic_phases(tl_id)
        if phases:
            return len(phases)
        return int(_safe_call(0, traci.trafficlight.getPhaseNumber, tl_id))

    def _is_valid_phase(self, tl_id: str, phase_idx: int) -> bool:
        return 0 <= int(phase_idx) < self._phase_count(tl_id)

    def _phase_state(self, tl_id: str, phase_idx: int) -> str | None:
        phases = self._logic_phases(tl_id)
        if not phases or phase_idx < 0 or phase_idx >= len(phases):
            return None
        return phases[phase_idx].state

    @staticmethod
    def _is_green_state(state: str) -> bool:
        return any(signal in ("G", "g") for signal in state)

    @staticmethod
    def _is_yellow_state(state: str) -> bool:
        return "y" in state and not any(signal in ("G", "g") for signal in state)

    @staticmethod
    def _is_all_red_state(state: str) -> bool:
        return bool(state) and all(signal == "r" for signal in state)

    def _find_yellow_phase_after(self, tl_id: str, current_phase: int) -> int | None:
        """
        Find an existing yellow phase from the SUMO signal program.

        We intentionally avoid traci.trafficlight.setRedYellowGreenState() here.
        That API creates a temporary custom state and can make the controller lose
        the original phase indices, producing the [0,0] allowed range error.
        """
        current_phase = int(current_phase)
        cache_key = (tl_id, current_phase)
        if cache_key in self._yellow_phase_cache:
            return self._yellow_phase_cache[cache_key]

        phases = self._logic_phases(tl_id)
        n = len(phases)
        if n <= 1:
            self._yellow_phase_cache[cache_key] = None
            return None

        # First preference: the next phase in the original SUMO program.
        next_idx = (current_phase + 1) % n
        next_state = phases[next_idx].state
        if self._is_yellow_state(next_state):
            self._yellow_phase_cache[cache_key] = next_idx
            return next_idx

        # Fallback: search forward for the nearest yellow phase.
        for offset in range(1, n + 1):
            idx = (current_phase + offset) % n
            state = phases[idx].state
            if self._is_yellow_state(state):
                self._yellow_phase_cache[cache_key] = idx
                return idx

        self._yellow_phase_cache[cache_key] = None
        return None

    def _find_all_red_phase(self, tl_id: str) -> int | None:
        if tl_id in self._all_red_phase_cache:
            return self._all_red_phase_cache[tl_id]

        for idx, phase in enumerate(self._logic_phases(tl_id)):
            if self._is_all_red_state(phase.state):
                self._all_red_phase_cache[tl_id] = idx
                return idx

        self._all_red_phase_cache[tl_id] = None
        return None

    def build_phase_map(self, tl_id: str) -> dict[int, set[str]]:
        if tl_id in self.phase_map:
            return self.phase_map[tl_id]

        lanes = _safe_call([], traci.trafficlight.getControlledLanes, tl_id)
        phases = self._logic_phases(tl_id)

        phase_to_edges: dict[int, set[str]] = {}

        for phase_idx, phase in enumerate(phases):
            served_edges = set()

            # Only green phases can serve traffic.
            if not self._is_green_state(phase.state):
                continue

            for signal_idx, signal in enumerate(phase.state):
                if signal not in ("G", "g"):
                    continue

                if signal_idx >= len(lanes):
                    continue

                lane_id = lanes[signal_idx]
                edge_id = self._edge_id_from_lane(lane_id)

                if edge_id and not edge_id.startswith(":"):
                    served_edges.add(edge_id)

            # Keep only phases that actually serve at least one edge.
            if served_edges:
                phase_to_edges[phase_idx] = served_edges

        self.phase_map[tl_id] = phase_to_edges
        return phase_to_edges


class SafeSignalTransitionMixin(PhaseMapMixin):
    """
    Safe phase switching helper used by all adaptive controllers.

    Version v4.3 important fix:
    - Do NOT use setRedYellowGreenState() for yellow/all-red.
    - Only use existing SUMO phase indices from the original TLS program.

    Why:
    Calling setRedYellowGreenState() can put the TLS into a temporary custom
    program with only one phase. After that, a later call such as setPhase(tl, 2)
    fails with:
        "The phase index 2 is not in the allowed range [0,0]."

    Runtime behavior:
        current green -> existing yellow phase -> optional existing all-red phase -> target green

    If ALL_RED_TIME = 0, the transition is:
        current green -> existing yellow phase -> target green
    """

    def __init__(
        self,
        min_green: int = MIN_GREEN,
        max_green: int = MAX_GREEN,
        min_switch_interval: int = MIN_SWITCH_INTERVAL,
        yellow_time: int = YELLOW_TIME,
        all_red_time: int = ALL_RED_TIME,
    ):
        super().__init__()
        self.min_green = int(min_green)
        self.max_green = int(max_green)
        self.min_switch_interval = int(min_switch_interval)
        self.yellow_time = int(yellow_time)
        self.all_red_time = int(all_red_time)
        self.last_switch_time: dict[str, float] = {}
        self.pending_transitions: dict[str, dict] = {}

    def _set_phase_if_valid(self, tl_id: str, phase_idx: int, duration: int | None = None) -> bool:
        phase_idx = int(phase_idx)
        if not self._is_valid_phase(tl_id, phase_idx):
            phase_count = self._phase_count(tl_id)
            print(
                f"[WARN] TL={tl_id} invalid phase {phase_idx}; "
                f"valid range is [0,{max(phase_count - 1, 0)}]. Skipping."
            )
            return False

        _safe_call(None, traci.trafficlight.setPhase, tl_id, phase_idx)
        if duration is not None:
            _safe_call(None, traci.trafficlight.setPhaseDuration, tl_id, int(duration))
        return True

    def _progress_pending_transition(self, tl_id: str, sim_time: float) -> bool:
        pending = self.pending_transitions.get(tl_id)
        if not pending:
            return False

        stage = pending.get("stage")

        if stage == "yellow" and sim_time >= float(pending["yellow_until"]):
            # Most stable temporary setting: ALL_RED_TIME = 0.
            # In that case, go straight from the existing yellow phase to target green.
            if self.all_red_time <= 0:
                target_phase = int(pending["target_phase"])
                green_time = int(pending["green_time"])
                ok = self._set_phase_if_valid(tl_id, target_phase, green_time)
                if ok:
                    self.last_switch_time[tl_id] = sim_time
                    print(f"[CONTROL] t={sim_time:.0f} TL={tl_id} yellow -> phase {target_phase} green={green_time}s")
                self.pending_transitions.pop(tl_id, None)
                return True

            all_red_phase = pending.get("all_red_phase")
            if all_red_phase is None:
                # No existing all-red phase in the SUMO program. Avoid custom RYG state;
                # skip all-red and go to target green instead.
                target_phase = int(pending["target_phase"])
                green_time = int(pending["green_time"])
                ok = self._set_phase_if_valid(tl_id, target_phase, green_time)
                if ok:
                    self.last_switch_time[tl_id] = sim_time
                    print(f"[CONTROL] t={sim_time:.0f} TL={tl_id} yellow -> phase {target_phase} green={green_time}s (no all-red phase found)")
                self.pending_transitions.pop(tl_id, None)
                return True

            ok = self._set_phase_if_valid(tl_id, int(all_red_phase), self.all_red_time)
            if ok:
                pending["stage"] = "all_red"
                print(f"[CONTROL] t={sim_time:.0f} TL={tl_id} yellow -> all-red phase {all_red_phase} ({self.all_red_time}s)")
            else:
                self.pending_transitions.pop(tl_id, None)
            return True

        if stage == "all_red" and sim_time >= float(pending["all_red_until"]):
            target_phase = int(pending["target_phase"])
            green_time = int(pending["green_time"])
            ok = self._set_phase_if_valid(tl_id, target_phase, green_time)
            if ok:
                self.last_switch_time[tl_id] = sim_time
                print(f"[CONTROL] t={sim_time:.0f} TL={tl_id} all-red -> phase {target_phase} green={green_time}s")
            self.pending_transitions.pop(tl_id, None)
            return True

        return True

    def _start_safe_transition(self, tl_id: str, target_phase: int, green_time: int, sim_time: float, phase_score: float | None = None) -> None:
        target_phase = int(target_phase)
        green_time = int(green_time)

        if not self._is_valid_phase(tl_id, target_phase):
            phase_count = self._phase_count(tl_id)
            print(
                f"[WARN] TL={tl_id} target_phase={target_phase} is invalid; "
                f"phase_count={phase_count}. Action ignored."
            )
            return

        current_phase = _safe_call(None, traci.trafficlight.getPhase, tl_id)
        if current_phase is None:
            return

        yellow_phase = self._find_yellow_phase_after(tl_id, int(current_phase))
        all_red_phase = self._find_all_red_phase(tl_id) if self.all_red_time > 0 else None

        # If the SUMO program has no yellow phase, avoid setRedYellowGreenState().
        # Switch directly as a fallback rather than crashing the experiment.
        if yellow_phase is None or self.yellow_time <= 0:
            ok = self._set_phase_if_valid(tl_id, target_phase, green_time)
            if ok:
                self.last_switch_time[tl_id] = sim_time
                print(
                    f"[WARN] t={sim_time:.0f} TL={tl_id} no existing yellow phase found; "
                    f"direct switch -> phase {target_phase} green={green_time}s"
                )
            return

        ok = self._set_phase_if_valid(tl_id, int(yellow_phase), self.yellow_time)
        if not ok:
            return

        self.pending_transitions[tl_id] = {
            "stage": "yellow",
            "target_phase": target_phase,
            "green_time": green_time,
            "phase_score": phase_score,
            "started_at": float(sim_time),
            "yellow_until": float(sim_time + self.yellow_time),
            "all_red_until": float(sim_time + self.yellow_time + max(self.all_red_time, 0)),
            "yellow_phase": int(yellow_phase),
            "all_red_phase": all_red_phase,
        }

        score_txt = "" if phase_score is None else f" score={phase_score:.3f}"
        all_red_txt = "disabled" if self.all_red_time <= 0 else f"{self.all_red_time}s"
        print(
            f"[CONTROL] t={sim_time:.0f} TL={tl_id} safe switch start -> "
            f"yellow_phase={yellow_phase} yellow={self.yellow_time}s all_red={all_red_txt} "
            f"target_phase={target_phase} green={green_time}s{score_txt}"
        )

    def apply(self, actions: dict[str, dict]) -> None:
        sim_time = float(_safe_call(0.0, traci.simulation.getTime))

        # First progress any already-started transition. This must run even when
        # no new decision is produced on the current step.
        for tl_id in list(self.pending_transitions):
            self._progress_pending_transition(tl_id, sim_time)

        # Then handle new decisions. If a traffic light is still in yellow/all-red,
        # skip its new action until the transition finishes.
        for tl_id, action in actions.items():
            if tl_id in self.pending_transitions:
                continue

            target_phase = int(action["target_phase"])
            green_time = int(action["green_time"])
            phase_score = action.get("phase_score")
            current_phase = _safe_call(None, traci.trafficlight.getPhase, tl_id)

            if current_phase is None:
                continue

            if not self._is_valid_phase(tl_id, target_phase):
                phase_count = self._phase_count(tl_id)
                print(
                    f"[WARN] TL={tl_id} decision target_phase={target_phase} invalid; "
                    f"phase_count={phase_count}. Ignored."
                )
                continue

            # If already in the selected phase, just update/extend duration.
            if int(current_phase) == target_phase:
                _safe_call(None, traci.trafficlight.setPhaseDuration, tl_id, green_time)
                continue

            last_switch = self.last_switch_time.get(tl_id, -1e9)
            if sim_time - last_switch < self.min_switch_interval:
                continue

            self._start_safe_transition(tl_id, target_phase, green_time, sim_time, phase_score)


class RiskAwareSignalController(SafeSignalTransitionMixin):
    """
    Application Layer: Risk-aware Adaptive Control Module.

    Input:
        X(t), R(t)

    Output:
        a_t = selected phase + adjusted green time

    Priority score:
        P_e = lambda_c Rc_e + lambda_i Ri_e - lambda_s Rs_e

    Intuition:
    - high congestion risk and instability risk should receive service
    - high spillback risk means downstream is saturated, so inflow should be restricted
    """

    def edge_priority(self, edge_id: str, risks: dict[str, dict]) -> float:
        r = risks.get(edge_id)
        if not r:
            return 0.0

        return (
            LAMBDA_CONGESTION * r.get("congestion", 0.0)
            + LAMBDA_INSTABILITY * r.get("instability", 0.0)
            - LAMBDA_SPILLBACK * r.get("spillback", 0.0)
        )

    def phase_priority(self, served_edges: set[str], risks: dict[str, dict]) -> float:
        if not served_edges:
            return 0.0

        return sum(self.edge_priority(edge_id, risks) for edge_id in served_edges)

    def compute_green_time(self, phase_score: float, served_edges: set[str], risks: dict[str, dict]) -> int:
        if not served_edges:
            return self.min_green

        avg_score = max(0.0, phase_score / max(len(served_edges), 1))
        avg_score = min(avg_score, 1.0)

        green = self.min_green + avg_score * (self.max_green - self.min_green)

        # Extra extension if at least one served edge has high total risk.
        if any(risks.get(edge_id, {}).get("total", 0.0) >= HIGH_RISK_THRESHOLD for edge_id in served_edges):
            green *= 1.15

        return int(max(self.min_green, min(green, self.max_green)))

    def _traffic_lights_from_state(self, twin_state) -> set[str]:
        tls = set()

        for _, data in twin_state.iter_edges():
            tl_id = data.get("traffic_light_id")
            if tl_id:
                tls.add(tl_id)

        # Fallback: use all traffic lights if no edge has been mapped yet.
        if not tls:
            tls = set(_safe_call([], traci.trafficlight.getIDList))

        return tls

    def decide(self, twin_state, risks: dict[str, dict]) -> dict[str, dict]:
        actions: dict[str, dict] = {}

        for tl_id in self._traffic_lights_from_state(twin_state):
            phase_to_edges = self.build_phase_map(tl_id)

            if not phase_to_edges:
                continue

            best_phase = None
            best_edges = set()
            best_score = float("-inf")

            for phase_idx, served_edges in phase_to_edges.items():
                if not self._is_valid_phase(tl_id, phase_idx):
                    continue

                score = self.phase_priority(served_edges, risks)

                if score > best_score:
                    best_score = score
                    best_phase = phase_idx
                    best_edges = served_edges

            if best_phase is None:
                continue

            green_time = self.compute_green_time(best_score, best_edges, risks)

            actions[tl_id] = {
                "target_phase": int(best_phase),
                "green_time": int(green_time),
                "phase_score": float(best_score),
                "served_edges": sorted(best_edges),
            }

        return actions
