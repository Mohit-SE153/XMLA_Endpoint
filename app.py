# app.py
# Streamlit front-end that connects with question handlers and utils

import streamlit as st
import pandas as pd
import sys
import os
import re
from dotenv import load_dotenv

# Ensure environment variables load from project root
load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))

# Import date parser and the semantic matcher
from utils.date_parser import parse_date_filter
from semantic_matcher import get_matching_file

# Ensure questions package is importable
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), ".")))

# Streamlit page setup
st.set_page_config(
    page_title="Question Answering System",
    layout="wide",
)

# Custom CSS for dark theme UI
st.markdown("""
<style>
    .reportview-container { background: #1e1e1e; color: #ddd; }
    .main .block-container { padding: 2rem; }
    .stTextInput>div>div>input {
        background-color: #2b2b2b; color: #ddd; border-radius: 8px; border: 1px solid #444;
    }
    .stButton>button {
        background-color: #3b3b3b; color: #ddd; border-radius: 8px; border: 1px solid #555;
    }
    h1, h2 { color: #fff; }
    .applied-filters {
        padding: 15px; background-color: #2b2b2b; border-radius: 8px;
        border: 1px solid #444; margin-top: 20px;
    }
    .applied-filters h3 { color: #fff; }
</style>
""", unsafe_allow_html=True)


def main():
    """Main function to run the Streamlit app."""
    st.title("Question Answering System")

    # Initialize session state
    if "filters" not in st.session_state:
        st.session_state["filters"] = {
            "summarized_by": "N/A",
            "cm_threshold": "N/A",
            "time_frame": "N/A",
        }
    if "error_message" not in st.session_state:
        st.session_state["error_message"] = None
    if "dataframe" not in st.session_state:
        st.session_state["dataframe"] = None
    if "show_results" not in st.session_state:
        st.session_state["show_results"] = False
    if "dataframes_dict" not in st.session_state:
        st.session_state["dataframes_dict"] = None

    # User input form
    with st.form(key="my_form"):
        user_question = st.text_input(
            "Please enter your question:",
            value="Show segments which have cm less than 20% in the last month",
            placeholder="e.g., Show clients with CM less than 30% in the last 3 months",
        )
        submit_button = st.form_submit_button(label="Get Answer")

    if submit_button:
        # Reset state
        st.session_state["show_results"] = False
        st.session_state["dataframe"] = None
        st.session_state["dataframes_dict"] = None
        st.session_state["error_message"] = None

        # Determine matching module
        module_name = get_matching_file(user_question)

        if not module_name:
            st.session_state["error_message"] = "Sorry, I can't process that question."
        else:
            with st.spinner("Processing your request..."):
                try:
                    question_module = __import__(module_name, fromlist=["get_result"])
                    get_result_func = getattr(question_module, "get_result")
                except ImportError as e:
                    st.session_state["error_message"] = f"Failed to load module: {e}"
                    get_result_func = None

                if get_result_func:
                    if module_name == "questions.question_1":
                        start_date, end_date = parse_date_filter(user_question)
                        result = get_result_func(user_question, start_date=start_date, end_date=end_date)
                        # Detect summarization column
                        lower_query = user_question.lower()
                        summarized_by = "Client"
                        try:
                            from questions.question_1 import DYNAMIC_COLUMNS
                            for key in DYNAMIC_COLUMNS.keys():
                                if key.lower() in lower_query or key.lower().replace("_", "") in lower_query:
                                    summarized_by = key
                                    break
                        except ImportError:
                            pass
                        # Detect CM threshold
                        cm_threshold = "N/A"
                        match = re.search(r"cm\s*(?:less than|below|under)\s*(\d+)%", lower_query)
                        if match:
                            cm_threshold = f"less than {match.group(1)}%"
                        # Detect timeframe
                        time_frame = "All Time"
                        if start_date and end_date:
                            time_frame = f"{start_date.strftime('%d-%b-%Y')} → {end_date.strftime('%d-%b-%Y')}"
                        st.session_state["filters"] = {
                            "summarized_by": summarized_by,
                            "cm_threshold": cm_threshold,
                            "time_frame": time_frame,
                        }
                        if isinstance(result, pd.DataFrame):
                            st.session_state["dataframe"] = result
                        elif isinstance(result, dict):
                            st.session_state["dataframes_dict"] = result
                        else:
                            st.session_state["error_message"] = result
                    elif module_name == "questions.question_2":
                        result = get_result_func(user_question)
                        lower_query = user_question.lower()
                        time_frame_q2 = (
                            "Quarterly"
                            if "quarter" in lower_query
                            else ("Monthly" if "month" in lower_query else "N/A")
                        )
                        st.session_state["filters"] = {
                            "summarized_by": "N/A",
                            "cm_threshold": "N/A",
                            "time_frame": time_frame_q2,
                        }

                        if isinstance(result, pd.DataFrame):
                            st.session_state["dataframe"] = result
                        elif isinstance(result, dict):
                            st.session_state["dataframes_dict"] = result
                        else:
                            st.session_state["error_message"] = result
                    else:
                        result = get_result_func(user_question)
                        st.session_state["filters"] = {
                            "summarized_by": "N/A",
                            "cm_threshold": "N/A",
                            "time_frame": "N/A",
                        }
                        if isinstance(result, pd.DataFrame):
                            st.session_state["dataframe"] = result
                        elif isinstance(result, dict):
                            st.session_state["dataframes_dict"] = result
                        else:
                            st.session_state["error_message"] = result

        st.session_state["show_results"] = True

    # Display results
    if st.session_state["show_results"]:
        st.markdown("---")
        st.header("Applied Filters:")
        st.markdown(f"""
        <div class="applied-filters">
            <ul>
                <li><b>Summarized by:</b> {st.session_state['filters']['summarized_by']}</li>
                <li><b>CM% Threshold:</b> {st.session_state['filters']['cm_threshold']}</li>
                <li><b>Time Frame:</b> {st.session_state['filters']['time_frame']}</li>
            </ul>
        </div>
        """, unsafe_allow_html=True)
        st.markdown("---")

        if st.session_state["error_message"]:
            st.error(st.session_state["error_message"])
        elif st.session_state["dataframe"] is not None and not st.session_state["dataframe"].empty:
            st.header("Answer:")
            st.dataframe(st.session_state["dataframe"])
        elif st.session_state["dataframes_dict"]:
            for title, df in st.session_state["dataframes_dict"].items():
                st.header(title)
                st.dataframe(df)


if __name__ == "__main__":
    main()
