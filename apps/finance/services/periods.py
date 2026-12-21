import calendar
from dataclasses import dataclass
from datetime import date, timedelta

from django.utils.dateparse import parse_date

PERIOD_CHOICES = [("daily", "Daily"), ("weekly", "Weekly"), ("monthly", "Monthly"),
                  ("yearly", "Yearly"), ("custom", "Custom")]


@dataclass(frozen=True)
class Period:
    kind: str
    start: date
    end: date
    label: str

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1


def _month_bounds(d: date):
    return d.replace(day=1), d.replace(day=calendar.monthrange(d.year, d.month)[1])


def resolve_period(kind: str | None, today: date, start: str | None = None, end: str | None = None) -> Period:
    kind = kind if kind in dict(PERIOD_CHOICES) else "monthly"
    if kind == "daily":
        s = e = today
        label = today.strftime("%d %b %Y")
    elif kind == "weekly":
        s = today - timedelta(days=today.weekday())
        e = s + timedelta(days=6)
        label = f"{s:%d %b} – {e:%d %b %Y}"
    elif kind == "yearly":
        s, e = date(today.year, 1, 1), date(today.year, 12, 31)
        label = str(today.year)
    elif kind == "custom":
        s, e = parse_date(start or "") or None, parse_date(end or "") or None
        if s and e and s <= e:
            label = f"{s:%d %b %Y} – {e:%d %b %Y}"
        else:
            return resolve_period("monthly", today)
    else:
        s, e = _month_bounds(today)
        label = today.strftime("%B %Y")
    return Period(kind, s, e, label)
