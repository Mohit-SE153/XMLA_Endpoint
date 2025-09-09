import streamlit as st
import pandas as pd
import numpy as np
import re
from datetime import datetime
from plotly import graph_objs as go
from dotenv import load_dotenv
import os
import sys

load_dotenv(os.path.join(os.path.dirname(__file__), '.env'))

from utils import date_parser
from semantic_matcher import get_matching_file

try:
    sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
except Exception as e:
    st.error(f"Error appending sys.path: {e}")

st.set_page_config(page_title="Question Answering System", layout="wide")

st.markdown("""
<style>
    .reportview-container { background-color: #121212; color: #ddd; }
    .main { padding: 2rem; }
    .stTextInput > div > div > input { background-color: #1e1e1e; color: #ddd; border-radius: 8px; border: 1px solid #444; }
    .stButton > button { background-color: #3b3b3b; color: #ddd; border-radius: 8px; border: 1px solid #555; }
    h1, h2, h3 { color: #fff; }

    /* Increase font size of tab labels */
    .stTabs [data-baseweb="tab-list"] button [data-testid="stMarkdownContainer"] p {
        font-size: 1rem;
        font-weight: bold;
    }

    /* Reduce margin below KPIs */
    .stMarkdown h2 {
        margin-top: 0.5rem;
    }
</style>
""", unsafe_allow_html=True)

def parse_money(value):
    if isinstance(value, str):
        return float(value.replace('$', '').replace(',', '').strip())
    elif pd.notnull(value):
        return float(value)
    return 0.0

