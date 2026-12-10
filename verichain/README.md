# VeriChain

**Reliable LLM-Driven Service Function Chain Orchestration via DSL-Constrained
Generation and Diagnostic-Driven Repair**

This repository contains the full artifact accompanying the paper: the
tri-view SFC-DSL grammar and parser, the pluggable verification gate (SMT /
rule-based backends), the emulated deployment environment with symptom-level
logging, the seven compared methods, the 40-scenario benchmark with
machine-verified ground truth, all experiment drivers, and the measured data
behind every figure and table in the paper.

## Repository layout

```
slice_dsl.g4             ANTLR4 grammar of the tri-view SFC-DSL
slice_dsl{Lexer,Parser,Listener,Visitor}.py
                         generated parser (ANTLR 4.13.1; regenerate with
                         `antlr4 -Dlanguage=Python3 -visitor slice_dsl.g4`)
dsl_model.py             parse-tree walker -> semantic model (request,
                         deployment, state-flow views)
infra.py                 infrastructure model + emulated orchestrator
                         (binary deploy gate and symptom-level logs)
verifier_base.py         shared verifier interface (Violation, diagnostics)
smt_verifier.py          SMT backend (Z3), tracked-constraint encoding
rule_verifier.py         rule-based backend (solver-free ablation gate)
verifier.py              backward-compatibility shim
llm_client.py            LLM access layer (OpenAI-compatible endpoint;
                         credentials via environment variables only)
methods.py               the seven compared methods and the repair loop
template.py              deterministic keyword/regex translator (Template
                         baseline; also used by the design validator)
scenarios.py             core benchmark S1-S20 (Simple/Medium/Adversarial/Edge)
scenarios_ext.py         k-dense adversarial extension S21-S30
scenarios_adv2.py        anti-prior tier S31-S40 (per-scenario
                         infrastructures, counter-stereotypical policies)
run_evaluation.py        main benchmark driver (LLM required)
run_scalability.py       verification-gate runtime sweeps (no LLM)
run_gate_benchmark.py    benchmark-scale gate timing (no LLM)
run_calibration.py       repair-model calibration against measured data
check_scenarios.py       benchmark design validator (no LLM)
test_verifier.py         unit tests: parser + SMT verifier (no LLM)
test_rule_verifier.py    unit tests: backend equivalence, log modes (no LLM)
plot_figures.py          regenerates all figures (figs/)
export_tables.py         regenerates the LaTeX table bodies
results.json             measured run data: 7 methods x 40 scenarios x 5 runs,
                         with per-round records (see below)
calibration.json         calibrated per-constraint fix probability and
                         observed/predicted per-k repair rates
scalability.json         gate runtimes for the |V| and |N| sweeps (10 reps)
gate_benchmark.json      per-call gate times over the 40 scenarios (50 reps)
figs/                    the paper's figures (PDF) + fig0_architecture.tex
```

## Installation

Python 3.10+ is required.

```bash
pip install -r requirements.txt
```

Only the main evaluation driver talks to an LLM. The benchmark validator, the
unit tests, the scalability study, the gate benchmark, the calibration, and
the figure/table generators all run without any API key.

## Quick start (no API key needed)

Validate that the benchmark's ground truth is what the paper claims it is:
violation counts, deployment outcomes, SMT/rule equivalence on all 40
scenarios, and machine-checked repairability of the anti-prior tier:

```bash
python3 check_scenarios.py
```

Expected tail:

```
violation counts: 40/40 match design; deploy outcomes: 40/40 match design; smt/rule equivalence: 40/40; reference repairs verified: 10/10
```

Run the unit tests (parser, verifier, backend equivalence on randomized
configurations, log-mode behavior):

```bash
python3 test_verifier.py        # 33 checks
python3 test_rule_verifier.py   # 8 checks
```

## Reproducing the main evaluation (main-text Tables IV-VII and Fig. 4;
supplementary Table IV and Figs. 1-3)

The main evaluation calls a hosted LLM through an OpenAI-compatible endpoint.
Credentials are read from environment variables only; never hard-code keys:

