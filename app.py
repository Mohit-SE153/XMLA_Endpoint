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
</style>
""", unsafe_allow_html=True)

def parse_money(value):
    if isinstance(value, str):
        return float(value.replace('$', '').replace(',', '').strip())
    elif pd.notnull(value):
        return float(value)
    return 0.0

top_n_map = {
    "By Client": 5,
    "By Segment": 3,
    "By BU": 5,
    "By DU": 5
}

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

    with st.form('query_form'):
        query = st.text_input('Enter your question', value='Show clients with CM less than 20% in last 3 months')
        submitted = st.form_submit_button('Get Answer')

    if submitted:
        st.session_state['error_message'] = None
        st.session_state['tab_dataframes'] = {}
        st.session_state['tab_charts'] = {}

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

        # Tabs expected
        tab_keys = ['By Client', 'By Segment', 'By BU', 'By DU']

        for key in tab_keys:
            summarize_by = key.split("By ")[1]  # e.g. Client, Segment, BU, DU
            result = get_result(query, start_date, end_date, summarize_by)
            if isinstance(result, dict):
                tab_data[key] = result.get('dataframe', pd.DataFrame())
                tab_charts[key] = result.get('bar_chart', result.get('bar_chart_data', pd.DataFrame()))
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
            st.write(f"Applied time range: {st.session_state['start_date'].strftime('%d-%b-%Y')} → {st.session_state['end_date'].strftime('%d-%b-%Y')}")

        tabs = st.tabs(list(st.session_state['tab_dataframes'].keys()))
        for tab, key in zip(tabs, st.session_state['tab_dataframes'].keys()):
            with tab:
                df = st.session_state['tab_dataframes'][key]

                if df.empty:
                    st.info(f"No data to display for {key}")
                    continue

                total_revenue = sum(parse_money(val) for val in df['REVENUE'])
                total_cost = sum(parse_money(val) for val in df['COST'])
                net_margin = (total_revenue - total_cost) / total_revenue if total_revenue else 0.0

                chart = st.session_state['tab_charts'].get(key)
                unfiltered_revenue = sum(chart['Revenue']) if chart is not None and not chart.empty else 0.0

                c1, c2, c3, c4 = st.columns(4)
                c1.metric("Total Revenue (Filtered)", f"${total_revenue:,.2f}")
                c2.metric("Total Cost (Filtered)", f"${total_cost:,.2f}")
                c3.metric("Net Margin %", f"{net_margin*100:.2f}%")
                c4.metric("Total Revenue for Time Frame (Unfiltered)", f"${unfiltered_revenue:,.2f}")

                st.markdown("<br>", unsafe_allow_html=True)
                st.markdown("---")
                st.markdown("## Insights")

                # Determine grouping column dynamically
                known_cols = {"MONTH", "REVENUE", "COST", "CM%"}
                dimension_cols = [c for c in df.columns if c.upper() not in known_cols]
                group_col = dimension_cols[0] if dimension_cols else None

                top_n_map = {
                    "By Client": 5,
                    "By Segment": 3,
                    "By BU": 5,
                    "By DU": 5
                }
                top_n = top_n_map.get(key, 5)

                if group_col and group_col in df.columns:
                    top_revenue = (
                        df.groupby(group_col)['REVENUE']
                        .apply(lambda s: s.map(parse_money).sum())
                        .sort_values(ascending=False)
                        .head(top_n)
                    )
                    st.markdown(f"#### Top {top_n} {group_col.replace('_', ' ')}s by Revenue")
                    for i, (name, rev) in enumerate(top_revenue.items(), 1):
                        st.write(f"{i}. {name}: ${rev:,.2f}")
                else:
                    st.info("No group column found for insights.")

                # Additional Insight: % change in Revenue and Cost from previous to last month
                if chart is not None and not chart.empty:
                    cdf = chart.copy()
                    cdf = cdf.sort_values('Month')
                    rev_values = cdf['Revenue'].values
                    cost_values = cdf['Cost'].values

                    if len(rev_values) >= 2 and rev_values[-2] != 0:
                        rev_change = ((rev_values[-1] - rev_values[-2]) / rev_values[-2]) * 100
                    else:
                        rev_change = 0.0

                    if len(cost_values) >= 2 and cost_values[-2] != 0:
                        cost_change = ((cost_values[-1] - cost_values[-2]) / cost_values[-2]) * 100
                    else:
                        cost_change = 0.0

                    rev_change_str = f"+{rev_change:.2f}%" if rev_change >= 0 else f"{rev_change:.2f}%"
                    cost_change_str = f"+{cost_change:.2f}%" if cost_change >= 0 else f"{cost_change:.2f}%"

                    st.markdown("### Monthly Changes")
                    st.write(f"**Revenue Change (last two months):** {rev_change_str}")
                    st.write(f"**Cost Change (last two months):** {cost_change_str}")

                st.markdown("<br>", unsafe_allow_html=True)
                st.dataframe(df, use_container_width=True)

                st.markdown("<br>", unsafe_allow_html=True)
                st.markdown("### Revenue and Cost vs Margin % (last 6 months)")

                if chart is not None and not chart.empty:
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
                            showgrid=False),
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
