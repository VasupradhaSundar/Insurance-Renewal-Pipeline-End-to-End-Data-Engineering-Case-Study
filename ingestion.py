"""
ingestion.py  -  Step 1: Data Ingestion, validation and profiling
-----------------------------------------------------------------
* Loads the four sheets of the renewal workbook.
* Validates schema (expected columns), data types and record counts.
* Profiles every table (nulls, duplicates, date ranges) -> reports/data_profile.csv

Run standalone:  python scripts/ingestion.py <path_to_xlsx>
Also imported by transformation.py (load_raw).
"""
import logging
import sys
from pathlib import Path

import pandas as pd

log = logging.getLogger("ingestion")

# Expected structure (taken from the case-study brief). rows = approximate.
EXPECTED = {
    "T2_Hierarchy_Master": dict(rows=85, key="RM_ENTRA_ID", cols=[
        "RELATIONSHIP_MANAGER", "RM_ENTRA_ID", "BRANCH_MANAGER", "BM_ENTRA_ID",
        "BUSINESS_OFFICE_MANAGER", "BOM_ENTRA_ID", "REGIONAL_DIRECTOR", "RD_ENTRA_ID",
        "REGION", "BRANCH"]),
    "T3_Policy_Master": dict(rows=8030, key="POLICY_NUMBER", cols=[
        "POLICY_NUMBER", "RENEWAL_DATE", "STATUS1", "POL_CURRENT_STATUS",
        "POL_POLICY_STATUS", "PREMIUM_AT_RENEWAL", "LOAD_DATE", "DAYS_TO_RENEWAL"]),
    "T1_Request_Log": dict(rows=8050, key="POLICY_NUMBER", cols=[
        "POLICY_NUMBER", "REGION", "BRANCH", "RM_NAME", "RM_ENTRA_ID", "REQUESTED_TIME",
        "COMMENTS", "UPDATED_TIME", "UPDATED_STATUS"]),
    "T4_Renewal_Tracker": dict(rows=8040, key="POLICY_NUMBER", cols=[
        "NEW_POLICY_NUMBER", "POLICY_NUMBER", "RM_ENTRA_ID", "NEW_PREMIUM", "STATUS1",
        "PREMIUM_AT_RENEWAL", "PREMIUM", "LAC_PREMIUM", "PR_RATIO", "RELATIONSHIP_MANAGER",
        "BRANCH_MANAGER", "BM_ENTRA_ID", "BUSINESS_OFFICE_MANAGER", "BOM_ENTRA_ID",
        "REGIONAL_DIRECTOR", "RD_ENTRA_ID", "REGION", "BRANCH", "PRODUCT", "CURRENCY",
        "CLIENT_NAME", "CLIENT_PHONE_NUMBER", "CLIENT_EMAIL_ADDRESS", "RENEWAL_DATE",
        "GROSS_PREMIUM", "POLICY_COVER_TILL", "EDIT_APPROVAL", "CLIENT_CONTACTED",
        "CLIENT_CONTACTED_DATE", "STATUS", "REASON", "COMMENTS", "MODIFIED_DATE",
        "MS_ENTRA_ID", "RM_NAME", "AGENT_NAME", "PREMIUM_DIFF", "DAYS_SINCE_CONTACTED"]),
}


def load_raw(xlsx_path):
    """Read all four sheets into a dict of DataFrames, logging row counts."""
    xl = pd.ExcelFile(xlsx_path)
    frames = {}
    for sheet in EXPECTED:
        if sheet not in xl.sheet_names:
            raise ValueError(f"Sheet {sheet} missing. Found: {xl.sheet_names}")
        df = xl.parse(sheet)
        frames[sheet] = df
        log.info("LOADED %-22s rows=%6d cols=%2d", sheet, *df.shape)
    return frames


def validate(frames):
    """Schema + record-count validation. Logs problems, returns True if schema is OK."""
    ok = True
    for sheet, spec in EXPECTED.items():
        df = frames[sheet]
        missing = set(spec["cols"]) - set(df.columns)
        extra = set(df.columns) - set(spec["cols"])
        if missing or extra:
            ok = False
            log.error("%s schema mismatch. missing=%s extra=%s", sheet, missing, extra)
        drift = abs(len(df) - spec["rows"]) / spec["rows"]
        level = logging.WARNING if drift > 0.05 else logging.INFO
        log.log(level, "%s row check: expected ~%d, got %d", sheet, spec["rows"], len(df))
        log.info("%s dtypes: %s", sheet, df.dtypes.astype(str).value_counts().to_dict())
    return ok


def profile(frames):
    """Column-level profile of every table."""
    rows = []
    for sheet, df in frames.items():
        key = EXPECTED[sheet]["key"]
        log.info("PROFILE %s: exact-duplicate rows=%d | duplicate %s=%d | unique %s=%d",
                 sheet, df.duplicated().sum(), key, df[key].duplicated().sum(),
                 key, df[key].nunique())
        for c in df.columns:
            s = df[c]
            rows.append(dict(
                TABLE=sheet, COLUMN=c, DTYPE=str(s.dtype), ROWS=len(df),
                NULLS=int(s.isna().sum()), NULL_PCT=round(s.isna().mean() * 100, 2),
                UNIQUE=int(s.nunique()),
                MIN=s.min() if s.dtype.kind in "iufM" else None,
                MAX=s.max() if s.dtype.kind in "iufM" else None))
    return pd.DataFrame(rows)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    path = sys.argv[1] if len(sys.argv) > 1 else "Insurance_Renewal_Dataset.xlsx"
    raw = load_raw(path)
    validate(raw)
    out = Path(__file__).resolve().parents[1] / "reports"
    out.mkdir(exist_ok=True)
    profile(raw).to_csv(out / "data_profile.csv", index=False)
    log.info("Profile written to %s", out / "data_profile.csv")
