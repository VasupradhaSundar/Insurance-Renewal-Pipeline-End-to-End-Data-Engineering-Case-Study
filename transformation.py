"""
transformation.py  -  Steps 2 & 3: cleaning, RENEWAL_MASTER and star-schema export
----------------------------------------------------------------------------------
Principles (from the brief):
  * FLAG before you fix  -> every issue is written to DQ_Issue_Log with the action taken.
  * Only exact / key duplicates are dropped. No other record is ever removed.
  * Output: RENEWAL_MASTER.csv (1 row per policy) + star schema tables for Power BI.

Run:  python scripts/transformation.py <path_to_xlsx>
"""
import logging
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from ingestion import load_raw, validate, profile

log = logging.getLogger("transformation")
ROOT = Path(__file__).resolve().parents[1]
ISSUES = []          # list of DataFrames -> DQ_Issue_Log


# ---------------------------------------------------------------- helpers
def flag(df, mask, table, key, column, issue, severity, action):
    """Record every row in `mask` in the issue log. Returns the count."""
    mask = pd.Series(mask, index=df.index).fillna(False)
    n = int(mask.sum())
    if n:
        ISSUES.append(pd.DataFrame({
            "SOURCE_TABLE": table, "KEY_TYPE": key, "RECORD_KEY": df.loc[mask, key].values,
            "COLUMN": column, "ISSUE": issue, "SEVERITY": severity, "ACTION_TAKEN": action}))
    log.info("  [%s] %-34s %-45s n=%d", table, column, issue, n)
    return n


def dedupe(df, table, key, order_col, ascending=True):
    """Drop exact duplicate rows, then keep one row per key (sorted by order_col)."""
    before = len(df)
    exact = df.duplicated(keep="first")
    flag(df, exact, table, key, "ALL COLUMNS", "Exact duplicate row", "Medium", "Removed duplicate")
    df = df[~exact]
    df = df.sort_values(order_col, ascending=ascending, kind="stable")
    kd = df.duplicated(key, keep="last")
    flag(df, kd, table, key, key, "Duplicate key, conflicting values",
         "Medium", f"Kept one row per key (best by {order_col})")
    df = df[~kd]
    log.info("  [%s] dedupe %d -> %d rows", table, before, len(df))
    return df


def to_title(s):
    return s.astype("string").str.strip().str.title()


# ---------------------------------------------------------------- T2 hierarchy
def clean_hierarchy(h):
    t = "T2_Hierarchy_Master"
    log.info("CLEAN %s (%d rows)", t, len(h))
    h = h.copy()
    for c in h.select_dtypes(include=["object", "string"]).columns:
        h[c] = h[c].astype("string").str.strip()
    # standardise region casing
    reg = to_title(h["REGION"])
    flag(h, reg.notna() & (reg != h["REGION"]), t, "RM_ENTRA_ID", "REGION",
         "Inconsistent casing (e.g. 'north')", "Low", "Standardised to Title Case")
    h["REGION"] = reg
    h["_nulls"] = h.isna().sum(axis=1)
    h = dedupe(h, t, "RM_ENTRA_ID", "_nulls", ascending=False)   # keep most complete row
    # missing REGION -> derive from Regional Director; missing BRANCH -> derive from Branch Manager
    rd_map = h.dropna(subset=["REGION"]).groupby("RD_ENTRA_ID")["REGION"].agg(lambda s: s.mode()[0])
    bm_map = h.dropna(subset=["BRANCH"]).groupby("BM_ENTRA_ID")["BRANCH"].agg(lambda s: s.mode()[0])
    m = h["REGION"].isna()
    flag(h, m, t, "RM_ENTRA_ID", "REGION", "Missing region", "High", "Imputed from RD_ENTRA_ID mapping")
    h.loc[m, "REGION"] = h.loc[m, "RD_ENTRA_ID"].map(rd_map)
    m = h["BRANCH"].isna()
    flag(h, m, t, "RM_ENTRA_ID", "BRANCH", "Missing branch", "High", "Imputed from BM_ENTRA_ID mapping")
    h.loc[m, "BRANCH"] = h.loc[m, "BM_ENTRA_ID"].map(bm_map)
    log.info("  [%s] remaining nulls REGION=%d BRANCH=%d", t, h.REGION.isna().sum(), h.BRANCH.isna().sum())
    return h.drop(columns="_nulls")


