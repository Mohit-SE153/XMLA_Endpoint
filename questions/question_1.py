import os
import re
import numpy as np
import pandas as pd
import requests
import msal
from datetime import datetime, timedelta
from dotenv import load_dotenv
import streamlit as st
from plotly import graph_objs as go
import sys

# Load environment variables from the .env file
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

# Add project root to sys.path to enable imports from utils
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from utils import date_parser

# --- Configuration Constants ---
TENANT_ID = os.getenv("TENANT_ID")
CLIENT_ID = os.getenv("CLIENT_ID")
CLIENT_SECRET = os.getenv("CLIENT_SECRET")
WORKSPACE_ID = os.getenv("WORKSPACE_ID")
DATASET_ID = os.getenv("DATASET_ID")

if not all([TENANT_ID, CLIENT_ID, CLIENT_SECRET, WORKSPACE_ID, DATASET_ID]):
    raise ValueError("Missing required environment variables in .env")

AUTHORITY = f"https://login.microsoftonline.com/{TENANT_ID}"
SCOPE = ["https://analysis.windows.net/powerbi/api/.default"]

DYNAMIC_COLUMNS = {
    "Client": "FinalCustomerName",
    "Segment": "Segment",
    "BU": "Exec DG",
    "DU": "Exec DU",
}

REVENUE_GROUP1 = [x.upper() for x in ["ONSITE", "OFFSHORE", "INDIRECT REVENUE"]]
COST_GROUP1 = [x.upper() for x in [
    "Direct Expense", "OWN OVERHEADS", "Indirect Expense",
    "Project Level Depreciation", "Direct Expense - DU Seat Allocation",
    "Direct Expense - DU Pool Allocation", "Establishment Expenses",
]]

_sp_token_cache = {"token": None, "expires_on": 0}


# --- Core Logic for Data Fetching and Processing ---

def init_msal_app():
    return msal.ConfidentialClientApplication(
        CLIENT_ID, authority=AUTHORITY, client_credential=CLIENT_SECRET
    )


def get_service_principal_token():
    global _sp_token_cache
    now = int(datetime.utcnow().timestamp())
    if _sp_token_cache["token"] and _sp_token_cache["expires_on"] > now:
        return _sp_token_cache["token"]
    app = init_msal_app()
    result = app.acquire_token_for_client(scopes=SCOPE)
    if "access_token" in result:
        _sp_token_cache["token"] = result["access_token"]
        _sp_token_cache["expires_on"] = int(result.get("expires_on", 0))
        return result["access_token"]
    else:
        raise Exception(f"Token acquisition failed: {result}")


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


def clean_column_names(columns):
    cleaned = []
    for c in columns:
        c = c.replace("P&L_Combined[", "").replace("]", "")
        c = c.lstrip("[")
        cleaned.append(c.upper().strip())
    return cleaned


def process_raw_data(df_raw, group_by_column):
    if df_raw.empty:
        return pd.DataFrame()

    df_processed = df_raw.copy()
    df_processed.columns = clean_column_names(df_processed.columns)

    if "MONTH" in df_processed.columns and pd.api.types.is_numeric_dtype(df_processed["MONTH"]):
        df_processed["MONTH"] = pd.to_datetime(
            df_processed["MONTH"], unit="ms", errors="coerce"
        )

    if "GROUP1" in df_processed.columns:
        df_processed["GROUP1"] = df_processed["GROUP1"].str.upper().str.strip()

    df1 = df_processed[df_processed["GROUP1"].isin(REVENUE_GROUP1)].copy()

    if "AMOUNT IN USD" not in df1.columns:
        raise KeyError("'Amount in USD' column missing in the data.")

    df_revenue = df1.groupby(group_by_column).agg({"AMOUNT IN USD": "sum"}).rename(
        columns={"AMOUNT IN USD": "REVENUE"}
    )
    df_revenue = df_revenue.reset_index()

    df2 = df_processed[df_processed["GROUP1"].isin(COST_GROUP1)].copy()

    df_cost = (
        df2.groupby(group_by_column)
        .agg({"AMOUNT IN USD": "sum"})
        .rename(columns={"AMOUNT IN USD": "COST"})
        .reset_index()
    )

    final = pd.merge(df_revenue, df_cost, on=group_by_column, how="outer")

    if "MONTH" in final.columns:
        final["MONTH"] = pd.to_datetime(final["MONTH"], errors="coerce")

    final[["REVENUE", "COST"]] = final[["REVENUE", "COST"]].fillna(0)

    final["CM%"] = np.where(
        final["REVENUE"] != 0, ((final["REVENUE"] - final["COST"]) / final["REVENUE"]) * 100, 0
    )

    if "MONTH" in final.columns:
        final["MONTH"] = final["MONTH"].dt.strftime("%b-%Y")

    final["REVENUE"] = final["REVENUE"].round(2).apply(lambda x: f"${x:,.2f}")
    final["COST"] = final["COST"].round(2).apply(lambda x: f"${x:,.2f}")
    final["CM%"] = final["CM%"].round(2).apply(lambda x: f"{x:.2f}%")

    return final


