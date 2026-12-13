import os
from datetime import datetime, time, timedelta

import click

from models import (
    Appointment,
    Service,
    SlotAllocation,
    StaffService,
    Unavailability,
    User,
    WorkingShift,
    Workstation,
    db,
)

DEFAULT_DEMO_PASSWORD = "SalonDemo123!"
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128


def resolve_demo_password():
    """Return SEED_PASSWORD when set, otherwise the shared local demo default."""
    env_password = os.environ.get("SEED_PASSWORD")
    if env_password is None or env_password == "":
        return DEFAULT_DEMO_PASSWORD
    if not env_password.strip() or not (
        MIN_PASSWORD_LENGTH <= len(env_password) <= MAX_PASSWORD_LENGTH
    ):
        raise click.ClickException(
            f"SEED_PASSWORD must be {MIN_PASSWORD_LENGTH}-{MAX_PASSWORD_LENGTH} non-blank characters."
        )
    return env_password


def register_seed_command(app):
    @app.cli.command("seed")
    def seed_command():
        """Create and populate an empty local demonstration database."""
        password = resolve_demo_password()
        tables = (
            User,
            Service,
            StaffService,
            Workstation,
            WorkingShift,
            Unavailability,
            Appointment,
            SlotAllocation,
        )
        with db.session.begin():
            # Lock before creating or checking tables so only one run can seed an empty DB.
            connection = db.session.connection()
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            db.metadata.create_all(connection)
            if any(db.session.scalar(db.select(model).limit(1)) for model in tables):
                click.echo("Database already contains data. Seed skipped.")
                return
            now = datetime.now().replace(second=0, microsecond=0)
            users = add_demo_data(password, now.date() + timedelta(days=1), now=now)
            accounts = [(user.email, user.role) for user in users]

        click.echo("Local demonstration accounts created:")
        for email, role in accounts:
            click.echo(f"  {email} ({role})")
        click.echo(f"Demo password: {password}")