# ---------------------------------------------------------------- T3 policy master
def clean_policy(p, t4_dates):
    t = "T3_Policy_Master"
    log.info("CLEAN %s (%d rows)", t, len(p))
    p = p.copy()
    st = p["STATUS1"].astype("string").str.strip().str.upper().str.replace(r"\s+", "", regex=True)
    flag(p, st != p["STATUS1"], t, "POLICY_NUMBER", "STATUS1",
         "Inconsistent labels ('Over Due','due','Upcoming')", "Low", "Standardised to UPPER, no spaces")
    p["STATUS1"] = st
    # LOAD_DATE anomalies (system snapshot should be a single date)
    mode_load = p["LOAD_DATE"].mode()[0]
    bad = p["LOAD_DATE"] != mode_load
    flag(p, bad, t, "POLICY_NUMBER", "LOAD_DATE", f"LOAD_DATE differs from snapshot {mode_load.date()}",
         "Medium", "Reset to snapshot date")
    p.loc[bad, "LOAD_DATE"] = mode_load
    p = dedupe(p, t, "POLICY_NUMBER", "LOAD_DATE")
    # missing renewal date -> take from tracker
    m = p["RENEWAL_DATE"].isna()
    flag(p, m, t, "POLICY_NUMBER", "RENEWAL_DATE", "Missing renewal date", "High", "Filled from T4_Renewal_Tracker")
    p["RENEWAL_DATE"] = p["RENEWAL_DATE"].fillna(p["POLICY_NUMBER"].map(t4_dates))
    # premium at renewal: missing or negative
    m = p["PREMIUM_AT_RENEWAL"].isna()
    flag(p, m, t, "POLICY_NUMBER", "PREMIUM_AT_RENEWAL", "Missing premium", "High", "Filled from T4_Renewal_Tracker")
    m2 = p["PREMIUM_AT_RENEWAL"] < 0
    flag(p, m2, t, "POLICY_NUMBER", "PREMIUM_AT_RENEWAL", "Negative premium (invalid)", "High", "Replaced with T4 value")
    p.loc[m2, "PREMIUM_AT_RENEWAL"] = np.nan
    return p


# ---------------------------------------------------------------- T1 request log
def clean_requests(r, rm_names):
    t = "T1_Request_Log"
    log.info("CLEAN %s (%d rows)", t, len(r))
    r = r.copy()
    r = dedupe(r, t, "POLICY_NUMBER", "REQUESTED_TIME")
    m = r["UPDATED_STATUS"].isna() | (r["UPDATED_STATUS"] == "UNKNOWN")
    flag(r, m, t, "POLICY_NUMBER", "UPDATED_STATUS", "Missing / 'UNKNOWN' status", "Medium", "Set to 'UNKNOWN'")
    r["UPDATED_STATUS"] = r["UPDATED_STATUS"].fillna("UNKNOWN")
    m = r["COMMENTS"].isna()
    flag(r, m, t, "POLICY_NUMBER", "COMMENTS", "Missing comment", "Low", "Set to 'No comment'")
    r["COMMENTS"] = r["COMMENTS"].fillna("No comment")
    m = r["RM_NAME"].isna()
    flag(r, m, t, "POLICY_NUMBER", "RM_NAME", "Missing RM name", "Medium", "Looked up from hierarchy via RM_ENTRA_ID")
    r["RM_NAME"] = r["RM_NAME"].fillna(r["RM_ENTRA_ID"].map(rm_names))
    m = r["UPDATED_TIME"] < r["REQUESTED_TIME"]
    flag(r, m, t, "POLICY_NUMBER", "UPDATED_TIME", "Updated before requested (time travel)", "Medium",
         "Turnaround set to null; timestamps kept")
    r["REQUEST_TAT_HOURS"] = ((r["UPDATED_TIME"] - r["REQUESTED_TIME"]).dt.total_seconds() / 3600).round(1)
    r.loc[m, "REQUEST_TAT_HOURS"] = np.nan
    return r