```bash
export DASHSCOPE_API_KEY="sk-..."
# optional overrides:
export VERICHAIN_BASE_URL="https://dashscope.aliyuncs.com/compatible-mode/v1"
export VERICHAIN_MODEL="deepseek-v4.1-flash-1017"
export VERICHAIN_REASONING_EFFORT="low"

python3 run_evaluation.py --runs 5 --scenario-set all
```

This runs 7 methods x 40 scenarios x 5 independent runs and writes
`results.json`. Results are checkpointed after every (scenario, method) cell,
so a re-run resumes where a crashed run stopped; delete the output file for a
fresh run. Useful subsets:

```bash
python3 run_evaluation.py --scenario-set core                    # S1-S20 only
python3 run_evaluation.py --methods VeriChain,LLM-Reflect-Log    # method subset
python3 run_evaluation.py --log-mode first                       # fail-fast logs
```

The shipped `results.json` records the configuration of the paper's runs in
its `config` block: model alias `deepseek-v4.1-flash-1017` (DeepSeek-V4.1-Flash,
accessed via Alibaba Cloud DashScope in November 2026), 5 runs per cell,
repair budget M = 3, and the patient ("all") log mode for the
symptom-level baseline. Per-run records include success, first-pass,
interception/repair flags, repair rounds used, LLM calls, latency, syntax
errors, and per-round detail (stage, violation count and families, tracked-set
size K), which the calibration analysis consumes.

## Reproducing the scalability study (main-text Table VIII;
supplementary Fig. 5)

No LLM required:

```bash
python3 run_scalability.py --reps 10     # the paper's table uses 10 reps
python3 run_gate_benchmark.py            # 50 warm repetitions per scenario
```

## Reproducing the calibration (Section VI-C)

```bash
python3 run_calibration.py               # reads results.json, writes calibration.json
```

This reports the direct estimate of the per-constraint fix probability
(from single-violation repair rounds) and the least-squares curve fit, and
evaluates the precise- and vague-channel predictions against the measured
per-k repair rates.

## Regenerating figures and tables

```bash
python3 plot_figures.py                  # writes figs/*.pdf
python3 export_tables.py                 # writes tables_body.tex
```

Figures whose data file is missing are skipped with a warning, so the paper
can be rebuilt from any subset of the data.

## Benchmark overview

40 intent scenarios in six tiers; each scenario is an operator request in
natural language plus a designed violation count k (machine-verified):

| Tier | IDs | k | Purpose |
|---|---|---|---|
| Simple | S1-S5 | 0 | single-VNF transcription control |
| Medium | S6-S10 | 0 | tight-but-feasible multi-VNF chains |
| Adversarial | S11-S15 | 1-5 | intents triggering implicit-policy violations |
| Edge | S16-S20 | 0 | boundary-valid configurations at budget limits |
| Adv. extension | S21-S30 | 1-5 | two scenarios per k, mixed families |
| Anti-prior | S31-S40 | 1-5 | per-scenario infrastructures with counter-stereotypical hidden policies |

The default infrastructure (S1-S30): two nodes, budgets 100 CPU / 64 GB /
1000 Mbps, and four implicit policy families (security adjacency, node
affinity, anti-affinity, per-link bandwidth caps). Only the budgets are
visible to the LLM. Anti-prior scenarios override the infrastructure per
scenario (`infra` spec, applied via `infra_from_spec`); non-default budgets
and the node vocabulary are disclosed in the prompt, so the information
asymmetry is exactly the implicit policy set.

The verification gate tracks eleven constraint families over three views
(well-formedness, resources, security, affinity, anti-affinity, per-link caps,
state flow, chain faithfulness, latency, service bandwidth, reliability).

## Notes

- The two verifier backends are validated to agree on every verdict and every
  violation label over all 40 scenarios and on 30 randomized
  configuration-infrastructure pairs (`test_rule_verifier.py`).
- LLM-call counts in the paper are logical calls; HTTP retries with
  exponential backoff are absorbed by the client and never counted.
- The `wall_clock_s` field in `results.json` reflects the final checkpoint
  save of a resumed run, not the total experiment time.

## Citation

If you use this artifact, please cite the paper (citation to be added upon
publication).