def get_last_6_months_labels():
    today = datetime.now()
    months = []
    for i in range(6):
        month_dt = (today.replace(day=1) - pd.DateOffset(months=i)).to_pydatetime()
        months.append(month_dt.strftime("%b-%Y"))
    return months[::-1]


def get_bar_chart_last_6_months():
    last_6_months = get_last_6_months_labels()
    start_date = (datetime.now().replace(day=1) - pd.DateOffset(months=5)).to_pydatetime()
    end_date = datetime.now()

    dax = f"""
    EVALUATE
    VAR DateFilter =
        FILTER(
            'P&L_Combined',
            'P&L_Combined'[Month] >= DATE({start_date.year},{start_date.month},{start_date.day}) &&
            'P&L_Combined'[Month] <= DATE({end_date.year},{end_date.month},{end_date.day})
        )
    RETURN
    SUMMARIZECOLUMNS(
        'P&L_Combined'[Month],
        'P&L_Combined'[Group1],
        DateFilter,
        "Amount in USD", SUM('P&L_Combined'[Amount in USD])
    )
    """
    cols, rows = run_dax_query(dax)
    if not rows:
        return pd.DataFrame()

    df = pd.DataFrame(rows, columns=cols)

    for col_name in df.columns:
        normalized = col_name.replace("[", "").replace("]", "").strip().upper()
        if normalized == "AMOUNT IN USD" and col_name != "Amount in USD":
            df.rename(columns={col_name: "Amount in USD"}, inplace=True)

    df.columns = clean_column_names(df.columns)

    df_processed = df.copy()
    df_processed["MONTH"] = pd.to_datetime(df_processed["MONTH"], errors="coerce").dt.strftime("%b-%Y")

    df1 = df_processed[df_processed["GROUP1"].isin(REVENUE_GROUP1)].copy()
    df_revenue = df1.groupby("MONTH").agg(REVENUE=("AMOUNT IN USD", "sum")).reset_index()

    df2 = df_processed[df_processed["GROUP1"].isin(COST_GROUP1)].copy()
    df_cost = df2.groupby("MONTH").agg(COST=("AMOUNT IN USD", "sum")).reset_index()

    final = pd.merge(df_revenue, df_cost, on="MONTH", how="outer").fillna(0)
    final = final[final["MONTH"].isin(last_6_months)]
    final = final.rename(columns={"MONTH": "Month", "REVENUE": "Revenue", "COST": "Cost"})

    final["Revenue"] = final["Revenue"].round(2)
    final["Cost"] = final["Cost"].round(2)

    return final


def get_result(user_query, start_date=None, end_date=None, summarize_by="Client"):
    if start_date is None or end_date is None:
        today = datetime.now()
        first_day_this_month = today.replace(day=1)
        end_date = first_day_this_month - timedelta(days=1)
        start_date = end_date.replace(day=1)

    thresh = 30
    lower = user_query.lower()
    match = re.search(r"cm\s*(?:less than|below|under)\s*(\d+)%", lower)
    if match:
        thresh = int(match.group(1))

    col = DYNAMIC_COLUMNS.get(summarize_by, "FINALCUSTOMERNAME")

    dax = f"""
    EVALUATE
    VAR DateFilter =
        FILTER(
            'P&L_Combined',
            'P&L_Combined'[Month] >= DATE({start_date.year},{start_date.month},{start_date.day}) &&
            'P&L_Combined'[Month] <= DATE({end_date.year},{end_date.month},{end_date.day})
        )
    RETURN
    SUMMARIZECOLUMNS(
        'P&L_Combined'[Month],
        'P&L_Combined'[Group1],
        'P&L_Combined'[{col}],
        DateFilter,
        "Amount in USD", SUM('P&L_Combined'[Amount in USD])
    )
    """

    cols, rows = run_dax_query(dax)
    if not rows:
        return {"error": "No data retrieved."}

    df = pd.DataFrame(rows, columns=cols)

    for col_name in df.columns:
        normalized = col_name.replace("[", "").replace("]", "").strip().upper()
        if normalized == "AMOUNT IN USD" and col_name != "Amount in USD":
            df.rename(columns={col_name: "Amount in USD"}, inplace=True)

    df.columns = clean_column_names(df.columns)

    full_df = process_raw_data(df, ["MONTH", col.upper()])
    filtered_df = full_df[full_df["CM%"].apply(lambda x: float(x.replace("%", ""))) < thresh]

    def parse_currency(x):
        return float(x.replace("$", "").replace(",", "")) if isinstance(x, str) else 0

    total_revenue = filtered_df["REVENUE"].map(parse_currency).sum()
    total_cost = filtered_df["COST"].map(parse_currency).sum()
    net_margin = ((total_revenue - total_cost) / total_revenue) if total_revenue else 0

    total_revenue_unfiltered = df[df["GROUP1"].isin(REVENUE_GROUP1)]["AMOUNT IN USD"].sum()

    chart_df = get_bar_chart_last_6_months()

    return {
        "dataframe": filtered_df,
        "total_revenue": total_revenue,
        "total_cost": total_cost,
        "net_margin": net_margin,
        "total_revenue_unfiltered_cm": total_revenue_unfiltered,
        "bar_chart_data": chart_df if not chart_df.empty else pd.DataFrame(),
    }