# ---------------------------------------------------------------- T4 renewal tracker
def clean_tracker(t4, as_of):
    t = "T4_Renewal_Tracker"
    log.info("CLEAN %s (%d rows)", t, len(t4))
    d = t4.copy()
    d = dedupe(d, t, "POLICY_NUMBER", "MODIFIED_DATE")
    # currency labels
    cur = d["CURRENCY"].astype("string").str.strip().str.upper().replace({"RS": "INR"})
    flag(d, cur != d["CURRENCY"], t, "POLICY_NUMBER", "CURRENCY", "Non-standard currency label ('Rs','usd')",
         "Low", "Standardised to ISO code (INR / USD)")
    d["CURRENCY"] = cur
    # missing text fields
    m = d["CLIENT_NAME"].isna()
    flag(d, m, t, "POLICY_NUMBER", "CLIENT_NAME", "Missing client name", "Medium", "Set to 'Unknown'")
    d["CLIENT_NAME"] = d["CLIENT_NAME"].fillna("Unknown")
    m = d["EDIT_APPROVAL"].isna()
    flag(d, m, t, "POLICY_NUMBER", "EDIT_APPROVAL", "Missing edit approval", "Medium", "Set to 'Not Specified'")
    d["EDIT_APPROVAL"] = d["EDIT_APPROVAL"].fillna("Not Specified")
    d["REASON"] = d["REASON"].fillna("Not Applicable")
    d["COMMENTS"] = d["COMMENTS"].fillna("No comment")
    # contact details validity
    m = d["CLIENT_EMAIL_ADDRESS"].isna()
    flag(d, m, t, "POLICY_NUMBER", "CLIENT_EMAIL_ADDRESS", "Missing email", "Medium", "Left blank; EMAIL_VALID=0")
    bad_email = d["CLIENT_EMAIL_ADDRESS"].notna() & ~d["CLIENT_EMAIL_ADDRESS"].astype("string").str.match(r"^[^@\s]+@[^@\s]+\.\w+$")
    flag(d, bad_email, t, "POLICY_NUMBER", "CLIENT_EMAIL_ADDRESS", "Invalid email format", "Medium", "Kept; EMAIL_VALID=0")
    d["EMAIL_VALID"] = (~(m | bad_email)).astype(int)
    bad_ph = d["CLIENT_PHONE_NUMBER"].astype(str).str.len() != 12
    flag(d, bad_ph, t, "POLICY_NUMBER", "CLIENT_PHONE_NUMBER", "Phone not 12 digits (91+10)", "Medium", "Kept; PHONE_VALID=0")
    d["PHONE_VALID"] = (~bad_ph).astype(int)
    # premiums: NEW_PREMIUM negative -> use PREMIUM column (identical in all clean rows)
    neg = d["NEW_PREMIUM"] <= 0
    flag(d, neg, t, "POLICY_NUMBER", "NEW_PREMIUM", "Negative / zero new premium", "High", "Replaced with PREMIUM column")
    d["NEW_PREMIUM_CLEAN"] = np.where(neg, d["PREMIUM"], d["NEW_PREMIUM"])
    # PR_RATIO = new premium / premium at renewal, valid 0..5
    pr = d["NEW_PREMIUM_CLEAN"] / d["PREMIUM_AT_RENEWAL"]
    out = (d["PR_RATIO"] < 0) | (d["PR_RATIO"] > 5)
    flag(d, out, t, "POLICY_NUMBER", "PR_RATIO", "PR_RATIO outside valid range 0-5", "High", "Recomputed = NEW_PREMIUM / PREMIUM_AT_RENEWAL")
    dev = ~out & ((d["PR_RATIO"] - pr).abs() > 0.01)
    flag(d, dev, t, "POLICY_NUMBER", "PR_RATIO", "PR_RATIO disagrees with premiums", "Medium", "Recomputed")
    d["PR_RATIO_CLEAN"] = pr.round(4)
    d["PREMIUM_DIFF_CLEAN"] = (d["NEW_PREMIUM_CLEAN"] - d["PREMIUM_AT_RENEWAL"]).round(2)
    d["LAC_PREMIUM_CLEAN"] = (d["NEW_PREMIUM_CLEAN"] / 1e5).round(4)
    # contact dates
    fut = d["CLIENT_CONTACTED_DATE"] > as_of
    flag(d, fut, t, "POLICY_NUMBER", "CLIENT_CONTACTED_DATE", f"Contact date after snapshot {as_of.date()}",
         "High", "Date kept; DAYS_SINCE_CONTACTED set to null")
    d["DAYS_SINCE_CONTACTED_CLEAN"] = (as_of - d["CLIENT_CONTACTED_DATE"]).dt.days
    d.loc[fut, "DAYS_SINCE_CONTACTED_CLEAN"] = np.nan
    return d


