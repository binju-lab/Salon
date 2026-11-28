"""Opening hours for the homepage, derived from the staff shifts.

The card used to be written by hand, which meant it could claim the salon closes
at 17:00 while a stylist was booked until 19:00. Now it is a read of the roster:
every weekday whose shifts exist gets a window, the rest are closed.
"""

from datetime import date, timedelta

from models import WorkingShift, db

DAY_NAMES = [
    "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"
]


def weekly_opening_hours(today=None, days=7):
    """Return [(label, hours)] for Monday to Sunday, merged into runs."""
    today = today or date.today()
    # Start tomorrow: the demo seed pads today's shift so the "within two hours"
    # booking fits, and that padding must not become the advertised hours.
    first = today + timedelta(days=1)
    horizon = first + timedelta(days=days)

    rows = (
        db.session.query(WorkingShift)
        .filter(WorkingShift.work_date >= first, WorkingShift.work_date < horizon)
        .all()
    )

    windows = {}
    for row in rows:
        day = row.work_date.weekday()
        start, end = windows.get(day, (row.start_time, row.end_time))
        windows[day] = (min(start, row.start_time), max(end, row.end_time))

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
