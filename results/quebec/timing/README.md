# Quebec log yard: simulation time and parallel scaling

How long does one simulated day take, and how far does process parallelism speed up a
batch? These numbers are the computational-cost figures of the final report. Findings
across the Quebec studies are summarized in [the Quebec findings](../README.md#other-studies).

## How they were produced

```sh
uv run python -u scripts/studies/timing.py
```

- **Machine:** Intel Core i7-10750H (6 cores, 12 threads, 2.6 GHz), 32 GB, Linux,
  Python 3.12, nothing else running. No GPU is used.
- **Single runs:** the joint Quebec problem's baseline design (feature-scored policy,
  log-yard profile, greedy search) on each training day, three repeats; FIFO once.
- **Scaling:** one batch of 24 simulations (six seeded random feasible designs on the
  four training days) with 1, 2, 4, 6, 8, 10 and 12 worker processes.
- **Code version:** commit `e78cc49`. `git_dirty` is true because the results READMEs
  were being edited during the run; no code changed. Timings vary from run to run
  (an earlier run of the same script gave 0.84–0.91 s per regular day and 1.5 s per peak
  day); nothing else in the output does.
- **Runtime:** about 3 minutes.

## Results

| Day | Trucks | Feature-scored (s) | FIFO (s) |
| --- | --- | --- | --- |
| reference day 1 | 70 | 0.88 | 0.53 |
| reference day 2 | 68 | 0.84 | 0.56 |
| reference day 3 | 73 | 0.86 | 0.57 |
| peak day 1 | 133 | 1.40 | 1.21 |

Feature-scored times are the fastest of three repeats. One design of a training-day
problem is therefore about 4 s of CPU.

| Workers | 1 | 2 | 4 | 6 | 8 | 10 | 12 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Batch time (s) | 59.2 | 29.9 | 15.4 | 11.9 | 11.7 | 11.9 | 11.9 |
| Speed-up | 1.0 | 2.0 | 3.8 | 5.0 | 5.1 | 5.0 | 5.0 |

- **The speed-up saturates at the six physical cores.** Hyper-threads add nothing to this
  interpreter-bound work, and load imbalance (peak days and poor random designs take
  longer) caps it further. Random designs are slower than the baseline (about 2.5 s per
  run serially), because poor weights leave more trucks and decisions in play.
- **Why the CPU, and why processes.** A discrete-event simulation is a sequential loop of
  branching Python logic (pop the next event, check feasibility, run the dispatch
  search, schedule new events) with no array arithmetic, so a GPU cannot help. The global
  interpreter lock rules out threads; independent simulations (designs and days) run in
  separate processes, and results come back in submission order.

## Files

| File | Contents |
| --- | --- |
| `timing.json` | The machine, per-day times (three repeats), FIFO times, the batch size, and the batch time per worker count. |
| `run_log.txt` | The printed progress lines. |