# ---------------------------------------------------------------- business rules (flag only)
def business_rules(m, as_of):
    t = "RENEWAL_MASTER"
    log.info("BUSINESS RULES on %d policies", len(m))
    k = "POLICY_NUMBER"
    d = m["DAYS_TO_RENEWAL"]
    flag(m, (m.STATUS1 == "OVERDUE") & (d > 0), t, k, "STATUS1", "OVERDUE but renewal date is in the future", "High", "Flagged only")
    flag(m, m.STATUS1.isin(["DUE", "UPCOMING"]) & (d < 0), t, k, "STATUS1", "DUE/UPCOMING but renewal date already passed", "High", "Flagged only")
    flag(m, (m.STATUS1 == "RENEWED") & (m.TRACKER_STATUS != "RENEWED"), t, k, "STATUS1 vs STATUS", "Policy RENEWED but tracker outcome is not RENEWED", "High", "Flagged only")
    flag(m, (m.STATUS1 != "RENEWED") & (m.TRACKER_STATUS == "RENEWED"), t, k, "STATUS1 vs STATUS", "Tracker says RENEWED but policy status is not", "High", "Flagged only")
    flag(m, (m.TRACKER_STATUS == "RENEWED") & m.NEW_POLICY_NUMBER.isna(), t, k, "NEW_POLICY_NUMBER", "RENEWED without a new policy number", "Medium", "Flagged only")
    flag(m, m.POL_CURRENT_STATUS.isin(["LAPSED", "CANCELLED"]) & (m.STATUS1 == "RENEWED"), t, k, "POL_CURRENT_STATUS", "RENEWED but policy is LAPSED/CANCELLED", "Medium", "Flagged only")
    flag(m, m.RM_MISMATCH_T1_T4 == 1, t, k, "RM_ENTRA_ID", "Request-log RM differs from tracker RM", "Medium",
         "Tracker/hierarchy treated as source of truth")
    flag(m, m.HIERARCHY_MISMATCH == 1, t, k, "REGION/BRANCH", "Tracker region/branch differs from hierarchy master", "Medium",
         "Hierarchy master used")
    flag(m, (m.CURRENCY == "USD"), t, k, "CURRENCY", "USD policy in INR book - amounts same scale, no FX rate supplied",
         "Info", "No conversion applied; report as-reported amounts")


