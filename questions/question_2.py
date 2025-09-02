# --- questions/question_2.py ---
# This file handles the logic for C&B variation questions.
# It dynamically constructs DAX queries using time intelligence functions.

import pandas as pd
import msal
import uuid
import jwt
from datetime import datetime, timedelta
import json
import os
import sys
import platform
from pathlib import Path
import time
import requests
import urllib.parse
from urllib.parse import quote_plus
import clr
import re
from dotenv import load_dotenv

# Load environment variables from .env file in the parent directory
load_dotenv(os.path.join(os.path.dirname(__file__), '..', '.env'))

# ----------------------------------------------------------------------
# 0. DIRECTLY LOAD THE ADOMD.NET DLL using pythonnet
# ----------------------------------------------------------------------
# NOTE: This section is the same as in question_1.py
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


# ----------------------------------------------------------------------
# 2. Authentication Logic (Same as question_1.py)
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
# 3. Helper functions to extract user intent from query
# ----------------------------------------------------------------------
def extract_segment(user_query: str) -> str or None:
    """
    Extracts the segment name from the user's query.
    """
    normalized_query = user_query.lower()

    # Map query terms to actual segment names in your dataset
    segment_mapping = {
        "transportation": "Transportation",
        "technology": "Technology",
        "healthcare": "Healthcare",
        "manufacturing": "Manufacturing",
        "retail": "Retail",
        "finance": "Finance"
    }

    for term, segment_name in segment_mapping.items():
        if term in normalized_query:
            return segment_name

    return None


def extract_time_frame(user_query: str) -> str:
    """
    Extracts the time frame from the user's query (e.g., 'month' or 'quarter').
    Defaults to 'quarter' if no specific time frame is found.
    """
    lower_query = user_query.lower()
    if "month" in lower_query or "monthly" in lower_query:
        return "month"
    return "quarter"