def main():
    st.title("Question Answering System")

    if 'filters' not in st.session_state:
        st.session_state['filters'] = {"summarized_by": "N/A", "cm_threshold": "N/A", "time_frame": "N/A"}
    if 'error_message' not in st.session_state:
        st.session_state['error_message'] = None
    if 'tab_dataframes' not in st.session_state:
        st.session_state['tab_dataframes'] = {}
    if 'tab_charts' not in st.session_state:
        st.session_state['tab_charts'] = {}
    if 'show_results' not in st.session_state:
        st.session_state['show_results'] = False
    if 'start_date' not in st.session_state:
        st.session_state['start_date'] = None
    if 'end_date' not in st.session_state:
        st.session_state['end_date'] = None
    if 'cm_threshold' not in st.session_state:
        st.session_state['cm_threshold'] = None

    with st.form('query_form'):
        query = st.text_input('Enter your question', value='Show clients with CM less than 20% in last 3 months')
        submitted = st.form_submit_button('Get Answer')

    if submitted:
        st.session_state['error_message'] = None
        st.session_state['tab_dataframes'] = {}
        st.session_state['tab_charts'] = {}

        # Extract CM% threshold from query
        cm_threshold = None
        match = re.search(r'(\d+)%', query.lower())
        if match:
            cm_threshold = int(match.group(1))
        st.session_state['cm_threshold'] = cm_threshold

        module_name = get_matching_file(query)
        if not module_name:
            st.error('Unable to process your question.')
            return

        try:
            module = __import__(module_name, fromlist=['get_result'])
            get_result = getattr(module, 'get_result')
        except Exception as e:
            st.error(f'Error loading module: {e}')
            return

        start_date, end_date = date_parser.parse_date_filter(query)

        tab_data = {}
        tab_charts = {}

        for label, dim in [('By Client', 'Client'), ('By Segment', 'Segment'), ('By BU', 'BU'), ('By DU', 'DU')]:
            result = get_result(query, start_date, end_date, dim)
            if isinstance(result, dict):
                tab_data[label] = result.get('dataframe', pd.DataFrame())
                tab_charts[label] = result.get('bar_chart_data', pd.DataFrame())
            else:
                st.error(result)
                return

        st.session_state['tab_dataframes'] = tab_data
        st.session_state['tab_charts'] = tab_charts
        st.session_state['start_date'] = start_date
        st.session_state['end_date'] = end_date
        st.session_state['show_results'] = True

    if st.session_state.get('show_results', False):
        if st.session_state['start_date'] and st.session_state['end_date']:
            st.write(
                f'Applied time range: {st.session_state["start_date"].strftime("%d-%b-%Y")} → {st.session_state["end_date"].strftime("%d-%b-%Y")}')

        tabs = st.tabs(list(st.session_state['tab_dataframes'].keys()))
        for tab, key in zip(tabs, st.session_state['tab_dataframes'].keys()):
            with tab:
                df = st.session_state['tab_dataframes'][key]

                if df.empty:
                    st.info(f'No data for {key}')
                    continue

                total_revenue = sum(parse_money(val) for val in df['REVENUE'])
                total_cost = sum(parse_money(val) for val in df['COST'])
                net_margin = (total_revenue - total_cost) / total_revenue if total_revenue else 0.0

                chart_data = st.session_state['tab_charts'].get(key)
                # Correctly calculate unfiltered revenue from the chart data for the time frame
                unfiltered_revenue = sum(
                    chart_data['Revenue']) if chart_data is not None and not chart_data.empty else 0.0

                c1, c2, c3, c4 = st.columns(4)
                c1.metric('Total Revenue (Filtered)', f'${total_revenue:,.2f}')
                c2.metric('Total Cost (Filtered)', f'${total_cost:,.2f}')
                c3.metric('Net Margin %', f'{net_margin * 100:.2f}%')
                c4.metric('Total Revenue for Time Frame (Unfiltered)', f'${unfiltered_revenue:,.2f}')

                st.markdown('<br>', unsafe_allow_html=True)
                st.markdown('---')
                st.markdown('## Insights')

                # Get the name of the dimension column
                dimension_column = df.columns[1]
                dimension_label = key.replace("By ", "")

                # Sort the dataframe by revenue to get the top entries
                df['REVENUE_TEMP'] = df['REVENUE'].apply(parse_money)
                df_sorted = df.sort_values(by='REVENUE_TEMP', ascending=False)
                df.drop(columns=['REVENUE_TEMP'], inplace=True)

                # --- NEW INSIGHTS ---
                # Fix: Use the `df` DataFrame for these calculations
                total_count = df[dimension_column].nunique()
                below_threshold_count = 0
                below_threshold_percentage = 0.0

                if st.session_state['cm_threshold'] is not None and not df.empty:
                    df['CM_Percent'] = (df['REVENUE'].apply(parse_money) - df['COST'].apply(parse_money)) / df[
                        'REVENUE'].apply(parse_money) * 100

                    below_threshold_df = df[df['CM_Percent'] < st.session_state['cm_threshold']]
                    below_threshold_count = below_threshold_df[dimension_column].nunique()

                    if total_count > 0:
                        below_threshold_percentage = (below_threshold_count / total_count) * 100

                st.markdown("### Additional Insights")
                c5, c6, c7 = st.columns(3)
                c5.metric(f"Total No of {dimension_label}s", total_count)
                c6.metric(f"No of {dimension_label}s Below CM%", below_threshold_count)
                c7.metric(f"% of {dimension_label}s Below CM%", f"{below_threshold_percentage:.2f}%")
                st.markdown('<br>', unsafe_allow_html=True)
                # --- END OF NEW INSIGHTS ---

                # Get top entries and dynamically determine the count
                if key == 'By Client':
                    top_n = min(5, len(df_sorted))
                elif key == 'By Segment':
                    top_n = min(3, len(df_sorted))
                else:  # BU and DU
                    top_n = min(5, len(df_sorted))

                top_items = df_sorted.head(top_n)

                if not top_items.empty:
                    st.write(f'The top {top_n} {key.replace("By ", "")}s by revenue are:')
                    for index, row in top_items.iterrows():
                        # Get the month from the first column if it exists and is a datetime object
                        month_info = ""
                        if 'Month' in df.columns:
                            try:
                                month_value = row['Month']
                                if isinstance(month_value, datetime):
                                    month_info = f' (as of {month_value.strftime("%B %Y")})'
                            except (ValueError, KeyError):
                                pass

                        st.write(f'**{row[dimension_column]}**: ${parse_money(row["REVENUE"]):,.2f}{month_info}')
                else:
                    st.write(f"No top {top_n} {key.replace('By ', '')}s to display.")

                # --- MAY TO JUNE % CHANGE INSIGHT ---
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
                # --- END MAY TO JUNE CHANGE INSIGHT ---

                st.markdown('<br>', unsafe_allow_html=True)
                st.dataframe(df, use_container_width=True)

                st.markdown('<br>', unsafe_allow_html=True)
                st.markdown('### Revenue and Cost vs Margin % (last 6 months)')

                chart = st.session_state['tab_charts'].get(key)
                if chart is not None and not chart.empty:
                    cdf = chart.copy()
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

        if st.session_state['error_message']:
            st.error(st.session_state['error_message'])


if __name__ == '__main__':
    main()
