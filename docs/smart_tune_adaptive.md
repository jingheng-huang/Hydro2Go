# Smart Tune: TR-first weight adjustment with 11 rounds

Smart Tune is the outer loop of the Hydro2Go calibration. PEST++ GLM optimises the parameters for a given set of observation weights; after each GLM round Smart Tune reads `Runmodel/calibration_run_report.csv`, decides which target is still unmet and raises the PEST weight of that observation group for the next round, starting from a selected parameter set. Total runoff (TR) has priority; winter runoff (WR), glacier mass balance (GMB) and snow-cover fraction (SCF) follow.

Code: `mother_template/sphymodel/utilities/smart_tune_weight.py` (`Run_calibration/smart_tune_weight.py` is only a launcher). Defaults: `mother_template/sphymodel/utilities/smart_tune_defaults.py`, used for every `[Calibration]` key missing from a cfg; the preprocess template repeats the four keys a user normally changes (`smart-tune-weight`, `smart-tune-max-rounds`, `smart-tune-noptmax`, `smart-tune-install-final`).

## Targets

| Metric | Minimum acceptance | Aspiration target | scale | Outer scoring weight |
|---|---|---|---|---|
| TR1 NSE | ≥0.75 | ≥0.90 | 0.05 | 1 |
| WR1 NSE | ≥0.50 | ≥0.75 | 0.05 | 1 |
| GMB adjusted mean absolute error `gmb_mean_adjusted_mae` (m w.e./yr) | — | ≤0.2 | 0.05 | 1 |
| SCF adjusted mean absolute error `scf1_adjusted_mae` (percentage points) | — | ≤5 | 5 | 1 |

- The minimum acceptances are the runoff floors: a parameter set is acceptable only when it meets both floors itself. They decide which candidates are accepted, not which points PEST may evaluate.
- GMB and SCF use the mean absolute error of the residuals after the deadband (zero inside obs ± uncertainty), so months that are far off in opposite directions do not cancel. With several SCF bands the `scf1` entries are copied to every band; with an own GMB table the `gmb_mean` entries to every glacier group.
- A gap is the distance to a target divided by its scale; the combined score is the sum of the gaps with the outer scoring weights.
- `smart-tune-priority` lists the observation group of each target (`TR1`, `WR1`, `gmb_mean`, `scf1`); a round raises the weight of that group.
- Smart Tune tunes the runoff of station 1. A model whose other runoff stations have positive weight stops with an error; give them weight zero to exclude them, or calibrate without Smart Tune (`smart-tune-weight = no`).

## Budget and weights

- At most **11 extra** PEST rounds (`smart-tune-max-rounds`); the first regular calibration does not count. Every trial, including retries, uses one round.
- Each round runs at most 4 GLM iterations (`smart-tune-noptmax`).
- A round raises the weight of one observation group by √2 (`smart-tune-weight-step`); PEST uses squared weights, so the objective coefficient of that group doubles. A weight never exceeds 8 times its initial value (`smart-tune-max-multiplier`).
- The winter recession group `rec<i>` is not a target and keeps its weight.

## Scheduling

1. While no candidate meets the TR floor, TR comes first; when some candidates already meet the WR floor, TR is improved within that set.
2. When the TR floor is met but no candidate meets both floors, WR is repaired. If a candidate has TR ≥ 0.75 and 0.45 ≤ WR < 0.50 (`smart-tune-wr-search-floor`), TR may first be improved under the search protection TR ≥ 0.75, WR ≥ 0.45. WR repair takes over after two ineffective TR trials, after a TR improvement that breaks the protection, or when only the last 2 rounds remain (`smart-tune-wr-repair-reserved-rounds`). Final acceptance still needs WR ≥ 0.50.
3. Once both floors are met, TR is raised towards 0.90.
4. When TR reaches 0.90, is paused, or has no seed left, the unmet WR, GMB and SCF targets of the exported solution (see below) are worked on, largest gap first; a target whose last trial was effective, or gained at the cost of the runoff protection, continues first. No GMB or SCF round starts before both runoff floors are met.
5. Every later candidate must keep both runoff floors, and the GMB and SCF targets that the selected solution has reached are kept as protection for the later rounds.

## Effective rounds

A TR round is effective when a new parameter set that satisfies the round's protection
- raises TR NSE by at least 0.005 (`smart-tune-tr-min-gain`) above the best acceptable TR before the round, or
- reaches the floor 0.75 or the target 0.90 for the first time, or
- (both floors met) keeps TR within 0.005 of that best value and reduces the combined gap of WR, GMB and SCF by at least 0.1 (`smart-tune-min-improvement`).