# --- Streamlit UI Rendering Logic ---

def parse_money(value):
    if isinstance(value, str):
        return float(value.replace('$', '').replace(',', '').strip())
    elif pd.notnull(value):
        return float(value)
    return 0.0


def render_ui(query):
    """
    This function renders the entire UI for a specific question.
    It should be called by the main app.py file.
    """
    start_date, end_date = date_parser.parse_date_filter(query)

    tab_dataframes = {}
    tab_charts = {}

    for label, dim in [('By Client', 'Client'), ('By Segment', 'Segment'), ('By BU', 'BU'), ('By DU', 'DU')]:
        result = get_result(query, start_date, end_date, dim)
        if isinstance(result, dict) and 'error' not in result:
            tab_dataframes[label] = result.get('dataframe', pd.DataFrame())
            tab_charts[label] = result.get('bar_chart_data', pd.DataFrame())
        else:
            st.error(result.get('error', 'An unknown error occurred.'))
            return

    if start_date and end_date:
        st.write(f'Applied time range: {start_date.strftime("%d-%b-%Y")} → {end_date.strftime("%d-%b-%Y")}')

    tabs = st.tabs(list(tab_dataframes.keys()))

    cm_threshold = None
    match = re.search(r'(\d+)%', query.lower())
    if match:
        cm_threshold = int(match.group(1))

    for tab, key in zip(tabs, tab_dataframes.keys()):
        with tab:
            df = tab_dataframes[key]

            if df.empty:
                st.info(f'No data for {key} with the specified criteria.')
                continue

            total_revenue = sum(parse_money(val) for val in df['REVENUE'])
            total_cost = sum(parse_money(val) for val in df['COST'])
            net_margin = (total_revenue - total_cost) / total_revenue if total_revenue else 0.0

            chart_data = tab_charts.get(key)
            unfiltered_revenue = sum(chart_data['Revenue']) if chart_data is not None and not chart_data.empty else 0.0

            c1, c2, c3, c4 = st.columns(4)
            c1.metric('Total Revenue (Filtered)', f'${total_revenue:,.2f}')
            c2.metric('Total Cost (Filtered)', f'${total_cost:,.2f}')
            c3.metric('Net Margin %', f'{net_margin * 100:.2f}%')
            c4.metric('Total Revenue for Time Frame (Unfiltered)', f'${unfiltered_revenue:,.2f}')

            st.markdown('<br>', unsafe_allow_html=True)
            st.markdown('---')
            st.markdown('## Insights')

            dimension_column = df.columns[1]
            dimension_label = key.replace("By ", "")

            df['REVENUE_TEMP'] = df['REVENUE'].apply(parse_money)
            df_sorted = df.sort_values(by='REVENUE_TEMP', ascending=False).copy()
            df.drop(columns=['REVENUE_TEMP'], inplace=True, errors='ignore')

            total_count = df[dimension_column].nunique()
            below_threshold_count = 0
            below_threshold_percentage = 0.0

            if cm_threshold is not None and not df.empty:
                df['CM_Percent'] = df['CM%'].str.replace('%', '').astype(float)
                below_threshold_df = df[df['CM_Percent'] < cm_threshold]
                below_threshold_count = below_threshold_df[dimension_column].nunique()

                if total_count > 0:
                    below_threshold_percentage = (below_threshold_count / total_count) * 100

            st.markdown("### Additional Insights")
            c5, c6, c7 = st.columns(3)
            c5.metric(f"Total No of {dimension_label}s", total_count)
            c6.metric(f"No of {dimension_label}s Below CM%", below_threshold_count)
            c7.metric(f"% of {dimension_label}s Below CM%", f"{below_threshold_percentage:.2f}%")
            st.markdown('<br>', unsafe_allow_html=True)

            if key == 'By Client':
                top_n = min(5, len(df_sorted))
            elif key == 'By Segment':
                top_n = min(3, len(df_sorted))
            else:
                top_n = min(5, len(df_sorted))

            top_items = df_sorted.head(top_n)

            if not top_items.empty:
                st.write(f'The top {top_n} {key.replace("By ", "")}s by revenue are:')
                for _, row in top_items.iterrows():
                    st.write(f'**{row[dimension_column]}**: {row["REVENUE"]}')
            else:
                st.write(f"No top {top_n} {key.replace('By ', '')}s to display.")

            if chart_data is not None and not chart_data.empty:
                may_june = chart_data[chart_data['Month'].isin(['May-2025', 'Jun-2025'])]
                if len(may_june) == 2:
                    may_row = may_june[may_june['Month'] == 'May-2025'].iloc[0]
                    june_row = may_june[may_june['Month'] == 'Jun-2025'].iloc[0]
                    if may_row['Revenue'] != 0:
                        rev_percent_change = ((june_row['Revenue'] - may_row['Revenue']) / may_row['Revenue']) * 100
                    else:
                        rev_percent_change = 0.0
                    if may_row['Cost'] != 0:
                        cost_percent_change = ((june_row['Cost'] - may_row['Cost']) / may_row['Cost']) * 100
                    else:
                        cost_percent_change = 0.0

                    rev_sign = '+' if rev_percent_change >= 0 else ''
                    cost_sign = '+' if cost_percent_change >= 0 else ''
                    st.markdown(f"**% Change in Revenue (May→June 2025):** {rev_sign}{rev_percent_change:.2f}%")
                    st.markdown(f"**% Change in Cost (May→June 2025):** {cost_sign}{cost_percent_change:.2f}%")
                else:
                    st.markdown('_No May 2025 or June 2025 data for change calculation._')

            st.markdown('<br>', unsafe_allow_html=True)
            st.dataframe(df, use_container_width=True)

            st.markdown('<br>', unsafe_allow_html=True)
            st.markdown('### Revenue and Cost vs Margin % (last 6 months)')

            if chart_data is not None and not chart_data.empty:
                cdf = chart_data.copy()
                cdf['Revenue_mn'] = cdf['Revenue'] / 1e6
                cdf['Cost_mn'] = cdf['Cost'] / 1e6
                cdf['MarginPercent'] = (cdf['Revenue'] - cdf['Cost']) / cdf['Revenue'] * 100

                fig = go.Figure()
                fig.add_bar(
                    x=cdf['Month'], y=cdf['Revenue_mn'],
                    name='Revenue',
                    marker_color='#90CAF9',
                    text=[f'${v:.2f} Mil' for v in cdf['Revenue_mn']],
                    textposition='outside',
                )
                fig.add_bar(
                    x=cdf['Month'], y=cdf['Cost_mn'],
                    name='Cost',
                    marker_color='#FFD59E',
                    text=[f'${v:.2f} Mil' for v in cdf['Cost_mn']],
                    textposition='outside',
                )
                fig.add_trace(go.Scatter(
                    x=cdf['Month'], y=cdf['MarginPercent'],
                    mode='lines+markers+text',
                    name='Margin %',
                    yaxis='y2',
                    line=dict(color='red', width=3),
                    marker=dict(color='red', size=8),
                    text=[f'{v:.2f}%' for v in cdf['MarginPercent']],
                    textposition='top center',
                ))
                fig.update_layout(
                    yaxis=dict(title='Revenue / Cost (Mil USD)', side='left'),
                    yaxis2=dict(
                        title='Margin %',
                        overlaying='y',
                        side='right',
                        range=[0, max(cdf['MarginPercent'].max() + 10, 40)],
                        showgrid=False
                    ),
                    barmode='group',
                    legend=dict(orientation='h', y=1.1, x=0.9, xanchor='right'),
                    margin=dict(l=50, r=50, t=50, b=50),
                    height=450,
                )
                st.plotly_chart(fig, use_container_width=True, key=f'plotly_{key}')
