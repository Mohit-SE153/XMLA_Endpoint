import streamlit as st
import pandas as pd
import re
from datetime import datetime
import os
import sys
from dotenv import load_dotenv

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


def main():
    st.title("Question Answering System")

    if 'results' not in st.session_state:
        st.session_state['results'] = None
    if 'error_message' not in st.session_state:
        st.session_state['error_message'] = None
    if 'show_results' not in st.session_state:
        st.session_state['show_results'] = False

    with st.form('query_form'):
        query = st.text_input('Enter your question', value='Show clients with CM less than 20% in last 3 months')
        submitted = st.form_submit_button('Get Answer')

    if submitted:
        st.session_state['error_message'] = None
        st.session_state['show_results'] = False
        st.session_state['results'] = None

        module_name = get_matching_file(query)
        if not module_name:
            st.session_state['error_message'] = 'Unable to process your question.'
        else:
            try:
                # The corrected line: it now looks for 'render_ui' instead of 'render'
                module = __import__(module_name, fromlist=['render_ui'])
                render_ui = getattr(module, 'render_ui')
                st.session_state['results'] = {
                    'query': query,
                    'module_renderer': render_ui,
                }
                st.session_state['show_results'] = True
            except Exception as e:
                st.session_state['error_message'] = f'Error loading module: {e}'

    # Check if a query has been submitted and a module is ready to render
    if st.session_state.get('show_results', False) and st.session_state['results']:
        query = st.session_state['results']['query']
        module_renderer = st.session_state['results']['module_renderer']

        # Call the rendering function from the loaded module
        module_renderer(query)

    if st.session_state['error_message']:
        st.error(st.session_state['error_message'])


if __name__ == '__main__':
    main()
