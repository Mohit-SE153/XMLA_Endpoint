# questions/question_1.py
# This file is dedicated to solving Question 1.
# It contains the logic to connect to the XMLA endpoint,
# fetch the necessary data, and process it to return a result.

import pandas as pd
import msal
import uuid
from datetime import datetime, timedelta
import os
import sys
import platform
from pathlib import Path
from urllib.parse import quote_plus
import clr
import re
from dotenv import load_dotenv

# Load environment variables from .env file in the parent directory
load_dotenv(os.path.join(os.path.dirname(__file__), '..', '.env'))

# ----------------------------------------------------------------------
# Ensure parent folder is in sys.path so we can import from utils
# ----------------------------------------------------------------------
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from utils.date_parser import parse_date_filter

# ----------------------------------------------------------------------
# 0. DIRECTLY LOAD THE ADOMD.NET DLL using pythonnet
# ----------------------------------------------------------------------
try:
    dll_dir_path = Path(
        r'C:\Windows\Microsoft.NET\assembly\GAC_MSIL\Microsoft.AnalysisServices.AdomdClient\v4.0_15.0.0.0__89845dcd8080cc91')
    dll_file_path = dll_dir_path / 'Microsoft.AnalysisServices.AdomdClient.dll'

    python_arch = platform.architecture()[0]

    if not dll_file_path.exists():
        print(f"Error: The DLL file was not found at the specified path:\n{dll_file_path}")
        raise FileNotFoundError("ADOMD.NET DLL not found.")

    if sys.version_info >= (3, 8):
        os.add_dll_directory(str(dll_dir_path))
    else:
        print("Warning: os.add_dll_directory() is not available for this Python version.")

    print(f"Attempting to load assembly from: {dll_file_path}")

    clr.AddReference(str(dll_file_path))
    from Microsoft.AnalysisServices.AdomdClient import AdomdConnection, AdomdCommand, AdomdDataReader
    from System import DateTime as DotNetDateTime

    print("Successfully imported AdomdConnection.")

except ImportError as e:
    raise ImportError("The 'pythonnet' library is not installed.") from e
except Exception as e:
    raise Exception(f"Failed to load the AdomdClient DLL: {e}") from e

# ----------------------------------------------------------------------
# 1. Configuration (Updated for XMLA Endpoint)
# ----------------------------------------------------------------------
TENANT_ID = os.getenv("TENANT_ID")
CLIENT_ID = os.getenv("CLIENT_ID")
CLIENT_SECRET = os.getenv("CLIENT_SECRET")
WORKSPACE_NAME = os.getenv("WORKSPACE_NAME")
DATASET_NAME = os.getenv("DATASET_NAME")

if not all([TENANT_ID, CLIENT_ID, CLIENT_SECRET, WORKSPACE_NAME, DATASET_NAME]):
    raise ValueError("Missing one or more required environment variables. Please check your .env file.")

AUTHORITY = f"https://login.microsoftonline.com/{TENANT_ID}"

SCOPES_SP = ["https://analysis.windows.net/powerbi/api/.default"]

XMLA_ENDPOINT = f"powerbi://api.powerbi.com/v1.0/myorg/{WORKSPACE_NAME}"

# Mapping of natural language column references → dataset column names
DYNAMIC_COLUMNS = {
    'Client': 'FinalCustomerName',
    'Company_Code': 'Company_Code',
    'Segment': 'Segment'
}

REVENUE_GROUP1 = ["ONSITE", "OFFSHORE", "INDIRECT REVENUE"]
COST_GROUP1 = [
    "Direct Expense", "OWN OVERHEADS", "Indirect Expense",
    "Project Level Depreciation", "Direct Expense - DU Block Seats Allocation",
    "Direct Expense - DU Pool Allocation", "Establishment Expenses"
]


# ----------------------------------------------------------------------
# 2. Authentication Logic
# ----------------------------------------------------------------------
def init_msal_app():
    return msal.ConfidentialClientApplication(
        CLIENT_ID,
        authority=AUTHORITY,
        client_credential=CLIENT_SECRET
    )


def get_service_principal_token():
    app = init_msal_app()
    try:
        result = app.acquire_token_for_client(scopes=SCOPES_SP)
        if "access_token" in result:
            return result["access_token"]
        else:
            print(f"Service principal token acquisition failed: {result.get('error_description', 'Unknown error')}")
            return None
    except Exception as e:
        print(f"Service principal token acquisition error: {e}")
        return None


