\# Synchro/SimTraffic PDF Data Extraction Scripts



\## Overview



Two Python scripts that extract tabular traffic-engineering data from Synchro and SimTraffic PDF reports into structured output. Both were authored via LLM by a non-Python-developer stakeholder and are pending SDE security/quality review before approval for installation on end-user workstations.



\*\*Status:\*\* Under review — not approved for production use.



\## Background



A support ticket was submitted requesting a Python installation on an analyst workstation. The intended use (parsing Synchro reports) surfaced only after the request was filed. Policy requires that all scripts be reviewed and approved before running on user stations; this README documents the scripts under that review.



There is no immediate deadline — a manual workaround covered the original task. Longer-term, there is interest in evaluating whether this becomes a supported, routine-use tool.



\## Scripts



\### `extract\_synchro\_hcm.py`



Extracts per-movement traffic data (volumes, delays, level of service, v/s ratios) from Synchro \*HCM Signalized/Unsignalized Intersection Capacity Analysis\* PDF reports.



\*\*Approach.\*\* Synchro PDFs contain no table grid — only position-aligned text. Values land at varying horizontal offsets depending on digit width, so the script reads each word's x/y coordinates and maps values to the nearest of 12 movement columns (EBL, EBT, EBR, WBL, WBT, WBR, NBL, NBT, NBR, SBL, SBT, SBR).



\*\*Design notes.\*\*

\- `ROW\_TOLERANCE` / `COL\_TOLERANCE` (top of file) control matching strictness; may require tuning for other report versions.

\- Label/value splitting is position-based rather than content-based, because some row labels (e.g. `v/s Ratio Prot`) terminate in tokens that are legitimate data values elsewhere in the table.

\- The page is partitioned into two zones — the main movement table and a summary section below it — parsed independently.



\*\*Validation.\*\* Spot-checked against a real Synchro PDF (volume, delay, LOS, v/s ratios); all sampled values matched the source exactly.



\*\*Known limitations.\*\* The summary-section parser is the weaker component and can misparse tokens such as `HCM 2000`, treating `2000` as a data value. Unresolved.



\### `extract\_simtraffic\_lane.py`



Extracts per-lane delay data from SimTraffic \*Lane by Lane\* performance report PDFs. Same no-grid-lines problem, same coordinate-based approach.



\*\*Design notes.\*\*

\- `ROW\_TOLERANCE` / `COL\_TOLERANCE` control matching strictness; may require tuning if real report spacing differs from the tested layout.

\- Column identity is derived by pairing two header rows — `Lane` (EB/WB/NB/SB) and `Movements Served` (L/T/R/TR) — since direction labels repeat across columns.

\- `Total Network Performance` value-matching resolves against the `All` column's x-position rather than taking the first number on the row.



\*\*Validation.\*\* Only validated against a synthetic PDF replicating the real report's layout. \*\*Never tested against live data.\*\*



\*\*Known limitations.\*\* Untested against a real report. Must be run against a genuine sample and manually sanity-checked before any production reliance.



\## Review Scope



| Area | Concern |

|---|---|

| Provenance | LLM-generated; author has no Python background and cannot independently verify behavior. |

| Dependencies | Confirm PDF parsing libraries, versions, and supply-chain posture prior to workstation install. |

| Input handling | Scripts consume PDFs; verify parsing is contained and no arbitrary execution paths exist. |

| Correctness | `extract\_simtraffic\_lane.py` has no live-data validation — highest correctness risk. |

| Silent failure | Position-based parsing degrades quietly on layout drift; confirm mismatches surface as errors, not bad rows. |

| Install policy | Python installation on the requesting workstation is contingent on this review. |



\## Future Considerations



1\. \*\*Live-data validation for SimTraffic.\*\* Obtain a real \*Lane by Lane\* report and verify output before any use.

2\. \*\*Tolerance tuning strategy.\*\* `ROW\_TOLERANCE` / `COL\_TOLERANCE` are hardcoded and layout-sensitive. Externalize to config and document tuning procedure if the tooling is adopted.

3\. \*\*Summary-section parser hardening.\*\* Replace the position-only heuristic with content-aware rules to eliminate the `HCM 2000` class of error.

4\. \*\*Layout-version coverage.\*\* Determine which Synchro/SimTraffic versions are in use and test across all of them.

5\. \*\*Regression fixtures.\*\* Add a fixture set of known PDFs with expected outputs to catch regressions on any future edit.

6\. \*\*Build-vs-buy decision.\*\* Evaluate whether existing automation tooling covers this need before committing to maintenance of bespoke scripts.

7\. \*\*Ownership.\*\* If adopted for routine use, assign a maintainer — the current author cannot support Python code.

8\. \*\*Distribution model.\*\* Decide between per-workstation Python installs (higher support surface) and a centralized service, given the standing review-before-launch policy.



\## Contacts



| Role | Person |

|---|---|

| Requester / script author | Tarra |

| Review coordination | Vera |

| Automation tooling | Ruimin |

| Routine-use decision | Mike P |

| Reviewer | SDE (this review) |

