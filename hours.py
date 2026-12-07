"""Opening hours for the homepage, derived from the staff shifts.

The card used to be written by hand, which meant it could claim the salon closes
at 17:00 while a stylist was booked until 19:00. Now it is a read of the roster:
every weekday whose shifts exist gets a window, the rest are closed.
"""

from collections import Counter
from datetime import date

from models import Service, WorkingShift, db

DAY_NAMES = [
    "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"
]


def _common_window(windows):
    """The window that shows up most often; ties go to the earlier close.

    The demo seed pads one day's shift so a last-minute booking still fits, and
    that padding must not become the advertised hours. Counting the patterns
    keeps the regular day and drops the outlier.
    """
    return sorted(
        windows.items(), key=lambda item: (-item[1], item[0][1], item[0][0])
    )[0][0]


def weekly_opening_hours(today=None):
    """Return [(label, hours)] for Monday to Sunday, merged into runs."""
    today = today or date.today()

    # Skip today: the demo seed stretches today's shift to fit a last-minute
    # booking, and that padding must not become the advertised hours.
    rows = (
        db.session.query(WorkingShift)
        .filter(WorkingShift.work_date > today)
        .all()
    )

    seen = {}
    for row in rows:
        day = row.work_date.weekday()
        seen.setdefault(day, Counter())[(row.start_time, row.end_time)] += 1

    windows = {day: _common_window(counter) for day, counter in seen.items()}

    runs = []
    for day in range(7):
        window = windows.get(day)
        value = f"{window[0]:%H:%M} – {window[1]:%H:%M}" if window else "Closed"
        if runs and runs[-1][2] == value:
            runs[-1][1] = day
        else:
            runs.append([day, day, value])

    return [
        (DAY_NAMES[first] if first == last else f"{DAY_NAMES[first]} – {DAY_NAMES[last]}", value)
        for first, last, value in runs
    ]


def last_start(today=None):
    """The latest start that still fits the shortest service before closing."""
    today = today or date.today()
    ends = [
        row.end_time
        for row in db.session.query(WorkingShift).filter_by(work_date=today).all()
    ]
    durations = [
        service.duration_minutes
        for service in db.session.query(Service)
        .filter(Service.is_active.is_(True))
        .all()
    ]
    if not ends or not durations:
        return None
    close = max(ends)
    minutes = close.hour * 60 + close.minute - min(durations)
    minutes -= minutes % 15
    if minutes < 0:
        return None
    return f"{minutes // 60:02d}:{minutes % 60:02d}"
