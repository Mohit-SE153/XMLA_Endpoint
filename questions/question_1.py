# --- questions/question_1.py ---
import os
import pandas as pd
import requests
import msal
import re
from datetime import datetime
from dotenv import load_dotenv

# Load .env from project root
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

TENANT_ID = os.getenv("TENANT_ID")
CLIENT_ID = os.getenv("CLIENT_ID")
CLIENT_SECRET = os.getenv("CLIENT_SECRET")
WORKSPACE_ID = os.getenv("WORKSPACE_ID")
DATASET_ID = os.getenv("DATASET_ID")

if not all([TENANT_ID, CLIENT_ID, CLIENT_SECRET, WORKSPACE_ID, DATASET_ID]):
    raise ValueError("Missing required environment variables in .env")

AUTHORITY = f"https://login.microsoftonline.com/{TENANT_ID}"
SCOPE = ["https://analysis.windows.net/powerbi/api/.default"]

# Column mappings (keep clean, no table qualifiers)
DYNAMIC_COLUMNS = {
    "Client": "FinalCustomerName",
    "Company_Code": "Company Code",
    "Segment": "Segment",
}

# Revenue & Cost groups
REVENUE_GROUP1 = ["ONSITE", "OFFSHORE", "INDIRECT REVENUE"]
COST_GROUP1 = [
    "Direct Expense", "OWN OVERHEADS", "Indirect Expense",
    "Project Level Depreciation", "Direct Expense - DU Block Seats Allocation",
    "Direct Expense - DU Pool Allocation", "Establishment Expenses"
]

# ----------------------------------------------------------------------
# Authentication with caching
# ----------------------------------------------------------------------
_sp_token_cache = {"token": None, "expires_on": 0}

def init_msal_app():
    return msal.ConfidentialClientApplication(
        CLIENT_ID, authority=AUTHORITY, client_credential=CLIENT_SECRET
    )

def get_service_principal_token():
    """Fetch and cache Azure AD token (1-hour validity)."""
    global _sp_token_cache
    now = int(datetime.utcnow().timestamp())

    if _sp_token_cache["token"] and _sp_token_cache["expires_on"] > now:
        return _sp_token_cache["token"]

    app = init_msal_app()
    result = app.acquire_token_for_client(scopes=SCOPE)
    if "access_token" not in result:
        raise Exception(f"Token acquisition failed: {result}")

    _sp_token_cache["token"] = result["access_token"]
    _sp_token_cache["expires_on"] = int(result.get("expires_on", 0))
    return result["access_token"]

# ----------------------------------------------------------------------
# Query execution
# ----------------------------------------------------------------------
def run_dax_query(dax_query: str):
    token = get_service_principal_token()
    url = f"https://api.powerbi.com/v1.0/myorg/groups/{WORKSPACE_ID}/datasets/{DATASET_ID}/executeQueries"

    resp = requests.post(
        url,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json={"queries": [{"query": dax_query}]},
    )
    if resp.status_code != 200:
        raise Exception(f"DAX execution failed: {resp.status_code} - {resp.text}")

    result = resp.json()
    tables = result.get("results", [])[0].get("tables", [])
    if not tables:
        return [], []

    table = tables[0]
    if "rows" not in table or not table["rows"]:
        return [], []

    rows = table["rows"]
    columns = list(rows[0].keys())
    row_values = [[r.get(col) for col in columns] for r in rows]

    return columns, row_values

# ----------------------------------------------------------------------
# Processing
# ----------------------------------------------------------------------
def calculate_cm_percentage(df_raw, summarize_by, cm_threshold):
    if df_raw.empty:
        return pd.DataFrame()

    df_column_name = DYNAMIC_COLUMNS.get(summarize_by)
    if not df_column_name or df_column_name not in df_raw.columns:
        print(f"Column {df_column_name} not found in DataFrame columns: {df_raw.columns}")
        return pd.DataFrame()

    # Revenue
    df1_revenue = df_raw[df_raw['Group1'].isin(REVENUE_GROUP1)].copy()
    df2_revenue_agg = df1_revenue.groupby(['Month', df_column_name]).agg(
        Revenue=('Amount in USD', 'sum')
    ).reset_index()

    # Cost
    df3_cost = df_raw[df_raw['Group1'].isin(COST_GROUP1)].copy()
    df4_cost_agg = df3_cost.groupby(['Month', df_column_name]).agg(
        Cost=('Amount in USD', 'sum')
    ).reset_index()

    # Merge + CM%
    final_df = pd.merge(df2_revenue_agg, df4_cost_agg,
                        on=['Month', df_column_name], how='inner')
    final_df['CM%'] = ((final_df['Revenue'] - final_df['Cost']) / final_df['Revenue']) * 100

    # Filter by threshold
    final_df = final_df[final_df['CM%'] < cm_threshold]

    return final_df[['Month', df_column_name, 'Revenue', 'Cost', 'CM%']]

# ----------------------------------------------------------------------
# Entrypoint
# ----------------------------------------------------------------------
def get_result(user_query, start_date=None, end_date=None):
    try:
        if isinstance(user_query, dict):
            input_string = user_query.get("question", "")
        else:
            input_string = user_query or ""

        summarize_by = "Client"
        cm_threshold = 30

        lower_query = input_string.lower()
        for column_key in DYNAMIC_COLUMNS.keys():
            if column_key.lower() in lower_query or column_key.lower().replace("_", "") in lower_query:
                summarize_by = column_key
                break

        match = re.search(r'cm\s*(?:less than|below|under)\s*(\d+)%', lower_query)
        if match:
            cm_threshold = int(match.group(1))
        dax_column_name = DYNAMIC_COLUMNS[summarize_by]
        dax_query = f"""
        EVALUATE
        VAR DateFilter =
            FILTER(
                'P&L_Combined',
                'P&L_Combined'[Month] >= DATE({start_date.year}, {start_date.month}, {start_date.day}) &&
                'P&L_Combined'[Month] <= DATE({end_date.year}, {end_date.month}, {end_date.day})
            )
        RETURN
        SUMMARIZECOLUMNS(
            'P&L_Combined'[Month],
            'P&L_Combined'[Group1],
            'P&L_Combined'[{dax_column_name}],
            DateFilter,
            "Amount in USD", SUM('P&L_Combined'[Amount in USD])
        )
        """
        print("Running DAX query:\n", dax_query)
        columns, rows = run_dax_query(dax_query)

        if not rows:
            return "No data retrieved from Power BI."

        df_raw = pd.DataFrame(rows, columns=columns)

        # ✅ Normalize column names
        df_raw.rename(columns=lambda c: c.replace("P&L_Combined[", "")
                                          .replace("[", "")
                                          .replace("]", ""), inplace=True)

        if 'Month' in df_raw.columns:
            df_raw['Month'] = pd.to_datetime(df_raw['Month'], errors="coerce")

        summarized_df = calculate_cm_percentage(df_raw, summarize_by, cm_threshold)
        if summarized_df.empty:
            return "No data was found that matched the specified criteria."
        return summarized_df

    except Exception as e:
        return f"Error in question_1: {e}"

if __name__ == "__main__":
    print("done")
