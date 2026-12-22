# Deadline Warning Audit for Reversible Capacity Decisions

Manpreet Singh Sachdeva, Independent Researcher. [ORCID 0009-0000-5161-3454](https://orcid.org/0009-0000-5161-3454) · Replication materials v1.0.0 · [DOI 10.5281/zenodo.25513145](https://doi.org/10.5281/zenodo.25513145)

An upstream warning policy reduced deadline misses from 970 to 569 across 5,400 matched requests, yet met both timing requirements in only 26 of 72 affected episodes. The untreated copy preserves the reference time even when the upstream policy prevents all misses. This package contains the two HTTP studies and a separate experiment measuring how quickly a worker becomes ready at four CPU quotas.

## Run the replay

Download **deadline-warning-audit-research-v1.0.0.zip** from the [v1.0.0 release](https://github.com/manpreet712/deadline-warning-audit-research/releases/tag/v1.0.0). Extract it into an empty directory, including the hidden `.github` directory. Leave the four inner evidence archives intact. In the folder with `reproduce.py`, run this command with CPython 3.12.

```sh
python3 -I -B reproduce.py
```

For a **Git checkout or GitHub source archive**, preserve LF line endings and first expand the evidence bundle at the repository root. The release asset above already contains the expanded files.

```sh
python3 -m zipfile -e evidence-bundle.zip .
python3 -I -B reproduce.py
```

The replay runs offline with the standard library. It verifies `SHA256SUMS`, runs 50 tests, reconstructs the HTTP scores and checks the separate CPU experiment. No Docker service is needed. A successful run exits with status zero and ends with this line.

```text
PASS. Two HTTP studies, 20 analysis tables and 120 isolated starts verified offline.
```

To rebuild the four figures, use the following optional commands after expanding the files. These scripts use ReportLab 4.4.10 and its bundled Vera fonts. They replace matching outputs under `rebuilt-figures/`.

```sh
python3 figures/rebuild.py
python3 figures/visibility.py
```

## Interpret the results

| Question | Evidence | Result |
| --- | --- | --- |
| Did an observer warn in time? | Shadow study (`evidence/hybrid-http/DESIGN.md`), 240 episodes with 12,880 requests | The hybrid rule at zero added lag gave 2 seconds of notice in 84 of 124 affected episodes and warned in 17 of 116 clear episodes. Four of 12 groups passed. |
| Did an intervention reduce misses? | Intervention study (`evidence/action-http/DESIGN.md`), 120 matched triplets with 5,400 scheduled requests per arm | The reactive arm missed 970 deadlines and the upstream arm missed 569. Of the 5,400 pairs, 429 improved and 28 regressed. |
| Did the intervention qualify? | Timing (`analysis/timing.csv`) and lifecycle (`analysis/lifecycle.csv`) | The upstream arm met both lead requirements in 26 of 72 affected controls. Neither active policy passed. Across both policies, zero of 180 spare starts met the 750 ms preparation budget. |

The untreated copy fixes the reference time at the first scheduled request that later takes at least three seconds to complete. A qualifying upstream decision needs at least two seconds of lead at warning and at least half a second at the first spare send. The 750 ms preparation budget is a separate requirement. See the evidence map (`analysis/Evidence-map.md`) for the group checks and retrospective timing comparisons.

Do not pool the two experiments or assume independent requests. Workloads and VM resources were shared within a group. Occupied worker time includes startup and drain. These experiments do not estimate production failure prevalence, cost savings or safety.

## What the retrospective analysis adds

Each of four host and quota groups needed at least 15 timely warnings among 18 affected controls. In each group the first queue observation allowed 12 at most. All 48 opportunities across groups produced timely warnings. The probe finished too late for 21 of these, dispatch missed the cutoff in one more, and 26 met both conditions. These are first missed milestones on the recorded schedules. A different source of advance information changes the analysis.

The net difference of 401 misses includes 270 fewer on light jobs that could never move to the spare. Those jobs shared the primary with the extra work. This breakdown does not isolate a causal mechanism. The public practitioner toolkit illustrates the same 120 triplets, so its export supplies no additional observations.

Rescoring the same receipts at six deadlines from 2 to 5 seconds leaves the upstream arm with fewer misses than the reactive arm in each group. Shortening the warning requirement to 1.25 seconds lets every group reach 15 timely starts in 18 affected controls. Each still has six false starts in 12 clear controls. In the separate shadow study, adding the cost filter removes 16 false alerts, all on the cheap pattern, with no change to any affected episode's first alert.

## Isolated CPU experiment

A [separate run](https://github.com/manpreet712/deadline-warning-audit-research/actions/runs/50973420087) on one runner used 30 randomized blocks. Each block started one fresh container at each of four CPU quotas. The image was cached, the container had already been created and there was no concurrent workload traffic. The measured interval runs from the Docker start command through receipt of a successful work probe.

| CPU quota | Median (ms) | p95 (ms) | Maximum (ms) | Within 750 ms | p95 test |
| ---: | ---: | ---: | ---: | ---: | --- |
| 0.10 | 1,842.61 | 1,951.46 | 2,020.09 | 0/30 | Fail |
| 0.15 | 1,178.37 | 1,256.18 | 1,772.89 | 0/30 | Fail |
| 0.50 | 392.60 | 430.38 | 435.26 | 30/30 | Pass |
| 1.00 | 271.75 | 282.36 | 290.33 | 30/30 | Pass |

The p95 is the 29th ordered duration among 30. The test uses unrounded times and includes equality. The separate run measures readiness on one machine. Its timings do not replace the 180 observed starts under load or imply that a different quota would prevent deadline misses.

The [protocol](PROTOCOL.md) retains its original pre-collection status text because the measurement plan fixes its exact bytes. The recorded results are in `results/`. The [provenance notes](PROVENANCE.md) identify the run and source revision.

## Trace the evidence

- `evidence/hybrid-http/` holds the shadow design, prediction code, scoring code, tests and two archives. Each archive includes the program, event journal, reduced environment, input lock, completion record and per-host analysis.
- `evidence/action-http/` holds the matched design, allocation rules, producer, trigger policies, verifier, tests and two archives. Each archive includes the plan, journal and 30 wave records, plus the same supporting records as the shadow archives.
- `evidence/check_hybrid.py` and `evidence/check_action.py` compare regenerated per-host outputs and nine study CSV files with the recorded results. The top-level replay checks seven original CSV summaries in `analysis/`.
- `diagnostics.py` recomputes six additional CSVs from the intervention journals, checks the cancellation comparison and verifies all six tables byte for byte. See `test_diagnostics.py` for boundary and ordering tests.
- `robustness.py` reconstructs seven sensitivity and diagnostic tables from both studies. It cross-checks the episode records and compares each table byte for byte. See `test_robustness.py` for the clock, threshold and pairing tests.
- [Provenance](PROVENANCE.md) describes what was removed for sharing and the scope of the integrity checks.
- `benchmark.py verify results` verifies the frozen source hashes, all 120 measurements and the reconstructed CPU summary. The six tests in `test_benchmark.py` use mock inputs. The replay invokes verification only.

## Citation and reuse

See [CITATION.cff](CITATION.cff) for the software citation.

Copyright 2026 Manpreet Singh Sachdeva. Code and workflow files are licensed under the [Apache License 2.0](LICENSE). The synthetic data, recorded measurements and documentation are licensed under [CC BY 4.0](LICENSE-CC-BY-4.0.txt). Retain attribution and identify changes. Third-party dependencies remain under their own licenses.