# ----------------------------------------------------------------------
# 3. Data via Power BI XMLA Endpoint - FETCH ONLY
# ----------------------------------------------------------------------
def get_raw_powerbi_data(access_token, summarize_by, start_date=None, end_date=None):
    conn = None
    reader = None
    try:
        encoded_token = quote_plus(access_token)
        conn_string = (
            f"Provider=MSOLAP;Data Source={XMLA_ENDPOINT};"
            f"Initial Catalog={DATASET_NAME};"
            f"Password={encoded_token};"
            f"Connect Timeout=30;"
        )
        conn = AdomdConnection(conn_string)
        conn.Open()

        dax_column_name = DYNAMIC_COLUMNS.get(summarize_by)
        if not dax_column_name:
            print(f"Error: No mapping found for column '{summarize_by}' in DYNAMIC_COLUMNS.")
            return pd.DataFrame()

        dynamic_column_dax = f"'P&L_Combined'[{dax_column_name}]"

        # Correct DAX query to filter the rows directly.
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
                {dynamic_column_dax},
                DateFilter,
                "Amount in USD", SUM('P&L_Combined'[Amount in USD])
            )
            """

        cmd = AdomdCommand(dax_query, conn)
        reader = cmd.ExecuteReader()

        clean_columns = ['Month', 'Group1', dax_column_name, 'Amount in USD']

        data = []
        while reader.Read():
            row = []
            for i in range(reader.FieldCount):
                value = reader.GetValue(i)
                if isinstance(value, DotNetDateTime):
                    value = datetime(value.Year, value.Month, value.Day,
                                     value.Hour, value.Minute, value.Second,
                                     value.Millisecond * 1000)
                row.append(value)
            data.append(row)

        df_raw = pd.DataFrame(data, columns=clean_columns)

        if 'Month' in df_raw.columns:
            df_raw['Month'] = pd.to_datetime(df_raw['Month'])

        return df_raw

    except Exception as e:
        print(f"XMLA connection or data fetching error: {e}")
        return pd.DataFrame()
    finally:
        if reader:
            reader.Close()
        if conn:
            conn.Close()
            conn.Dispose()


# ----------------------------------------------------------------------
# 4. Calculation Function
# ----------------------------------------------------------------------
def calculate_cm_percentage(df_raw, summarize_by, cm_threshold):
    if df_raw.empty:
        return pd.DataFrame()

    df1_revenue = df_raw[df_raw['Group1'].isin(REVENUE_GROUP1)].copy()
    df_column_name = DYNAMIC_COLUMNS.get(summarize_by)

    if not df_column_name or df_column_name not in df_raw.columns:
        return pd.DataFrame()

    df2_revenue_agg = df1_revenue.groupby(['Month', df_column_name]).agg(
        Revenue=('Amount in USD', 'sum')
    ).reset_index()

    df3_cost = df_raw[df_raw['Group1'].isin(COST_GROUP1)].copy()
    df4_cost_agg = df3_cost.groupby(['Month', df_column_name]).agg(
        Cost=('Amount in USD', 'sum')
    ).reset_index()

    final_df = pd.merge(df2_revenue_agg, df4_cost_agg,
                        on=['Month', df_column_name], how='inner')
    final_df['CM%'] = ((final_df['Revenue'] - final_df['Cost']) / final_df['Revenue']) * 100

    # Apply the CM% threshold filter on the final dataframe
    final_df = final_df[final_df['CM%'] < cm_threshold]

    final_df = final_df[['Month', df_column_name, 'Revenue', 'Cost', 'CM%']]
    return final_df


# ----------------------------------------------------------------------
# 5. Main function to be called by app.py
# ----------------------------------------------------------------------
def get_result(user_query, start_date=None, end_date=None) -> pd.DataFrame or str:
    try:
        if isinstance(user_query, dict):
            input_string = user_query.get("question", "")
        else:
            input_string = user_query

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

        sp_access_token = get_service_principal_token()
        if not sp_access_token:
            return "Could not obtain Service Principal token. Please check your credentials and network connection."

        # Pass start_date and end_date to the data fetching function
        raw_df = get_raw_powerbi_data(sp_access_token, summarize_by, start_date, end_date)
        if raw_df.empty:
            return "No data retrieved from the Power BI dataset. Please check the dataset name and XMLA endpoint."

        # --- CORRECT DEBUGGING LINE ---
        print("-" * 50)
        print("Debugging: Raw DataFrame from Power BI")
        print(f"Number of rows: {len(raw_df)}")
        if 'Month' in raw_df.columns:
            print(
                f"Date range: {raw_df['Month'].min().strftime('%Y-%m-%d')} to {raw_df['Month'].max().strftime('%Y-%m-%d')}")
        print("-" * 50)
        # -------------------------------

        # The calculation function no longer needs date parameters as filtering is done in the DAX query
        summarized_df = calculate_cm_percentage(raw_df, summarize_by, cm_threshold)

        if summarized_df.empty:
            return "No data was found that matched the specified criteria."
        else:
            return summarized_df

    except Exception as e:
        return f"An unexpected error occurred: {e}"
