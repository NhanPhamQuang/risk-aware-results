# Experiment Runner

This folder contains the report-aligned experiment design for comparing four signal-control methods:

- `fixed_time`: fixed SUMO signal plan baseline
- `queue_based`: local queue-based adaptive baseline
- `max_pressure`: simplified upstream-downstream queue pressure baseline
- `risk_aware`: proposed graph-aware risk-based controller

## Report-aligned scenarios

The experiment plan now contains one ideal/reference scenario plus the three risk-oriented scenarios from the report:

| Scenario | Primary purpose | How it is implemented |
|---|---|---|
| `ideal_traffic` | Low-risk reference / stable traffic | Random trips are generated with `period=2`, no runtime disturbance. |
| `peak_hour_congestion` | Congestion risk | Route demand is generated with staged increasing intensity. |
| `incident_capacity_reduction` | Spillback risk | High demand route file + runtime capacity reduction on an automatically selected downstream/signalized edge. |
| `demand_imbalance_flow_fluctuation` | Instability risk | Oscillating demand profile + runtime speed fluctuation on selected long edges. |

## Signal timing safety

Adaptive controllers now avoid directly jumping from one green phase to another. Before activating a selected target green phase, the controller inserts:

```text
current green -> yellow -> all-red -> target green
```

The default timing parameters are defined in `config/parameters.py`:

```python
MIN_GREEN = 20
MAX_GREEN = 60
MIN_SWITCH_INTERVAL = 18
YELLOW_TIME = 3
ALL_RED_TIME = 1
```

`main.py` calls `controller.apply(actions)` every simulation step so pending yellow/all-red transitions can progress correctly, while `controller.decide(...)` is still called only every control interval.

## 1. Generate scenario route/config files

Run this once after `network/map.net.xml` exists:

```bash
python experiments/generate_report_scenarios.py --net-file network/map.net.xml --duration 3600
```

This creates:

```text
config/ideal_traffic.sumocfg
config/peak_hour_congestion.sumocfg
config/incident_capacity_reduction.sumocfg
config/demand_imbalance_flow_fluctuation.sumocfg

demand/ideal_traffic.rou.xml
demand/peak_hour_congestion.rou.xml
demand/incident_capacity_reduction.rou.xml
demand/demand_imbalance_flow_fluctuation.rou.xml

experiments/experiment_plan.json
```

Generate only the ideal traffic scenario:

```bash
python experiments/generate_report_scenarios.py --net-file network/map.net.xml --duration 3600 --scenarios ideal_traffic
```

Use dry-run to preview SUMO commands:

```bash
python experiments/generate_report_scenarios.py --dry-run
```

## 2. Run the complete comparison suite

```bash
python experiments/run_experiment_suite.py --plan experiments/experiment_plan.json --repeats 1 --print-interval 0
```

This runs all 4 scenarios × 4 controllers.

For a faster test:

```bash
python experiments/run_experiment_suite.py --steps 500 --controllers fixed_time risk_aware --dry-run
python experiments/run_experiment_suite.py --steps 500 --controllers fixed_time risk_aware
```

## 3. Run one scenario/controller manually

```bash
python main.py \
  --scenario-name ideal_traffic \
  --scenario-config experiments/scenario_configs/ideal_traffic.json \
  --config config/ideal_traffic.sumocfg \
  --net-file network/map.net.xml \
  --controller risk_aware \
  --steps 3600 \
  --nogui \
  --print-interval 50
```

```bash
python main.py \
  --scenario-name incident_capacity_reduction \
  --scenario-config experiments/scenario_configs/incident_capacity_reduction.json \
  --config config/incident_capacity_reduction.sumocfg \
  --net-file network/map.net.xml \
  --controller risk_aware \
  --steps 3600 \
  --nogui \
  --print-interval 50
```

## 4. Outputs

The suite writes:

```text
outputs/experiments/all_runs_summary.csv
outputs/experiments/mean_by_controller.csv
outputs/experiments/risk_reduction_vs_baselines.csv
outputs/experiments/comparison_report.md
```

Use `mean_by_controller.csv` and `risk_reduction_vs_baselines.csv` for the thesis result tables.
