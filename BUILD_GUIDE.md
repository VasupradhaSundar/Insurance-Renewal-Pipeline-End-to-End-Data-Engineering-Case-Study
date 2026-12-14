# Power BI Build Guide  (about 90 minutes)

Power BI Desktop is required. A `.pbix` can only be created there, so this guide plus the prepared tables, measures and theme gets you to a finished dashboard quickly.

## Step 1 - Load the data (10 min)
`Home > Get data > Text/CSV` and load these six files from `data/star/`:

| File | Table name in model |
|---|---|
| Fact_Renewal.csv | Fact_Renewal |
| Dim_RM.csv | Dim_RM |
| Dim_Product.csv | Dim_Product |
| Dim_Status.csv | Dim_Status |
| Dim_Date.csv | Dim_Date |
| DQ_Issue_Log.csv | DQ_Issue_Log |

Click **Transform data** and confirm the types:
- Dates: `Fact_Renewal[RENEWAL_DATE]`, `[CLIENT_CONTACTED_DATE]` and `Dim_Date[DATE]` are **Date**.
- Whole numbers: the `IS_*`, `*_SORT`, `HAS_*`, `EMAIL_VALID` and `PHONE_VALID` columns.
- Decimals: premium columns, `PR_RATIO`, `DAYS_*`, `REQUEST_TAT_HOURS`.
- Everything else is **Text**.

