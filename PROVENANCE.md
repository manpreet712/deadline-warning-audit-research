# Provenance and release boundary

The source for the two HTTP studies is evidence snapshot v0.10.0 from 15 December 2026. Its private ZIP had SHA-256 `d9829d0ce57fd412c88483ff242e20d6c0a57145ced838391238dcb80a3d137f`. The original manifest and both original verification programs passed before packaging. The recording protocols were frozen privately. This was not public preregistration.

[The provenance table](provenance.csv) gives the SHA-256 values of the original and released archives and of the unchanged journals, input locks and completion files. A and B label separate VM observations within each experiment. The labels carry no cross-experiment host identity.

## What can be replayed

The released archives preserve the bytes of the request and decision journals, schedules, all intervention wave records, recorded host analyses, input locks and completion records. All nine study CSV files and seven manuscript summary tables are unchanged. Thirteen retrospective tables are derived separately from the same two collections. The reduced environments retain the study label, calibration records, spare state where applicable, CPU count, Python version and public container image digest. Time values and synthetic worker labels are retained for pairing and chronology.

The outer manifest and each archive's own manifest cover the released files. The replay compares event, lock and completion hashes against the provenance table and checks recorded observations against their plans and completion records. It then reconstructs the predictions, action timing, route and receipt checks, matched outcomes and tabulations. A successful replay establishes internal consistency with the recorded inputs. It does not generate new service times.

## What is omitted

The original VM boot fingerprints, CI run identifiers, attempt and commit identifiers, local image identifier and kernel metadata were removed from the environment files. The original locks and completion records intentionally refer to the private environment and original source files. They were retained unchanged. The old environment digests will differ from those of the reduced environments. Use the released manifests to verify the portable files.

For the two HTTP studies the release excludes live traffic drivers, CI workflow files, empty worker logs, auxiliary image files, earlier development studies and private editorial materials. Replayers can verify the allocation, labels, calibration and timestamps but cannot independently authenticate the original CI runs, distinct boots or private source tree. Checks on those private fields were removed from the portable verifier. Cross-checks of schedule, events, receipts and published numerical results are retained. The verifier also requires the recorded action lags to be within the protocol limit.

The two design documents retain the methodological text. Author lines and a link to an omitted earlier study were removed. Common file and calibration helpers were extracted to avoid dependencies on prior experiments. The optional original plot generator omits author metadata. AI tools assisted with implementation, analysis, verification and preparation of these materials.

## Separate CPU experiment

The [supplementary run](https://github.com/manpreet712/deadline-warning-audit-research/actions/runs/50973420087) used [commit `9a3372fd35cc`](https://github.com/manpreet712/deadline-warning-audit-research/commit/9a3372fd35ccf556f8de2d24131f33e47c453a13). The collector saved a randomized plan before the first timed start. That plan binds the image digest and the bytes of `benchmark.py`, `worker.py`, `test_benchmark.py`, `PROTOCOL.md` and `.github/workflows/cold-start.yml`. The historical protocol still describes the design before collection.

The four files in `results/` are the recorded artifact contents. Their internal manifest covers the plan, start ledger and summary. The outer manifest includes that manifest and the frozen sources. The offline verifier recomputes the plan, quota checks and phase summaries. These checks establish consistency with the supplied records. They do not authenticate the runner or generate new measurements.

## Distribution

The release ZIP contains the full file tree. The repository stores `analysis/`, `evidence/`, `figures/` and `results/` together in `evidence-bundle.zip`. The shared top-level manifest covers the expanded files other than itself. The repository also includes a separate checksum for that transport archive.
