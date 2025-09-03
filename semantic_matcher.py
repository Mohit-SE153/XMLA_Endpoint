# semantic_matcher.py
import re
import requests
import json
import time
import os


def get_query_details(user_query: str):
    """Use OpenAI API to extract query details (summarization, threshold, timeframe)."""
    api_key = os.getenv("OPENAI_API_KEY")
    if api_key:
        api_key = api_key.strip()
    if not api_key:
        print("Warning: OPENAI_API_KEY is missing. Using defaults.")
        return {"summarize_by_column": "Client", "cm_threshold": 30, "time_frame": "all time"}

    prompt = f"""
    Analyze: '{user_query}'.
    Extract:
    1. summarization column ("Client", "Company_Code", "Segment"; default Client)
    2. CM% threshold number (default 30)
    3. time frame ("last month", "last 3 months", "last 6 months", "all time")

    Return only JSON:
    {{
      "summarize_by_column": "...",
      "cm_threshold": ...,
      "time_frame": "..."
    }}
    """

    retries = 0
    while retries < 3:
        try:
            response = requests.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": "gpt-4o-mini",
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0,
                },
                timeout=30,
            )
            response.raise_for_status()
            result = response.json()
            raw = result["choices"][0]["message"]["content"].strip()
            return json.loads(raw)
        except (requests.exceptions.RequestException, json.JSONDecodeError, KeyError) as e:
            print(f"Error contacting OpenAI: {e}")
            retries += 1
            time.sleep(2 ** retries)

    return {"summarize_by_column": "Client", "cm_threshold": 30, "time_frame": "all time"}


def get_matching_file(question: str) -> str | None:
    """Rule-based matcher mapping a question to a module name."""
    q = question.lower()

    if re.search(r"\b(c&b|c&b cost|compensation and benefits)\b", q):
        return "questions.question_2"
    if re.search(r"\b(cm|gross margin|profit|revenue|cost|less than)\b", q):
        return "questions.question_1"

    return None