A WR, GMB or SCF round starts from the exported solution and is effective when a new parameter set that satisfies the protection
- reduces the target gap by at least the minimum improvement (WR 0.01 NSE, `smart-tune-wr-min-gain`; GMB and SCF 0.1 × scale = 0.005 m w.e./yr and 0.5 percentage points) or reaches the target, while its TR is at most 0.005 below the exported solution, or
- raises TR by at least 0.005 above the exported solution without a larger gap, or
- would replace the exported solution and reaches the target it missed or reduces its gap by the minimum improvement.

Only rows added in the round count; re-runs of parameter sets already in the report do not.

## Rollback, retry and pause

- Effective: the raised weight is kept.
- No clear gain: the weight is restored. If the round found a new parameter set that satisfies the protection, the next trial of the target continues from the raised weight times the step; otherwise the seed is blocked for that target.
- A clear gain that breaks the round's protection (a runoff floor, or a GMB or SCF target already reached; for WR, GMB and SCF also a TR loss of more than 0.005): the weight is restored and the next trial of the target uses the smaller step 2^(1/4) ≈ 1.19 (`smart-tune-retry-weight-step`).
- Two ineffective trials of the same target without an effective one in between pause the target (`smart-tune-max-consecutive-failures`). A paused TR is resumed when a new, untried parameter set raises TR by 0.005 above the value at the pause, keeps TR within 0.005 while reducing the combined auxiliary gap by 0.1, or is the first to meet both floors. Pauses of WR, GMB and SCF are not lifted.
- A combination of parameter set and weights that has been tried is never submitted again.

## Seeds and exported solutions

- Seeds are report rows with complete, finite metrics whose adjustable parameters all lie within the current bounds. TR rounds start from the Pareto candidates of the target gaps (highest TR first); WR, GMB and SCF rounds start from the exported solution, and only a retry falls back to other Pareto rows.
- **Runoff-first solution**: the acceptable candidate with the highest TR, then WR, then the combined score.
- **Compromise solution**: the acceptable candidate with the smallest combined gap (ties broken as above).
- **Exported solution**: among the candidates that meet all targets the one with the highest TR; otherwise the runoff-first solution (during WR floor repair: the best WR).

## Stopping and outputs

Smart Tune stops when the exported solution meets all targets (`stop_satisfied`), when the 11 rounds are used (`stop_max_rounds`), when TR is paused and still unmet and nothing else can be adjusted (`stop_tr_stalled`), or when no target or seed can continue (`stop_no_adjustable_groups`). It never lowers the floors. If the floors are not met, `runoff_acceptable` is false and the TR and WR gaps are reported.

Files in `Run_calibration/` at the stop:

- `smart_tune_best_candidate.json`: exported, runoff-first and compromise solutions, acceptability, gaps and stop reason;
- `smart_tune_best_parameters.csv`, `smart_tune_runoff_parameters.csv`, `smart_tune_compromise_parameters.csv`: the parameters of the three solutions;
- `smart_tune_final_config.cfg`: the model configuration of the exported solution; `smart-tune-install-final = yes` also copies it over `Runmodel/standard_global.cfg` (backup `standard_global.before_smart_tune.cfg`).

There is no automatic final run: `bash run_model-linux.sh Run_calibration/smart_tune_final_config.cfg` in `Runmodel/` runs the model with the exported solution; `src/rank_calibration_runs.py --write-config` writes the configuration of any other run.

## Operation

```bash
python smart_tune_weight.py status --pest-path /path/to/Run_calibration
python smart_tune_weight.py after-round --pest-path /path/to/Run_calibration --submit-next
python smart_tune_weight.py restore-base --pest-path /path/to/Run_calibration
```

- `status` is a read-only preview. After a GLM round the PEST manager runs `after-round` itself; without `--submit-next` the weights and parameters are prepared and you start the next round yourself.
- A continuation round runs `run_calibration-*` with `PEST_RECALCULATE_WEIGHTS=no` and `PEST_CREATE_PESTPST=yes`, so the tuned weights and initial values reach `pest.pst`. On Slurm it is submitted as a dependent job; with `PEST_SUBMIT_BACKEND=local` it runs on this machine.
- Failed file writes are rolled back, and an interrupted preparation is recovered on the next call. When it is uncertain whether a job was submitted, a second submission is blocked.
- `restore-base` restores the base observation weights (`standard_global.tpl` and `tsprocpest.dat`) and the `parameter.csv` initial values from before Smart Tune and removes the state; the clean scripts call it first. `recalculate_weights = yes` is refused while a state exists.
- Targets, scales and parameter definitions cannot change during a search; start a new calibration folder instead.