# ---------------------------------------------------------------- build everything
def build(xlsx):
    raw = load_raw(xlsx)
    validate(raw)
    profile(raw).to_csv(ROOT / "reports" / "data_profile.csv", index=False)

    h = clean_hierarchy(raw["T2_Hierarchy_Master"])
    t4_dates = raw["T4_Renewal_Tracker"].drop_duplicates("POLICY_NUMBER").set_index("POLICY_NUMBER")["RENEWAL_DATE"]
    p = clean_policy(raw["T3_Policy_Master"], t4_dates)

    # Source system "today": infer from DAYS_TO_RENEWAL (must be consistent with RENEWAL_DATE)
    off = (p["RENEWAL_DATE"] - pd.to_timedelta(p["DAYS_TO_RENEWAL"], unit="D")).dropna()
    as_of = off.mode()[0]
    load_date = p["LOAD_DATE"].mode()[0]
    log.info("Inferred source snapshot date = %s (LOAD_DATE says %s)", as_of.date(), load_date.date())
    flag(p, p["LOAD_DATE"] != as_of, "T3_Policy_Master", "POLICY_NUMBER", "LOAD_DATE / DAYS_TO_RENEWAL",
         f"LOAD_DATE {load_date.date()} disagrees with date implied by DAYS_TO_RENEWAL ({as_of.date()})",
         "Info", "DAYS_TO_RENEWAL recomputed against inferred snapshot date")
    p["DAYS_TO_RENEWAL_CLEAN"] = (p["RENEWAL_DATE"] - as_of).dt.days
    flag(p, p["DAYS_TO_RENEWAL"] != p["DAYS_TO_RENEWAL_CLEAN"], "T3_Policy_Master", "POLICY_NUMBER", "DAYS_TO_RENEWAL",
         "Source days-to-renewal inconsistent with renewal date", "High", "Recomputed from RENEWAL_DATE")

    t4 = clean_tracker(raw["T4_Renewal_Tracker"], as_of)
    rm_names = h.set_index("RM_ENTRA_ID")["RELATIONSHIP_MANAGER"].to_dict()
    r = clean_requests(raw["T1_Request_Log"], rm_names)

    # ---- fill missing T3 premium from T4 (done here because T4 is now clean)
    p["PREMIUM_AT_RENEWAL"] = p["PREMIUM_AT_RENEWAL"].fillna(p["POLICY_NUMBER"].map(t4.set_index("POLICY_NUMBER")["PREMIUM_AT_RENEWAL"]))

    # ---- RENEWAL_MASTER: tracker is the base (one row per policy)
    m = t4.rename(columns={"STATUS": "TRACKER_STATUS", "COMMENTS": "TRACKER_COMMENTS",
                           "RM_NAME": "RM_NAME_T4", "REASON": "NOT_RENEWED_REASON"}).copy()
    m = m.merge(p[["POLICY_NUMBER", "POL_CURRENT_STATUS", "POL_POLICY_STATUS", "DAYS_TO_RENEWAL_CLEAN"]],
                on="POLICY_NUMBER", how="left")
    m = m.rename(columns={"DAYS_TO_RENEWAL_CLEAN": "DAYS_TO_RENEWAL"})
    m = m.merge(r[["POLICY_NUMBER", "RM_ENTRA_ID", "REQUESTED_TIME", "UPDATED_TIME", "UPDATED_STATUS", "COMMENTS", "REQUEST_TAT_HOURS"]]
                .rename(columns={"RM_ENTRA_ID": "REQUEST_RM_ID", "UPDATED_STATUS": "REQUEST_STATUS", "COMMENTS": "REQUEST_COMMENTS"}),
                on="POLICY_NUMBER", how="left")
    log.info("MERGE counts: tracker=%d policy-matched=%d request-matched=%d", len(t4),
             m.POL_CURRENT_STATUS.notna().sum(), m.REQUEST_STATUS.notna().sum())
    m["RM_MISMATCH_T1_T4"] = ((m.REQUEST_RM_ID.astype("object") != m.RM_ENTRA_ID.astype("object")) & m.REQUEST_RM_ID.notna()).astype(int)
    # hierarchy authority for region / branch / names
    hh = h.set_index("RM_ENTRA_ID")
    m["HIERARCHY_MISMATCH"] = ((m.RM_ENTRA_ID.map(hh["REGION"]).astype("object") != m.REGION.astype("object")) |
                               (m.RM_ENTRA_ID.map(hh["BRANCH"]).astype("object") != m.BRANCH.astype("object"))).astype(int)
    missing_rm = ~m.RM_ENTRA_ID.isin(hh.index)
    flag(m, missing_rm, "RENEWAL_MASTER", "POLICY_NUMBER", "RM_ENTRA_ID", "RM not found in hierarchy master", "High", "Hierarchy built from tracker attributes")
    m.loc[~missing_rm, "REGION"] = m.loc[~missing_rm, "RM_ENTRA_ID"].map(hh["REGION"])
    m.loc[~missing_rm, "BRANCH"] = m.loc[~missing_rm, "RM_ENTRA_ID"].map(hh["BRANCH"])
    m["HIERARCHY_MISMATCH"] = np.where(missing_rm, 0, m["HIERARCHY_MISMATCH"])

    # ---- KPI flags
    m["IS_RENEWED"] = (m.STATUS1 == "RENEWED").astype(int)
    m["IS_OVERDUE"] = (m.STATUS1 == "OVERDUE").astype(int)
    m["IS_CONTACTED"] = (m.CLIENT_CONTACTED == "Yes").astype(int)
    recent = (m.IS_CONTACTED == 1) & (m.DAYS_SINCE_CONTACTED_CLEAN <= 30)
    m["IS_AT_RISK"] = ((m.IS_RENEWED == 0) & (m.DAYS_TO_RENEWAL <= 30) & ~recent).astype(int)
    bins = [-np.inf, -1, 30, 60, 90, np.inf]
    labels = ["Past due", "0-30 days", "31-60 days", "61-90 days", "90+ days"]
    m["RENEWAL_AGING_BUCKET"] = pd.cut(m.DAYS_TO_RENEWAL, bins=bins, labels=labels).astype("string")
    m["PR_BAND"] = pd.cut(m.PR_RATIO_CLEAN, [-np.inf, 0.95, 1.05, 1.15, np.inf],
                          labels=["Decrease (<0.95)", "Flat (0.95-1.05)", "Moderate (1.05-1.15)", "High (>1.15)"]).astype("string")
    m["AGING_SORT"] = pd.Series(pd.Categorical(m.RENEWAL_AGING_BUCKET, categories=labels, ordered=True).codes + 1, index=m.index)
    m["PR_BAND_SORT"] = pd.Series(pd.Categorical(m.PR_BAND, categories=list(m.PR_BAND.dropna().unique()), ordered=False).codes, index=m.index)
    order = {"Decrease (<0.95)": 1, "Flat (0.95-1.05)": 2, "Moderate (1.05-1.15)": 3, "High (>1.15)": 4}
    m["PR_BAND_SORT"] = m.PR_BAND.map(order)
    m["AS_OF_DATE"] = as_of

    business_rules(m, as_of)

    issues = pd.concat(ISSUES, ignore_index=True)
    issues["ISSUE_CATEGORY"] = np.where(issues.SOURCE_TABLE == "RENEWAL_MASTER", "Business rule / cross-table", "Data defect")
    # RM key lets Region/RM slicers filter the DQ log through Dim_RM
    pol_rm = m.set_index("POLICY_NUMBER")["RM_ENTRA_ID"]
    issues["RM_ENTRA_ID"] = np.where(issues.KEY_TYPE == "RM_ENTRA_ID", issues.RECORD_KEY, issues.RECORD_KEY.map(pol_rm))
    sev_rank = {"Low": 1, "Medium": 2, "High": 3}
    pol = issues[(issues.KEY_TYPE == "POLICY_NUMBER") & (issues.SEVERITY != "Info")]
    defects = pol[pol.ISSUE_CATEGORY == "Data defect"]
    rules = pol[(pol.ISSUE_CATEGORY != "Data defect") & ~pol.ISSUE.str.startswith("Request-log RM differs")]
    m["DQ_ISSUE_COUNT"] = m.POLICY_NUMBER.map(defects.groupby("RECORD_KEY").size()).fillna(0).astype(int)
    m["HAS_DQ_ISSUE"] = (m.DQ_ISSUE_COUNT > 0).astype(int)
    m["DQ_SEVERITY_MAX"] = m.POLICY_NUMBER.map(
        defects.assign(r=defects.SEVERITY.map(sev_rank)).groupby("RECORD_KEY")["r"].max()
    ).map({1: "Low", 2: "Medium", 3: "High"}).fillna("None")
    m["RULE_CONFLICT_COUNT"] = m.POLICY_NUMBER.map(rules.groupby("RECORD_KEY").size()).fillna(0).astype(int)
    m["HAS_RULE_CONFLICT"] = (m.RULE_CONFLICT_COUNT > 0).astype(int)
    return m, h, issues, as_of


