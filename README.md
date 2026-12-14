# Insurance Renewal Pipeline - Data Engineering Case Study

End-to-end pipeline: ingest four source tables, profile and clean them, build a single analytics-ready `RENEWAL_MASTER` (one row per policy), export a star schema and feed a Power BI dashboard.

## Repository layout
```
scripts/ingestion.py          Load, validate schema/types/record counts, profile
scripts/transformation.py     Clean, flag, merge, build RENEWAL_MASTER and star schema
data/RENEWAL_MASTER.csv       8,000 rows x 62 columns, analytics-ready
data/star/                    Fact_Renewal, Dim_RM, Dim_Product, Dim_Status, Dim_Date, DQ_Issue_Log
reports/data_quality_report.md   Human-readable data quality report (also .csv)
reports/data_profile.csv      Raw-data profile (nulls, uniques, min/max)
reports/pipeline_run.log      Row-count log of the last run
powerbi/DAX_measures.dax      All measures
powerbi/theme.json            Dashboard theme
powerbi/BUILD_GUIDE.md        Step-by-step dashboard build
```

## How to run
```bash
pip install pandas numpy openpyxl
python scripts/transformation.py path/to/Insurance_Renewal_Dataset.xlsx
```
`ingestion.py` can also run on its own to just profile the source file.

## Design decisions
| Topic | Decision |
|---|---|
| Grain | One row per `POLICY_NUMBER`. T4 Renewal Tracker is the base; T3, T1 and T2 are left-joined. |
| Deletions | Only exact-duplicate rows and duplicate keys are dropped. Nothing else is removed; problems are flagged in `DQ_Issue_Log`. |
| Snapshot date | The source's `DAYS_TO_RENEWAL` and `DAYS_SINCE_CONTACTED` both imply **2026-04-17**, while `LOAD_DATE` says 2026-04-15. 2026-04-17 is used (with that choice logged), and day counts are recomputed from it. |
| Premiums | `NEW_PREMIUM` negative in 24 rows: replaced with the `PREMIUM` column (identical in all other rows). `PR_RATIO` is recomputed as new premium / premium at renewal. |
| RM, region, branch | `T2_Hierarchy_Master` and the Tracker are the source of truth. The Request Log's RM disagrees with the Tracker on ~99% of policies, so it's kept only as `REQUEST_RM_ID` and flagged. |
| Currency | 1,533 policies are labelled USD but amounts are on the same scale as INR and no FX rate was given. Amounts are reported as recorded and flagged (Info). |
| Status fields | `STATUS1` (agrees across T3 and T4) is the renewal status. T4 `STATUS` is the RM workflow outcome. Disagreements are flagged, not overwritten. |

## KPI definitions
- **Renewal rate** = policies with `STATUS1 = RENEWED` / all policies.
- **Overdue** = `STATUS1 = OVERDUE`.
- **At-risk** = not renewed, renewal date within 30 days or already past, and no client contact in the last 30 days.
- **Contact coverage** = `CLIENT_CONTACTED = Yes` / all policies.
- **Premium growth** = (new premium - premium at renewal) / premium at renewal.
- **Clean record %** = policies with no data defect (excludes business-rule conflicts and Info notes).

## Data quality headlines
See `reports/data_quality_report.md` for the full table.
- Duplicates removed: 4 (T2), 29 (T3), 49 (T1), 37 (T4) exact, plus 5 duplicate keys with conflicting values.
- Missing: 80 renewal dates, 150 premiums, 100 client names, 80 emails, 60 edit approvals, 4 hierarchy regions and branches.
- Invalid: 19 negative premiums (T3), 24 negative new premiums, 15 PR_RATIO values outside 0-5, 50 bad emails, 40 bad phone numbers, 15 wrong `LOAD_DATE`, 40 wrong `DAYS_TO_RENEWAL`, 30 requests updated before they were requested.
- Standardised: 48 STATUS1 labels, 5 region casings, 29 currency labels.
- Business-rule conflicts (flagged only): e.g. 1,666 policies RENEWED in the policy master but not in the tracker; 1,610 OVERDUE policies with a future renewal date.