Also load `RENEWAL_MASTER.csv` only if you want the flat table for reference. Don't relate it to the star, and don't use it in visuals (the brief says flat tables aren't acceptable for the model).

## Step 2 - Model view: relationships (5 min)
Drag to create these. All are **one-to-many, single direction**, from the dimension to the fact.

| From (1) | To (*) | Active |
|---|---|---|
| Dim_RM[RM_ENTRA_ID] | Fact_Renewal[RM_ENTRA_ID] | Yes |
| Dim_Product[PRODUCT] | Fact_Renewal[PRODUCT] | Yes |
| Dim_Status[STATUS1] | Fact_Renewal[STATUS1] | Yes |
| Dim_Date[DATE] | Fact_Renewal[RENEWAL_DATE] | Yes |
| Dim_Date[DATE] | Fact_Renewal[CLIENT_CONTACTED_DATE] | **No (inactive)** |
| Dim_RM[RM_ENTRA_ID] | DQ_Issue_Log[RM_ENTRA_ID] | Yes |

Then:
- `Dim_Date`: **Table tools > Mark as date table** using `DATE`.
- Sort by column: `Dim_Date[MONTH_NAME]` by `MONTH_NUM`; `Fact_Renewal[RENEWAL_AGING_BUCKET]` by `AGING_SORT`; `Fact_Renewal[PR_BAND]` by `PR_BAND_SORT`; `Dim_Status[STATUS1]` by `STATUS_SORT`.
- Hide keys and helper columns from Report view: `*_SORT`, the `IS_*` flags, and the key columns on the fact.
- Create hierarchies in `Dim_RM`: **Org** = REGION > BRANCH > BRANCH_MANAGER > RELATIONSHIP_MANAGER.
- Create a hierarchy in `Dim_Date`: YEAR > QUARTER > YEAR_MONTH.

Resulting star:
```
Dim_Date ──┐
Dim_Product ─┤
Dim_Status ──┼──> Fact_Renewal          Dim_RM ──> DQ_Issue_Log
Dim_RM ──────┘
```

## Step 3 - Measures (10 min)
1. `Home > Enter data`, create an empty table named `_Measures`.
2. Create the two calculated tables from the top of the DAX file's sections 3 and 6: `Target Renewal Rate = GENERATESERIES(0.15, 0.50, 0.01)` and `Metric Selector = DATATABLE(...)`.
3. Paste the measures from `DAX_measures.dax` one at a time into `_Measures`.
4. Format: `%` measures as Percentage with 1 decimal, `(₹ L)` measures as Decimal with 1 decimal, counts as Whole number with thousands separator.

**Check your numbers** against these. If they match, the model is right:

| Measure | Expected (no filters) |
|---|---|
| Total Policies | 8,000 |
| Renewal Rate % | 26.1% (2,087 policies) |
| Overdue Policies | 2,043 (25.5%) |
| At-Risk Policies | 1,145 |
| Contact Coverage % | 75.2% |
| Premium at Renewal (₹ L) | 20,155.5 |
| New Premium (₹ L) | 21,113.1 |
| Premium Growth % | 4.75% |
| Policies With Data Defect | 1,715 (Clean Record % = 78.6%) |

## Step 4 - Theme and canvas (3 min)
- `View > Themes > Browse for themes` and select `powerbi/theme.json`.
- `View > Page view > Fit to page`. Use the default 16:9 canvas (1280 x 720).
- Add a top banner on each page: title text on the left and the `[Snapshot Label]` measure on the right in a card.
- Add a page navigation strip: `Insert > Buttons > Navigator > Page navigator`.

## Step 5 - Pages and visuals

### Slicers shared by every page (sync them)
Use `View > Sync slicers` to put these on all pages, in a left rail or top strip:
**Region** (`Dim_RM[REGION]`), **Product** (`Dim_Product[PRODUCT]`), **Renewal month** (`Dim_Date[YEAR_MONTH]`, Between style), **Renewal status** (`Dim_Status[STATUS1]`). Add a **Branch** slicer on the Regional and RM pages only.

### Page 1 - Executive Summary
| Area | Visual | Fields |
|---|---|---|
| Top row, 6 cards | Card | Total Policies, Renewal Rate %, Overdue Policies, At-Risk Policies, Premium at Renewal (₹ L), Contact Coverage % |
| Left | Donut | Legend `Dim_Status[STATUS1]`, Values `[Total Policies]` |
| Centre | Line + clustered column | X `Dim_Date[YEAR_MONTH]`, columns `[Total Policies]`, line `[Renewal Rate %]` |
| Right | Clustered bar | Axis `Dim_RM[REGION]`, Values `[Selected Metric]`, with a Metric Selector slicer above it |
| Bottom left | 100% stacked bar | Axis `RENEWAL_AGING_BUCKET`, Legend `STATUS1` |
| Bottom right | Smart narrative or text box | Key takeaways |

Add a tooltip page with a mini card set (Renewal Rate, Overdue, Premium) and assign it to the bar and line visuals.

### Page 2 - Regional Analysis
| Visual | Fields |
|---|---|
| Filled map or shape map | Location `Dim_RM[BRANCH]` (or `REGION`), colour saturation `[Renewal Rate %]` |
| Matrix | Rows: Org hierarchy (Region > Branch), Values: Total Policies, Renewal Rate %, Overdue %, At-Risk Policies, Premium at Renewal (₹ L). Apply conditional formatting (background colour) on Overdue % |
| Clustered bar | Top 10 and bottom 10 branches by `[Renewal Rate %]` (Top N filter) |
| Stacked column | Axis `REGION`, Legend `STATUS1` |

Enable **drill down** on the matrix and set a **drill-through** target to the RM page.

### Page 3 - RM Performance
| Visual | Fields |
|---|---|
| Table (leaderboard) | `RELATIONSHIP_MANAGER`, `BRANCH`, Total Policies, Renewal Rate %, Contact Coverage %, Avg Days Since Contact, Escalated Policies, RM Rank, RM Tier. Conditional-format Renewal Rate % with `[Renewal Rate Color]` (Format by: Field value) |
| Scatter | X `[Contact Coverage %]`, Y `[Renewal Rate %]`, Details `RELATIONSHIP_MANAGER`, Size `[Total Policies]` |
| Slicer | Target Renewal Rate parameter (what-if), which drives RM Tier |
| Bar | `[Renewal Rate vs Company]` by RM, sorted descending |
| Cards | Uncontacted Open Policies, Contact Uplift (pp), Avg Request TAT (hrs) |
| Bottom row | Org roll-ups: matrix with Regional Director > Business Office Manager > Branch Manager > RM |

Create a **drill-through page** called "RM Detail" with the RM dropdown field, showing the RM's policies as a table, status donut and monthly trend.

### Page 4 - Premium Analysis
| Visual | Fields |
|---|---|
| Cards | Premium at Renewal (₹ L), New Premium (₹ L), Premium Growth %, Weighted PR Ratio, Premium at Risk (₹ L), Premium Retention % |
| Clustered column | Axis `PRODUCT`, Values `[Premium at Renewal (₹ L)]` and `[New Premium (₹ L)]` |
| Column | Axis `PR_BAND`, Values `[Total Policies]` (PR_RATIO distribution) |
| Waterfall | Category `PRODUCT` or `REGION`, Values `[Premium Change (₹ L)]` |
| Scatter | X `PREMIUM_AT_RENEWAL`, Y `PR_RATIO`, Details `POLICY_NUMBER` (limit with a Top N or a slicer) |
| Treemap | Group `PRODUCT`, Values `[Premium at Risk (₹ L)]` |

Put a note on this page: USD-labelled policies are reported as-recorded with no FX conversion (no rate supplied).

### Page 5 - Data Quality Audit
| Visual | Fields |
|---|---|
| Cards | Clean Record %, Policies With Data Defect, Duplicates Removed, Invalid PR Ratios Fixed, Invalid / Missing Email %, High Severity Issues |
| Bar | Axis `DQ_Issue_Log[SOURCE_TABLE]`, Values `[Data Defect Issues]`, Legend `SEVERITY` |
| Table | `ISSUE_CATEGORY`, `SOURCE_TABLE`, `COLUMN`, `ISSUE`, `SEVERITY`, Count of rows, `ACTION_TAKEN` (this is the audit trail) |
| Column | Policies with Rule Conflict by `STATUS1` |
| Card trio | Request-Log RM Mismatch %, Policies With Rule Conflict, Invalid Phone % |
| Slicers | `ISSUE_CATEGORY`, `SEVERITY`, `SOURCE_TABLE` |

Because `DQ_Issue_Log` relates to `Dim_RM`, the Region slicer also filters this page.

## Step 6 - Interactivity checklist
- [ ] Slicers synced across pages
- [ ] Page navigator on every page
- [ ] Drill-down on region/branch matrix, drill-through to RM Detail
- [ ] Tooltip page on the Executive Summary visuals
- [ ] Metric Selector slicer driving `[Selected Metric]`
- [ ] Target Renewal Rate what-if slicer driving RM Tier colours
- [ ] Dynamic title on the region chart (`[Region Title]`)
- [ ] Bookmarks: "All regions", "At-risk focus" (At-Risk filter), "Reset" and a Reset button
- [ ] `View > Performance analyzer` run once to check for slow visuals

## Step 7 - Save and submit
Save as `Insurance_Renewal_Dashboard.pbix`, and push to GitHub with the folders in this project. Export screenshots of each page to `docs/` for the README.
