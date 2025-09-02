# semantic_matcher.py
# This file analyzes a user's question to determine which question-specific
# file to call.

import re
import requests
import json
import time
import os


def get_query_details(user_query):
    """
    Uses OpenAI API (ChatGPT) to extract summarization column, CM% threshold,
    and time frame from the user's question.
    """
    # Check if the OpenAI API key is set as an environment variable
    OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
    if OPENAI_API_KEY:
        # Strip any leading/trailing whitespace to avoid 401 errors
        OPENAI_API_KEY = OPENAI_API_KEY.strip()

    if not OPENAI_API_KEY:
        print("Warning: OPENAI_API_KEY environment variable is not set. Using default values.")
        return {"summarize_by_column": "Client", "cm_threshold": 30, "time_frame": "all time"}

    retry_count = 0
    while retry_count < 3:
        try:
            prompt = f"""
            Analyze the user's request: '{user_query}'.

            1. **Identify the primary summarization column**: Look for 'Client' (aliased from FinalCustomerName), 'Company Code', or 'Segment'. 
               If none are found, default to 'Client'.

            2. **Identify the CM% threshold**: Look for a percentage value like '30%', '50%', 'less than 40', etc. Extract the numeric value. 
               If not found, default to 30.

            3. **Identify the time frame**: Look for phrases like 'last month', 'last 3 months', 'last 6 months'. 
               If not found, default to 'all time'.

            Return only valid JSON in this structure (no extra text):
            {{
              "summarize_by_column": "Client" | "Company_Code" | "Segment",
              "cm_threshold": 30 | 40 | 50 | ...,
              "time_frame": "last month" | "last 3 months" | "last 6 months" | "all time"
            }}
            """

            apiUrl = "https://api.openai.com/v1/chat/completions"
            headers = {
                "Authorization": f"Bearer {OPENAI_API_KEY}",
                "Content-Type": "application/json"
            }
            payload = {
                "model": "gpt-4o-mini",  # can also use "gpt-4o"
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0
            }

            response = requests.post(apiUrl, json=payload, headers=headers, timeout=30)
            response.raise_for_status()
            result = response.json()

            raw_text = result["choices"][0]["message"]["content"].strip()
            return json.loads(raw_text)

        except requests.exceptions.RequestException as e:
            print(f"API request failed: {e}")
            retry_count += 1
            time.sleep(2 ** retry_count)
        except (json.JSONDecodeError, KeyError) as e:
            print(f"Failed to parse LLM response: {e}")
            return {"summarize_by_column": "Client", "cm_threshold": 30, "time_frame": "all time"}

    return {"summarize_by_column": "Client", "cm_threshold": 30, "time_frame": "all time"}


def get_matching_file(question: str) -> str or None:
    """
    Analyzes a user's question to determine which question-specific
    file to call.
    """
    normalized_question = question.lower()

    # Rule for Question 2: C&B variation
    if re.search(r'\b(c&b|c&b cost|compensation and benefits)\b', normalized_question):
        return 'questions.question_2'

    # Rule for Question 1: CM%
    if re.search(r'\b(cm|gross margin|profit|revenue|cost|less than)\b', normalized_question):
        return 'questions.question_1'

    return None