# ----------------------------------------------------------------------
# 4. Data via Power BI XMLA Endpoint - DYNAMIC DAX QUERY
# ----------------------------------------------------------------------
def get_raw_powerbi_data(access_token, dax_query):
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

        print("Generated DAX Query:")
        print(dax_query)

        cmd = AdomdCommand(dax_query, conn)
        reader = cmd.ExecuteReader()

        # Extract column names from reader metadata
        clean_columns = [reader.GetName(i) for i in range(reader.FieldCount)]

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

        df = pd.DataFrame(data, columns=clean_columns)
        return df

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
# 5. Main function to be called by app.py
# ----------------------------------------------------------------------
def get_result(user_query) -> pd.DataFrame or str:
    try:
        sp_access_token = get_service_principal_token()
        if not sp_access_token:
            return "Could not obtain Service Principal token. Please check your credentials and network connection."

        # Get the latest date, as requested
        latest_date = datetime.now()

        print(f"Latest date: {latest_date.strftime('%Y-%m-%d')}")

        # Determine the time frame from the user's query
        time_frame = extract_time_frame(user_query)

        # ----------------------------------------------------------------
        # A. Calculate Previous and Current Period Dates based on time frame
        # ----------------------------------------------------------------
        if time_frame == "month":
            # Previous month
            first_day_current_month = latest_date.replace(day=1)
            first_day_prev_month = first_day_current_month - timedelta(days=1)
            prev_period_start = first_day_prev_month.replace(day=1)
            prev_period_end = first_day_current_month - timedelta(days=1)
            prev_query_title = "Previous Month C&B"

            # Current month
            current_period_start = latest_date.replace(day=1)
            current_period_end = latest_date
            current_query_title = "Current Month C&B"

            print(
                f"Previous Month Dates: {prev_period_start.strftime('%Y-%m-%d')} to {prev_period_end.strftime('%Y-%m-%d')}")
            print(
                f"Current Month Dates: {current_period_start.strftime('%Y-%m-%d')} to {current_period_end.strftime('%Y-%m-%d')}")

        else:  # Default to quarter
            # Previous quarter
            latest_quarter = (latest_date.month - 1) // 3 + 1
            latest_year = latest_date.year
            if latest_quarter == 1:
                prev_quarter = 4
                prev_year = latest_year - 1
            else:
                prev_quarter = latest_quarter - 1
                prev_year = latest_year

            if prev_quarter == 1:
                start_month = 1; end_month = 3
            elif prev_quarter == 2:
                start_month = 4; end_month = 6
            elif prev_quarter == 3:
                start_month = 7; end_month = 9
            else:
                start_month = 10; end_month = 12

            prev_period_start = datetime(prev_year, start_month, 1)
            if end_month == 2:
                prev_period_end = datetime(prev_year, end_month, 28) if prev_year % 4 != 0 or (
                        prev_year % 100 == 0 and prev_year % 400 != 0) else datetime(prev_year, end_month, 29)
            elif end_month in [4, 6, 9, 11]:
                prev_period_end = datetime(prev_year, end_month, 30)
            else:
                prev_period_end = datetime(prev_year, end_month, 31)
            prev_query_title = "Previous Quarter C&B"

            # Current quarter
            current_quarter = (latest_date.month - 1) // 3 + 1
            current_year = latest_date.year
            if current_quarter == 1:
                start_month = 1; end_month = 3
            elif current_quarter == 2:
                start_month = 4; end_month = 6
            elif current_quarter == 3:
                start_month = 7; end_month = 9
            else:
                start_month = 10; end_month = 12

            current_period_start = datetime(current_year, start_month, 1)
            current_period_end = latest_date
            current_query_title = "Current Quarter C&B"

            print(
                f"Previous Quarter Dates: {prev_period_start.strftime('%Y-%m-%d')} to {prev_period_end.strftime('%Y-%m-%d')}")
            print(
                f"Current Quarter Dates: {current_period_start.strftime('%Y-%m-%d')} to {current_period_end.strftime('%Y-%m-%d')}")

        lower_query = user_query.lower()
        segment = extract_segment(lower_query)

        # ----------------------------------------------------------------
        # B. Construct and Execute DAX Query for Previous Period
        # ----------------------------------------------------------------
        prev_dax_query = f"""
        EVALUATE
            SUMMARIZECOLUMNS(
                'P&L_Combined'[Segment],
                "{prev_query_title}", COALESCE(
                    CALCULATE(
                        SUM('P&L_Combined'[Amount in USD]),
                        'P&L_Combined'[Group Description] IN {{"C&B Cost Onsite", "C&B Cost Offshore"}},
                        DATESBETWEEN(
                            'P&L_Combined'[Month],
                            DATE({prev_period_start.year}, {prev_period_start.month}, {prev_period_start.day}),
                            DATE({prev_period_end.year}, {prev_period_end.month}, {prev_period_end.day})
                        )
                    )
                , "NA")
            )
        """
        df_previous_period = get_raw_powerbi_data(sp_access_token, prev_dax_query)

        # ----------------------------------------------------------------
        # C. Construct and Execute DAX Query for Current Period
        # ----------------------------------------------------------------
        current_dax_query = f"""
        EVALUATE
            SUMMARIZECOLUMNS(
                'P&L_Combined'[Segment],
                "{current_query_title}", COALESCE(
                    CALCULATE(
                        SUM('P&L_Combined'[Amount in USD]),
                        'P&L_Combined'[Group Description] IN {{"C&B Cost Onsite", "C&B Cost Offshore"}},
                        DATESBETWEEN(
                            'P&L_Combined'[Month],
                            DATE({current_period_start.year}, {current_period_start.month}, {current_period_start.day}),
                            DATE({current_period_end.year}, {current_period_end.month}, {current_period_end.day})
                        )
                    )
                , "NA")
            )
        """
        df_current_period = get_raw_powerbi_data(sp_access_token, current_dax_query)

        # ----------------------------------------------------------------
        # D. Format and Return Results
        # ----------------------------------------------------------------
        def format_dataframe(df):
            for col in df.columns:
                if 'C&B' in col and 'Variance %' not in col:
                    df[col] = df[col].apply(
                        lambda x: f"${x:,.2f}" if isinstance(x, (int, float))
                        else x
                    )
                elif 'Variance %' in col:
                    df[col] = df[col].apply(
                        lambda x: f"{x:.2f}%" if isinstance(x, (int, float))
                        else x
                    )
            return df

        df_previous_period = format_dataframe(df_previous_period)
        df_current_period = format_dataframe(df_current_period)

        if df_previous_period.empty and df_current_period.empty:
            return "No C&B data found for the requested time frame. Please check if C&B costs exist."

        # Return both dataframes in a dictionary
        return {
            prev_query_title: df_previous_period,
            current_query_title: df_current_period
        }

    except Exception as e:
        return f"An unexpected error occurred: {e}"
