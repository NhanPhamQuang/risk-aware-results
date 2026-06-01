# main.py
from __future__ import annotations

import argparse
import traceback

from config.parameters import (
    DEFAULT_SUMO_CONFIG,
    DEFAULT_NET_FILE,
    DEFAULT_TOTAL_STEPS,
    DEFAULT_CONTROL_INTERVAL,
)
from src.physical.environment import SumoEnvironment
from src.twin.graph_builder import GraphBuilder
from src.twin.state import TrafficGraphState
from src.twin.synchronizer import StateSynchronizer
from src.twin.history import StateHistory
from src.application.risks import RiskManager
from src.application.control import RiskAwareSignalController
from src.application.baselines import FixedTimeController, QueueBasedController, MaxPressureController
from src.application.evaluation import EvaluationManager
from src.application.scenarios import ScenarioManager
from src.utils.io import write_json


CONTROLLER_CHOICES = ["fixed_time", "queue_based", "max_pressure", "risk_aware"]


PRINT_METRIC_KEYS = [
    # core runtime
    "controller",
    "scenario_type",
    "scenario_primary_risk",
    "incident_active",
    "incident_target_edges",
    "fluctuation_active",
    "fluctuation_mode",
    "fluctuation_target_edges",
    "sync_time",
    "num_actions",

    # traffic state / MOE
    "active_vehicles",
    "throughput_step",
    "avg_density",
    "avg_speed",
    "avg_queue_occupancy",
    "avg_queue_length",
    "avg_halting_count",
    "avg_travel_time",
    "avg_delay",
    "speed_variance",

    # report-level 13 metrics
    "delay_risk",
    "imbalance_risk",
    "network_stress_risk",
    "mean_risk",
    "max_risk",
    "time_above_threshold",
    "time_to_threshold",
    "risk_growth_rate",
    "latest_recovery_time",

    # risk components
    "avg_network_risk",
    "max_edge_risk",
    "avg_congestion_risk",
    "max_congestion_risk",
    "avg_instability_risk",
    "max_instability_risk",
    "avg_spillback_risk",
    "max_spillback_risk",
    "high_risk_edges",
    "worst_edge_id",
    "worst_edge_risk",
]


def parse_args():
    parser = argparse.ArgumentParser(description="Graph-based Risk-aware Digital Twin for SUMO traffic control")
    parser.add_argument("--config", default=DEFAULT_SUMO_CONFIG, help="SUMO .sumocfg path")
    parser.add_argument("--net-file", default=DEFAULT_NET_FILE, help="SUMO .net.xml path")
    parser.add_argument("--steps", type=int, default=DEFAULT_TOTAL_STEPS, help="number of simulation steps")
    parser.add_argument("--control-interval", type=int, default=DEFAULT_CONTROL_INTERVAL, help="run controller every N steps")
    parser.add_argument("--print-interval", type=int, default=50, help="print risk and evaluation metrics every N steps; use 0 to disable")
    parser.add_argument("--nogui", action="store_true", help="run SUMO without GUI")
    parser.add_argument("--controller", choices=CONTROLLER_CHOICES, default="risk_aware", help="control strategy to evaluate")
    parser.add_argument("--scenario-name", default="default", help="scenario label stored in output summary")
    parser.add_argument("--scenario-config", default=None, help="runtime scenario JSON used for disturbances/events")
    parser.add_argument("--run-id", type=int, default=1, help="repeat/run id stored in output summary")
    parser.add_argument("--metrics-out", default=None, help="output metrics CSV")
    parser.add_argument("--summary-out", default=None, help="output summary JSON")
    return parser.parse_args()


def build_controller(name: str):
    if name == "fixed_time":
        return FixedTimeController()
    if name == "queue_based":
        return QueueBasedController()
    if name == "max_pressure":
        return MaxPressureController()
    if name == "risk_aware":
        return RiskAwareSignalController()
    raise ValueError(f"Unknown controller: {name}")


def default_output_paths(controller: str, scenario_name: str, run_id: int) -> tuple[str, str]:
    base = f"outputs/experiments/{scenario_name}/{controller}/run_{run_id:02d}"
    return f"{base}_metrics.csv", f"{base}_summary.json"


def _fmt(value):
    if value is None:
        return "None"
    if isinstance(value, float):
        return f"{value:.4f}"
    return str(value)


