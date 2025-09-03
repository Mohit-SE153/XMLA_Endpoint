# utils/date_parser.py
import re
from datetime import datetime, timedelta
from dateutil.relativedelta import relativedelta


def parse_date_filter(user_query: str):
    """
    Parse natural language timeframes (last month, last 3 months, Q2 2025, etc.)
    Returns (start_date, end_date) or (None, None).
    """
    today = datetime.today()
    start_date, end_date = None, None
    query = user_query.lower().strip()

    number_words = {
        "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
        "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
        "eleven": 11, "twelve": 12,
    }

    # last N months/years/quarters
    match = re.search(r"last (\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve) (month|months|year|years|quarter|quarters)", query)
    if match:
        n_raw, unit = match.groups()
        n = number_words.get(n_raw, None) if not n_raw.isdigit() else int(n_raw)
        if n:
            if "month" in unit:
                end_date = today.replace(day=1) - timedelta(days=1)
                start_date = end_date.replace(day=1) - relativedelta(months=n - 1)
            elif "year" in unit:
                end_date = today - relativedelta(years=1)
                start_date = today - relativedelta(years=n)
                start_date = start_date.replace(month=1, day=1)
                end_date = end_date.replace(month=12, day=31)
            elif "quarter" in unit:
                end_date = today - relativedelta(months=3)
                start_date = today - relativedelta(months=3 * n)

    # last month
    if "last month" in query or "previous month" in query:
        first_day_this_month = today.replace(day=1)
        end_date = first_day_this_month - timedelta(days=1)
        start_date = end_date.replace(day=1)

    # last year
    if "last year" in query:
        start_date = (today - relativedelta(years=1)).replace(month=1, day=1)
        end_date = (today - relativedelta(years=1)).replace(month=12, day=31)

    # last quarter
    if "last quarter" in query or "previous quarter" in query:
        current_quarter = (today.month - 1) // 3 + 1
        first_month_current_q = 3 * (current_quarter - 1) + 1
        first_day_current_q = datetime(today.year, first_month_current_q, 1)
        end_date = first_day_current_q - timedelta(days=1)
        start_date = datetime(end_date.year, ((end_date.month - 1) // 3) * 3 + 1, 1)

    # specific quarter (Qx YYYY)
    q_match = re.search(r"q([1-4])\s*(\d{4})", query)
    if q_match:
        q, year = int(q_match.group(1)), int(q_match.group(2))
        start_month = 3 * (q - 1) + 1
        start_date = datetime(year, start_month, 1)
        end_date = start_date + relativedelta(months=3) - timedelta(days=1)

    return start_date, end_date