def export(m, h, issues, as_of):
    out, star = ROOT / "data", ROOT / "data" / "star"
    fmt = dict(index=False, date_format="%Y-%m-%d")

    master_cols = [
        "POLICY_NUMBER", "NEW_POLICY_NUMBER", "PRODUCT", "CLIENT_NAME", "CLIENT_PHONE_NUMBER", "CLIENT_EMAIL_ADDRESS",
        "EMAIL_VALID", "PHONE_VALID", "AGENT_NAME", "RM_ENTRA_ID", "RELATIONSHIP_MANAGER", "BM_ENTRA_ID", "BRANCH_MANAGER",
        "BOM_ENTRA_ID", "BUSINESS_OFFICE_MANAGER", "RD_ENTRA_ID", "REGIONAL_DIRECTOR", "REGION", "BRANCH", "CURRENCY",
        "RENEWAL_DATE", "POLICY_COVER_TILL", "AS_OF_DATE", "DAYS_TO_RENEWAL", "RENEWAL_AGING_BUCKET", "AGING_SORT", "STATUS1", "TRACKER_STATUS",
        "POL_CURRENT_STATUS", "POL_POLICY_STATUS", "EDIT_APPROVAL", "NOT_RENEWED_REASON", "TRACKER_COMMENTS", "MODIFIED_DATE",
        "CLIENT_CONTACTED", "CLIENT_CONTACTED_DATE", "DAYS_SINCE_CONTACTED_CLEAN", "REQUEST_RM_ID", "REQUESTED_TIME", "UPDATED_TIME",
        "REQUEST_STATUS", "REQUEST_COMMENTS", "REQUEST_TAT_HOURS", "PREMIUM_AT_RENEWAL", "NEW_PREMIUM_CLEAN", "PREMIUM_DIFF_CLEAN",
        "LAC_PREMIUM_CLEAN", "GROSS_PREMIUM", "PR_RATIO_CLEAN", "PR_BAND", "PR_BAND_SORT", "IS_RENEWED", "IS_OVERDUE", "IS_CONTACTED", "IS_AT_RISK",
        "RM_MISMATCH_T1_T4", "HIERARCHY_MISMATCH", "DQ_ISSUE_COUNT", "HAS_DQ_ISSUE", "DQ_SEVERITY_MAX",
        "RULE_CONFLICT_COUNT", "HAS_RULE_CONFLICT"]
    master = m[master_cols].rename(columns={
        "DAYS_SINCE_CONTACTED_CLEAN": "DAYS_SINCE_CONTACTED", "NEW_PREMIUM_CLEAN": "NEW_PREMIUM",
        "PREMIUM_DIFF_CLEAN": "PREMIUM_DIFF", "LAC_PREMIUM_CLEAN": "LAC_PREMIUM", "PR_RATIO_CLEAN": "PR_RATIO"})
    assert master.POLICY_NUMBER.is_unique, "RENEWAL_MASTER must be one row per policy"
    master.to_csv(out / "RENEWAL_MASTER.csv", **fmt)
    log.info("WROTE RENEWAL_MASTER.csv rows=%d cols=%d", *master.shape)

    # ---- star schema -------------------------------------------------------
    fact_cols = ["POLICY_NUMBER", "NEW_POLICY_NUMBER", "RM_ENTRA_ID", "PRODUCT", "AGENT_NAME", "RENEWAL_DATE", "CLIENT_CONTACTED_DATE",
                 "STATUS1", "TRACKER_STATUS", "POL_CURRENT_STATUS", "POL_POLICY_STATUS", "EDIT_APPROVAL", "NOT_RENEWED_REASON",
                 "CLIENT_CONTACTED", "RENEWAL_AGING_BUCKET", "AGING_SORT", "PR_BAND", "PR_BAND_SORT", "REQUEST_STATUS", "CURRENCY", "DQ_SEVERITY_MAX",
                 "DAYS_TO_RENEWAL", "DAYS_SINCE_CONTACTED", "REQUEST_TAT_HOURS", "PREMIUM_AT_RENEWAL", "NEW_PREMIUM", "PREMIUM_DIFF",
                 "LAC_PREMIUM", "GROSS_PREMIUM", "PR_RATIO", "IS_RENEWED", "IS_OVERDUE", "IS_CONTACTED", "IS_AT_RISK",
                 "RM_MISMATCH_T1_T4", "HIERARCHY_MISMATCH", "EMAIL_VALID", "PHONE_VALID", "DQ_ISSUE_COUNT", "HAS_DQ_ISSUE",
                 "RULE_CONFLICT_COUNT", "HAS_RULE_CONFLICT"]
    master[fact_cols].to_csv(star / "Fact_Renewal.csv", **fmt)

    dim_rm = h[["RM_ENTRA_ID", "RELATIONSHIP_MANAGER", "BM_ENTRA_ID", "BRANCH_MANAGER", "BOM_ENTRA_ID", "BUSINESS_OFFICE_MANAGER",
                "RD_ENTRA_ID", "REGIONAL_DIRECTOR", "REGION", "BRANCH"]].copy()
    extra = master[~master.RM_ENTRA_ID.isin(dim_rm.RM_ENTRA_ID)].drop_duplicates("RM_ENTRA_ID")[dim_rm.columns]
    if len(extra):
        log.warning("Adding %d RMs found only in tracker to Dim_RM", len(extra))
        dim_rm = pd.concat([dim_rm, extra])
    dim_rm = dim_rm.sort_values("RM_ENTRA_ID")
    dim_rm.to_csv(star / "Dim_RM.csv", **fmt)

    pd.DataFrame({"PRODUCT": sorted(master.PRODUCT.dropna().unique())}).assign(
        PRODUCT_TYPE=lambda x: x.PRODUCT.map(lambda p: "Life" if p in ["Term Life", "Endowment", "ULIP"] else
                                             "Health" if p in ["Health", "Critical Illness"] else "General")
    ).to_csv(star / "Dim_Product.csv", **fmt)

    pd.DataFrame({"STATUS1": ["RENEWED", "UPCOMING", "DUE", "OVERDUE"], "STATUS_SORT": [1, 2, 3, 4],
                  "STATUS_GROUP": ["Closed", "Open", "Open", "Lapse risk"]}).to_csv(star / "Dim_Status.csv", **fmt)

    dates = pd.date_range("2026-01-01", "2027-12-31")
    pd.DataFrame({"DATE": dates, "YEAR": dates.year, "QUARTER": "Q" + dates.quarter.astype(str),
                  "MONTH_NUM": dates.month, "MONTH_NAME": dates.strftime("%b"), "YEAR_MONTH": dates.strftime("%Y-%m"),
                  "WEEK_NUM": dates.isocalendar().week.values, "DAY_NAME": dates.strftime("%a"),
                  "IS_PAST_AS_OF": (dates <= as_of).astype(int)}).to_csv(star / "Dim_Date.csv", **fmt)

    issues.to_csv(star / "DQ_Issue_Log.csv", index=False)

    # ---- DQ summary -------------------------------------------------------
    summ = (issues.groupby(["SOURCE_TABLE", "ISSUE_CATEGORY", "COLUMN", "ISSUE", "SEVERITY", "ACTION_TAKEN"]).size()
            .reset_index(name="RECORDS_AFFECTED")
            .sort_values(["SOURCE_TABLE", "RECORDS_AFFECTED"], ascending=[True, False]))
    summ.to_csv(ROOT / "reports" / "data_quality_report.csv", index=False)
    write_dq_markdown(summ, master, as_of)
    return master


