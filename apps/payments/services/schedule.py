import calendar
from datetime import date, timedelta
from typing import Iterator

MAX_STEPS = 400


def add_months(d: date, months: int, anchor_day: int | None = None) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    day = min(anchor_day or d.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def advance(d: date, frequency: str, anchor_day: int | None = None) -> date:
    if frequency == "weekly":
        return d + timedelta(days=7)
    if frequency == "yearly":
        return add_months(d, 12, anchor_day)
    return add_months(d, 1, anchor_day)


def occurrences(payment, start: date, end: date) -> Iterator[date]:
    d, steps = payment.next_due_date, 0
    while d <= end and steps < MAX_STEPS:
        if d >= start or steps == 0:      
            yield d
        d = advance(d, payment.frequency, payment.anchor_day)
        steps += 1
