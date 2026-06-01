# Graph-based Risk-aware Digital Twin for Adaptive Traffic Control

This implementation follows the report structure:

```text
O(t) -> X(t) -> R(t) -> a_t -> M(t)
```

where:

- `O(t)` = observed traffic data from SUMO/TraCI
- `X(t)` = graph-based digital twin state
- `R(t)` = congestion, instability, and spillback risks
- `a_t` = risk-aware signal control action
- `M(t)` = evaluation metrics

## 1. Project structure

```text
graph-aware-control/
├── config/
│   ├── simulation.sumocfg
│   └── parameters.py
├── data/
│   └── map.osm
├── demand/
│   ├── trips.xml
│   └── routes.rou.xml
├── network/
│   └── map.net.xml
├── outputs/
│   ├── logs/
│   ├── metrics/
│   └── plots/
├── src/
│   ├── builds/
│   │   ├── build_network.py
│   │   └── generate_routes.py
│   ├── physical/
│   │   ├── environment.py
│   │   └── sensors.py
│   ├── twin/
│   │   ├── graph_builder.py
│   │   ├── state.py
│   │   ├── synchronizer.py
│   │   └── history.py
│   ├── application/
│   │   ├── risks.py
│   │   ├── control.py
│   │   ├── baselines.py
│   │   └── evaluation.py
│   └── utils/
│       └── io.py
├── experiments/
│   └── run_risk_aware.py
├── main.py
├── requirements.txt
└── README.md
```

## 2. Setup

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

Make sure SUMO is installed and `SUMO_HOME` is set.

Example on Windows PowerShell:

```powershell
$env:SUMO_HOME="C:\Program Files (x86)\Eclipse\Sumo"
$env:Path="$env:SUMO_HOME\bin;$env:Path"
```

## 3. Prepare SUMO files

If you already have these files, put them here:

```text
config/simulation.sumocfg
network/map.net.xml
demand/routes.rou.xml
```

If you start from OSM:

```bash
python -m src.builds.build_network
python -m src.builds.generate_routes
```

## 4. Run

With GUI:

```bash
python main.py --steps 2000
```

Without GUI:

```bash
python main.py --nogui --steps 2000
```

## 5. Outputs

Metrics:

```text
outputs/metrics/risk_aware_metrics.csv
outputs/metrics/risk_aware_summary.json
```

## 6. Module-to-report mapping

| Report concept | Code module |
|---|---|
| Physical/Data Layer | `src/physical/environment.py`, `src/physical/sensors.py` |
| Digital Twin Layer | `src/twin/graph_builder.py`, `src/twin/state.py`, `src/twin/synchronizer.py`, `src/twin/history.py` |
| Risk Assessment | `src/application/risks.py` |
| Risk-aware Control | `src/application/control.py` |
| Baselines | `src/application/baselines.py` |
| Evaluation Metrics | `src/application/evaluation.py` |
| Closed-loop Pipeline | `main.py` |

## 7. Important implementation notes

### Queue unit

The code does not directly use:

```text
queue = halting vehicle count
spillback = queue / edge length
```

Instead, it uses:

```text
queue_length = halting_count * average_vehicle_space
queue_occupancy = queue_length / edge_length
```

This avoids mixing "number of vehicles" and "meters".

### Graph-aware risk

Risk is computed using both local edge state and upstream/downstream neighboring edges.

### Controller

The controller does not use:

```python
next_phase = current_phase + 1
```

Instead, it builds a phase map and selects the signal phase with the highest risk-aware priority score.

## Running Controller Comparison Experiments

To compare the proposed `risk_aware` controller with the baselines in the report, run:

```bash
python experiments/run_experiment_suite.py --steps 2000 --repeats 1 --print-interval 0
```

The experiment suite evaluates:

- `fixed_time`
- `queue_based`
- `max_pressure`
- `risk_aware`

Outputs are written to:

```text
outputs/experiments/
├── all_runs_summary.csv
├── mean_by_controller.csv
├── risk_reduction_vs_baselines.csv
└── comparison_report.md
```

You can also run a single controller directly:

```bash
python main.py --controller risk_aware --steps 2000 --nogui --print-interval 50
python main.py --controller fixed_time --steps 2000 --nogui --print-interval 50
python main.py --controller queue_based --steps 2000 --nogui --print-interval 50
python main.py --controller max_pressure --steps 2000 --nogui --print-interval 50
```

For experiment documentation, see:

```text
experiments/README_EXPERIMENTS.md
experiments/experiment_plan.json
```

## Report-Aligned Scenario Experiments

The experiment module now implements the three scenarios described in the report:

1. `peak_hour_congestion` — recurrent peak-hour demand growth for congestion risk.
2. `incident_capacity_reduction` — temporary bottleneck/capacity reduction for spillback risk.
3. `demand_imbalance_flow_fluctuation` — oscillating demand and speed disturbance for instability risk.

Generate scenario route/config files:

```bash
python experiments/generate_report_scenarios.py --net-file network/map.net.xml --duration 3600
```

Run all scenarios against all controllers:

```bash
python experiments/run_experiment_suite.py --plan experiments/experiment_plan.json --repeats 1 --print-interval 0
```

Run a single scenario with the proposed controller and print metrics every 50 steps:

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

## v4.2 updates: ideal scenario and signal timing safety

This version adds an `ideal_traffic` scenario as a low-demand stable reference case. It generates vehicles with:

```text
period = 2
fringe-factor = 20
runtime disturbance = none
```

Generate all scenarios:

```bash
python experiments/generate_report_scenarios.py --net-file network/map.net.xml --duration 3600
```

Generate only ideal traffic:

```bash
python experiments/generate_report_scenarios.py --net-file network/map.net.xml --duration 3600 --scenarios ideal_traffic
```

The adaptive controllers also now include explicit safety timing:

```python
MIN_GREEN = 20
MAX_GREEN = 60
MIN_SWITCH_INTERVAL = 18
YELLOW_TIME = 3
ALL_RED_TIME = 1
```

Instead of switching directly to the selected green phase, the controller applies:

```text
current green -> yellow -> all-red -> target green
```

This fixes the previous issue where adaptive control could skip yellow phases.

## v4.3 phase-index safety fix

This version avoids `traci.trafficlight.setRedYellowGreenState()` for yellow/all-red transitions. That API can temporarily collapse a traffic light program to a single custom state, causing SUMO errors such as:

```text
The phase index 2 is not in the allowed range [0,0]
```

Dynamic controllers now switch only through valid phase indices from the original SUMO traffic-light program. The default safety parameters are:

```python
MIN_GREEN = 20
MAX_GREEN = 60
MIN_SWITCH_INTERVAL = 18
YELLOW_TIME = 3
ALL_RED_TIME = 0
```