def _next_grid_after(moment):
    """Return the first 15-minute boundary strictly after ``moment``."""
    minutes = moment.hour * 60 + moment.minute
    next_minutes = ((minutes // 15) + 1) * 15
    return datetime.combine(moment.date(), time()) + timedelta(minutes=next_minutes)


def _soon_appointment_start(now):
    """Pick a 15-minute-aligned future start within the 2-hour cancel window."""
    next_grid = _next_grid_after(now)
    candidate = next_grid + timedelta(minutes=45)

    latest_today_start = datetime.combine(now.date(), time(23, 15))
    if candidate <= latest_today_start:
        return candidate
    if next_grid <= latest_today_start and latest_today_start - now >= timedelta(minutes=15):
        return latest_today_start
    return candidate


def _add_appointment_with_slots(customer, stylist, service, workstation, starts_at):
    appointment = Appointment(
        customer=customer,
        stylist=stylist,
        service=service,
        workstation=workstation,
        starts_at=starts_at,
        ends_at=starts_at + timedelta(minutes=service.duration_minutes),
        agreed_price_minor=service.price_minor,
        status="confirmed",
    )
    db.session.add(appointment)
    for offset in range(0, service.duration_minutes, 15):
        db.session.add(SlotAllocation(
            appointment=appointment,
            stylist=stylist,
            workstation=workstation,
            slot_start=starts_at + timedelta(minutes=offset),
        ))
    return appointment


def add_demo_data(password, work_date, now=None):
    now = (now or datetime.now()).replace(second=0, microsecond=0)
    today = now.date()

    admin = User(name="Demo Admin", email="admin@example.com", role="admin")
    stylist1 = User(name="Demo Stylist 1", email="stylist1@example.com", role="stylist")
    stylist2 = User(name="Demo Stylist 2", email="stylist2@example.com", role="stylist")
    stylist3 = User(name="Demo Stylist 3", email="stylist3@example.com", role="stylist")
    stylist4 = User(name="Demo Stylist 4", email="stylist4@example.com", role="stylist")
    stylist5 = User(name="Demo Stylist 5", email="stylist5@example.com", role="stylist")
    stylist6 = User(name="Demo Stylist 6", email="stylist6@example.com", role="stylist")
    customer1 = User(name="Demo Customer 1", email="customer1@example.com", role="customer")
    customer2 = User(name="Demo Customer 2", email="customer2@example.com", role="customer")
    stylists = (stylist1, stylist2, stylist3, stylist4, stylist5, stylist6)
    users = (admin, *stylists, customer1, customer2)
    for user in users:
        user.set_password(password)
    db.session.add_all(users)

    haircut = Service(
        name="Haircut",
        description=(
            "A consultation, a wash and a precision cut, finished with a blow-dry. "
            "We shape the length and texture around **how your hair actually sits**, "
            "so it still works on the days you do nothing to it."
        ),
        price_minor=2500,
        duration_minutes=30,
        required_workstation_type="chair",
    )
    colouring = Service(
        name="Colouring",
        description=(
            "**Whatever look you have in mind** is what we mix. One shade all over, "
            "a root refresh, or several tones blended through, the consultation "
            "decides it and you agree the upkeep before we start."
        ),
        price_minor=6000,
        duration_minutes=60,
        required_workstation_type="colour",
    )
    perm = Service(
        name="Perm",
        description=(
            "We match **the solution strength and curl pattern** to your hair condition "
            "before wrapping, then finish with a light shaping trim so the wave settles "
            "cleanly from day one."
        ),
        price_minor=8500,
        duration_minutes=60,
        required_workstation_type="colour",
    )
    facial = Service(
        name="Facial",
        description=(
            "A **deep cleanse, gentle steam, soothing mask and facial massage** tailored "
            "to calm and hydrate your skin while you unwind in the chair."
        ),
        price_minor=3500,
        duration_minutes=45,
        required_workstation_type="chair",
    )
    chairs = [
        Workstation(label=f"Chair {index}", workstation_type="chair")
        for index in range(1, 6)
    ]
    colour_stations = [
        Workstation(label=f"Perm & Dye Station {index}", workstation_type="colour")
        for index in range(1, 4)
    ]
    chair = chairs[0]
    colour_station = colour_stations[0]
    db.session.add_all([haircut, colouring, perm, facial, *chairs, *colour_stations])

    soon_start = _soon_appointment_start(now)
    # Never invent a night shift for the seed: the booking has to fit between the
    # 09:15 opening and the last start that still ends before 17:00, otherwise it
    # moves to the next opening.
    def _opens(day):
        return datetime.combine(day, time(9, 15))

    def _last_start(day):
        return datetime.combine(day, time(17)) - timedelta(minutes=haircut.duration_minutes)

    day = soon_start.date()
    if soon_start < _opens(day):
        soon_start = _opens(day)
    elif soon_start > _last_start(day):
        soon_start = _opens(day + timedelta(days=1))
    soon_end = soon_start + timedelta(minutes=haircut.duration_minutes)

    # The roster is the same every day; only the demo appointment moves.
    today_shift_start = time(9)
    today_shift_end = time(17)
    next_day_shift_start = time(9)

    # One roster feeds both bookings and the opening hours on the homepage, so
    # the demo week is filled in rather than left with two lonely days.
    windows = {
        today: (today_shift_start, today_shift_end),
        work_date: (next_day_shift_start, time(17)),
    }
    for offset in range(1, 8):
        day = today + timedelta(days=offset)
        windows.setdefault(day, (time(9), time(17)))

    stylist_skills = {
        stylist1: (haircut, colouring, perm, facial),  # only stylist offering all four
        stylist2: (haircut, colouring, perm),
        stylist3: (haircut, facial),
        stylist4: (colouring, perm),
        stylist5: (haircut, colouring),
        stylist6: (perm, facial),
    }

    for stylist in stylists:
        records = [
            StaffService(stylist=stylist, service=service)
            for service in stylist_skills[stylist]
        ]
        records.extend(
            WorkingShift(stylist=stylist, work_date=day, start_time=start, end_time=end)
            for day, (start, end) in sorted(windows.items())
        )
        db.session.add_all(records)

    db.session.add_all([
        Unavailability(
            stylist=stylist1,
            starts_at=datetime.combine(work_date, time(12)),
            ends_at=datetime.combine(work_date, time(13)),
            reason="break",
        ),
        Unavailability(
            stylist=stylist2,
            starts_at=datetime.combine(work_date, time(15)),
            ends_at=datetime.combine(work_date, time(17)),
            reason="leave",
        ),
    ])

    # Within 2 hours of now: demonstrates CANCEL_WINDOW_CLOSED (reschedule still allowed).
    _add_appointment_with_slots(customer1, stylist2, haircut, chair, soon_start)
    # Tomorrow 10:00 (>2 hours ahead): demonstrates normal cancellation and rescheduling.
    _add_appointment_with_slots(
        customer1, stylist1, colouring, colour_station, datetime.combine(work_date, time(10))
    )
    return users
