# utils/date_parser.py

from datetime import datetime, timedelta
from dateutil.relativedelta import relativedelta


def parse_date_filter(user_query: str):
    """
    Parses natural language date filters like:
      - 'last month', 'previous 3 months'
      - 'last year', 'last 2 years'
      - 'last quarter', 'last 3 quarters'
      - 'from Jan to Mar 2024'
      - 'Q2 2025'
    Returns (start_date, end_date) as datetime objects, or (None, None) if not found.
    """

    today = datetime.today()
    start_date, end_date = None, None
    query = user_query.lower()

    # Dictionary to convert number words to digits
    number_words = {
        "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
        "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
        "eleven": 11, "twelve": 12
    }

    # Check for "last N" patterns (e.g., last 2 months, last 3 years)
    parts = query.split()
    if "last" in parts:
        try:
            last_index = parts.index("last")
            if len(parts) > last_index + 2:
                num_str = parts[last_index + 1]
                unit = parts[last_index + 2]

                n = number_words.get(num_str)
                if n is None and num_str.isdigit():
                    n = int(num_str)

                if n is not None:
                    if "month" in unit:
                        end_date = today.replace(day=1) - timedelta(days=1)
                        start_date = (end_date.replace(day=1) - relativedelta(months=n - 1))
                    elif "year" in unit:
                        end_date = today - relativedelta(years=1)
                        start_date = today - relativedelta(years=n)
                        start_date = start_date.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
                        end_date = today - relativedelta(years=1)
                        end_date = end_date.replace(month=12, day=31, hour=23, minute=59, second=59, microsecond=999999)
                    elif "quarter" in unit:
                        end_date = today - relativedelta(quarters=1)
                        start_date = today - relativedelta(quarters=n)

        except (ValueError, IndexError):
            # Fallback if parsing fails
            pass

    # Specific time frames
    if "last month" in query or "previous month" in query:
        first_day_this_month = today.replace(day=1)
        end_date = first_day_this_month - timedelta(days=1)
        start_date = end_date.replace(day=1)

    if "last year" in query:
        end_date = today - relativedelta(years=1)
        start_date = today - relativedelta(years=1)
        start_date = start_date.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
        end_date = today - relativedelta(years=1)
        end_date = end_date.replace(month=12, day=31, hour=23, minute=59, second=59, microsecond=999999)

    if "last quarter" in query or "previous quarter" in query:
        current_quarter = (today.month - 1) // 3 + 1
        first_month_current_q = 3 * (current_quarter - 1) + 1
        first_day_current_q = datetime(today.year, first_month_current_q, 1)
        end_date = first_day_current_q - timedelta(days=1)
        start_date = datetime(end_date.year, ((end_date.month - 1) // 3) * 3 + 1, 1)

    # Date range (e.g. from Jan to Mar 2024)
    if "from" in query and "to" in query:
        try:
            start_index = parts.index("from")
            to_index = parts.index("to")
            if to_index > start_index + 1 and len(parts) > to_index + 2:
                start_month_str = parts[start_index + 1]
                end_month_str = parts[to_index + 1]
                year_str = parts[to_index + 2]

                start_month = datetime.strptime(start_month_str.title(), "%b").month
                end_month = datetime.strptime(end_month_str.title(), "%b").month
                year = int(year_str)

                start_date = datetime(year, start_month, 1)
                end_date = datetime(year, end_month, 1) + relativedelta(months=1) - timedelta(days=1)
        except (ValueError, IndexError):
            pass

    # Specific quarter (e.g. Q2 2025)
    if "q" in query:
        try:
            q_index = query.find("q")
            if q_index != -1 and len(query) > q_index + 4 and query[q_index + 1].isdigit():
                q = int(query[q_index + 1])
                year = int(query[q_index + 3:q_index + 7])

                if 1 <= q <= 4:
                    start_month = 3 * (q - 1) + 1
                    start_date = datetime(year, start_month, 1)
                    end_date = start_date + relativedelta(months=3) - timedelta(days=1)
        except (ValueError, IndexError):
            pass

    return start_date, end_date