def write_dq_markdown(summ, master, as_of):
    L = ["# Data Quality Report", "",
         f"Snapshot date used: **{as_of.date()}** | Policies in RENEWAL_MASTER: **{len(master):,}** | "
         f"Policies with at least one data defect: **{int(master.HAS_DQ_ISSUE.sum()):,}** "
         f"({master.HAS_DQ_ISSUE.mean():.1%}) | with a business-rule conflict: **{int(master.HAS_RULE_CONFLICT.sum()):,}** "
         f"({master.HAS_RULE_CONFLICT.mean():.1%})", ""]
    for tbl, g in summ.groupby("SOURCE_TABLE"):
        L += [f"## {tbl}", "", "| Column | Issue | Severity | Records | Action |", "|---|---|---|---:|---|"]
        for _, r in g.iterrows():
            L.append(f"| {r.COLUMN} | {r.ISSUE} | {r.SEVERITY} | {r.RECORDS_AFFECTED:,} | {r.ACTION_TAKEN} |")
        L.append("")
    (ROOT / "reports" / "data_quality_report.md").write_text("\n".join(L))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(), logging.FileHandler(ROOT / "reports" / "pipeline_run.log", mode="w")])
    path = sys.argv[1] if len(sys.argv) > 1 else "Insurance_Renewal_Dataset.xlsx"
    master, hier, issues, as_of = build(path)
    export(master, hier, issues, as_of)
    log.info("DONE")