def print_step_metrics(step: int, metrics: dict) -> None:
    """
    Print all runtime evaluation metrics every print interval.

    The first block highlights the three risk components required for the report:
    congestion, instability, and spillback. The second block prints the full metric
    dictionary used by the evaluator.
    """
    print("\n" + "=" * 88)
    print(f"[STEP {step:04d}] RISK COMPONENTS | controller={metrics.get('controller')}")
    print(
        "  "
        f"congestion(avg/max)={metrics.get('avg_congestion_risk', 0.0):.4f}/"
        f"{metrics.get('max_congestion_risk', 0.0):.4f} | "
        f"instability(avg/max)={metrics.get('avg_instability_risk', 0.0):.4f}/"
        f"{metrics.get('max_instability_risk', 0.0):.4f} | "
        f"spillback(avg/max)={metrics.get('avg_spillback_risk', 0.0):.4f}/"
        f"{metrics.get('max_spillback_risk', 0.0):.4f}"
    )
    print(
        "  "
        f"mean_risk={metrics.get('mean_risk', 0.0):.4f} | "
        f"max_risk={metrics.get('max_risk', 0.0):.4f} | "
        f"high_risk_edges={metrics.get('high_risk_edges', 0)} | "
        f"worst_edge={metrics.get('worst_edge_id')} "
        f"({metrics.get('worst_edge_risk', 0.0):.4f})"
    )

    print(f"[STEP {step:04d}] FULL EVALUATION METRICS")
    for key in PRINT_METRIC_KEYS:
        if key in metrics:
            print(f"  {key:<28}: {_fmt(metrics[key])}")
    print("=" * 88)


def run_simulation(args) -> dict:
    metrics_out, summary_out = default_output_paths(args.controller, args.scenario_name, args.run_id)
    if args.metrics_out:
        metrics_out = args.metrics_out
    if args.summary_out:
        summary_out = args.summary_out

    print("\n=== Graph-based Traffic Control Experiment ===")
    print(f"[CONFIG] Scenario         : {args.scenario_name}")
    print(f"[CONFIG] Scenario config  : {args.scenario_config}")
    print(f"[CONFIG] Controller       : {args.controller}")
    print(f"[CONFIG] Run ID           : {args.run_id}")
    print(f"[CONFIG] SUMO config      : {args.config}")
    print(f"[CONFIG] Network file     : {args.net_file}")
    print(f"[CONFIG] Total steps      : {args.steps}")
    print(f"[CONFIG] Control interval : {args.control_interval}")
    print(f"[CONFIG] Print interval   : {args.print_interval}")
    print(f"[CONFIG] GUI              : {not args.nogui}")
    print(f"[OUTPUT] Metrics CSV      : {metrics_out}")
    print(f"[OUTPUT] Summary JSON     : {summary_out}\n")

    # ===== Step 1 + 2: Build graph-based digital twin state =====
    graph = GraphBuilder(args.net_file).build()
    twin_state = TrafficGraphState(graph)

    # ===== Step 3: Physical/data interface + synchronization =====
    env = SumoEnvironment(args.config, use_gui=not args.nogui)
    synchronizer = StateSynchronizer()
    history = StateHistory(max_length=300)

    # ===== Step 4: Graph-aware risk assessment =====
    risk_manager = RiskManager()

    # ===== Step 5: Controller under experiment =====
    controller = build_controller(args.controller)

    # ===== Scenario runtime disturbances =====
    scenario_manager = ScenarioManager.from_path(args.scenario_config)

    # ===== Step 6: Evaluation and monitoring =====
    evaluator = EvaluationManager()

    try:
        env.start()

        for step in range(args.steps):
            # Apply scenario disturbance before the next SUMO step so all
            # controllers face the same operational condition.
            scenario_status = scenario_manager.apply(step, twin_state)

            env.step()

            # O(t) -> X(t)
            observations, sync_time = synchronizer.sync(twin_state)

            # X(t), H_t -> R(t)
            risks = risk_manager.compute(twin_state, history)

            # R(t), X(t) -> a_t
            actions = {}
            if step % args.control_interval == 0:
                actions = controller.decide(twin_state, risks)

            # Apply is called every simulation step so yellow/all-red
            # safety transitions can progress with second-level timing even
            # when new decisions are computed only every control_interval.
            controller.apply(actions)

            # M(t)
            metrics = evaluator.log(step, twin_state, risks, actions, sync_time)
            metrics["controller"] = args.controller
            metrics["scenario"] = args.scenario_name
            metrics["run_id"] = args.run_id
            metrics.update(scenario_status)

            # Update H_t
            history.add(step, twin_state, risks, actions, metrics)

            if args.print_interval > 0 and step % args.print_interval == 0:
                print_step_metrics(step, metrics)

            if not env.has_pending_vehicles():
                print(f"[SUMO] No pending vehicles at step {step}. Ending early.")
                break

    except KeyboardInterrupt:
        print("\n[MAIN] Interrupted by user.")

    except Exception:
        print("\n[ERROR] Simulation failed:")
        traceback.print_exc()

    finally:
        summary = evaluator.summarize()
        scenario_manager.close(twin_state)

        summary.update({
            "scenario": args.scenario_name,
            "controller": args.controller,
            "run_id": int(args.run_id),
            "scenario_config": args.scenario_config,
            "steps_requested": int(args.steps),
            "control_interval": int(args.control_interval),
            "metrics_csv": metrics_out,
            "summary_json": summary_out,
        })
        evaluator.export_csv(metrics_out)
        write_json(summary_out, summary)

        print("\n=== Summary ===")
        for k, v in summary.items():
            print(f"{k}: {v}")

        env.close()

    return summary


def main():
    args = parse_args()
    run_simulation(args)


if __name__ == "__main__":
    main()
