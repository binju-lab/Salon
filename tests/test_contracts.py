"""Contract tests for field mapping, exact money conversion, and seed safety."""

from datetime import date, datetime, time, timedelta
from decimal import Decimal
import html
from html.parser import HTMLParser
import json
import os
import re
import unittest
from unittest import mock

from flask import abort
from sqlalchemy import delete, inspect, select, text
from sqlalchemy.exc import IntegrityError

from app import create_app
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
from money import MAX_PRICE_MINOR, PriceValidationError, price_from_minor, price_to_minor
from seed import DEFAULT_DEMO_PASSWORD, add_demo_data


class MoneyContractTests(unittest.TestCase):
    def test_display_price_and_minor_units_round_trip_exactly(self):
        cases = (
            ("180.00", 18000), ("12.5", 1250), (" 0.01 ", 1), (Decimal("0"), 0),
            ("92233720368547758.07", MAX_PRICE_MINOR),
        )
        for display, minor in cases:
            with self.subTest(display=display):
                self.assertEqual(price_to_minor(display), minor)
                self.assertEqual(price_from_minor(minor), f"{minor // 100}.{minor % 100:02d}")
        self.assertEqual(price_to_minor(price_from_minor(18000)), 18000)

    def test_invalid_price_precision_sign_and_float_are_rejected(self):
        for value in (
            "1.234", "1.000", "-0.01", "NaN", "Infinity", "", None, 0.1, True,
            "92233720368547758.08", "1E+1000000",
        ):
            with self.subTest(value=value):
                with self.assertRaises(PriceValidationError):
                    price_to_minor(value)

    def test_minor_unit_formatter_requires_a_non_negative_integer(self):
        self.assertEqual(price_from_minor(0), "0.00")
        self.assertEqual(price_from_minor(1250), "12.50")
        for value in (-1, 1.0, True, "100", MAX_PRICE_MINOR + 1):
            with self.subTest(value=value):
                with self.assertRaises(PriceValidationError):
                    price_from_minor(value)


class DatabaseContractTestCase(unittest.TestCase):
    def setUp(self):
        self.app = create_app({
            "TESTING": True,
            "SECRET_KEY": "isolated-contract-test",
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
        })
        self.context = self.app.app_context()
        self.context.push()
        self.addCleanup(self.context.pop)
        self.addCleanup(db.engine.dispose)
        self.addCleanup(db.session.remove)
        db.create_all()

    def _user(self, name, role):
        user = User(name=name, email=f"{name.lower()}@example.com", role=role)
        user.set_password("contract-test-only")
        db.session.add(user)
        return user

    def test_arrival_description_and_appointment_snapshot_are_persistent(self):
        customer = self._user("contract-customer", "customer")
        stylist = self._user("contract-stylist", "stylist")
        service = Service(
            name="Colour",
            description="A readable service description.",
            price_minor=18000,
            duration_minutes=60,
            required_workstation_type="colour",
        )
        workstation = Workstation(label="Contract colour station", workstation_type="colour")
        db.session.add_all([service, workstation])
        db.session.flush()
        arrived_at = datetime(2030, 1, 2, 10, 5)
        appointment = Appointment(
            customer=customer,
            stylist=stylist,
            service=service,
            workstation=workstation,
            starts_at=datetime(2030, 1, 2, 10),
            ends_at=datetime(2030, 1, 2, 11),
            agreed_price_minor=18000,
            status="completed",
            arrived_at=arrived_at,
        )
        db.session.add(appointment)
        db.session.commit()
        appointment_id = appointment.id
        db.session.expire_all()

        saved = db.session.get(Appointment, appointment_id)
        self.assertEqual(saved.arrived_at, arrived_at)
        self.assertEqual(saved.service.description, "A readable service description.")
        self.assertEqual(saved.ends_at, datetime(2030, 1, 2, 11))
        self.assertEqual(saved.agreed_price_minor, 18000)
        self.assertEqual(price_from_minor(saved.agreed_price_minor), "180.00")

    def test_staff_service_is_located_by_its_composite_key(self):
        stylist = self._user("skill-stylist", "stylist")
        service = Service(
            name="Cut",
            description="Cut description",
            price_minor=2500,
            duration_minutes=30,
            required_workstation_type="chair",
        )
        db.session.add(service)
        db.session.flush()
        db.session.add(StaffService(stylist_id=stylist.id, service_id=service.id))
        db.session.commit()

        key = (stylist.id, service.id)
        self.assertIsNotNone(db.session.get(StaffService, key))
        self.assertIsNone(db.session.get(StaffService, (stylist.id, service.id + 1)))
        self.assertEqual(
            [column.name for column in inspect(StaffService).primary_key],
            ["stylist_id", "service_id"],
        )

    def test_enum_check_constraints_reject_out_of_domain_values(self):
        stylist = self._user("enum-stylist", "stylist")
        db.session.flush()

        with self.assertRaises(IntegrityError):
            db.session.add(
                Service(
                    name="Invalid WS Service",
                    description="Invalid workstation type",
                    price_minor=1000,
                    duration_minutes=30,
                    required_workstation_type="colouring",
                )
            )
            db.session.flush()
        db.session.rollback()

        with self.assertRaises(IntegrityError):
            db.session.add(
                Workstation(label="Invalid Workstation", workstation_type="colouring")
            )
            db.session.flush()
        db.session.rollback()

        stylist = self._user("enum-stylist-valid", "stylist")
        db.session.flush()
        starts_at = datetime(2030, 1, 2, 12)
        with self.assertRaises(IntegrityError):
            db.session.add(
                Unavailability(
                    stylist_id=stylist.id,
                    starts_at=starts_at,
                    ends_at=starts_at + timedelta(hours=1),
                    reason="vacation",
                )
            )
            db.session.flush()
        db.session.rollback()

        stylist = self._user("enum-stylist-ok", "stylist")
        db.session.flush()
        db.session.add_all([
            Service(
                name="Valid Service",
                description="Valid workstation type",
                price_minor=1000,
                duration_minutes=30,
                required_workstation_type="chair",
            ),
            Workstation(label="Valid Colour", workstation_type="colour"),
            Unavailability(
                stylist_id=stylist.id,
                starts_at=starts_at,
                ends_at=starts_at + timedelta(hours=1),
                reason="break",
            ),
            Unavailability(
                stylist_id=stylist.id,
                starts_at=starts_at + timedelta(hours=2),
                ends_at=starts_at + timedelta(hours=3),
                reason="leave",
            ),
        ])
        db.session.commit()

    def test_user_role_check_and_case_insensitive_email_uniqueness(self):
        for bad_role in ("manager", "owner", ""):
            with self.subTest(bad_role=bad_role):
                bad_user = User(name="Invalid Role", email="badrole@example.com", role=bad_role)
                bad_user.set_password("contract-test-only")
                with self.assertRaises(IntegrityError):
                    db.session.add(bad_user)
                    db.session.flush()
                db.session.rollback()

        first = User(name="Alice", email="Alice@Example.com", role="customer")
        first.set_password("contract-test-only")
        db.session.add(first)
        db.session.commit()

        duplicate = User(name="Alice Duplicate", email="alice@example.com", role="customer")
        duplicate.set_password("contract-test-only")
        with self.assertRaises(IntegrityError):
            db.session.add(duplicate)
            db.session.flush()
        db.session.rollback()

    def test_service_price_and_duration_check_constraints(self):
        with self.assertRaises(IntegrityError):
            db.session.add(
                Service(
                    name="Negative Price",
                    description="Should fail price check",
                    price_minor=-1,
                    duration_minutes=30,
                    required_workstation_type="chair",
                )
            )
            db.session.flush()
        db.session.rollback()

        for bad_duration in (0, -15, 10, 20, 40):
            with self.subTest(duration=bad_duration):
                with self.assertRaises(IntegrityError):
                    db.session.add(
                        Service(
                            name=f"Bad Duration {bad_duration}",
                            description="Should fail duration check",
                            price_minor=1000,
                            duration_minutes=bad_duration,
                            required_workstation_type="chair",
                        )
                    )
                    db.session.flush()
                db.session.rollback()

        db.session.add_all([
            Service(
                name="Free Consult",
                description="Zero price allowed",
                price_minor=0,
                duration_minutes=15,
                required_workstation_type="chair",
            ),
            Service(
                name="Wash and Style",
                description="45 minute grid",
                price_minor=3500,
                duration_minutes=45,
                required_workstation_type="chair",
            ),
        ])
        db.session.commit()

    def test_shift_unavailability_and_appointment_interval_and_status_checks(self):
        customer = self._user("interval-customer", "customer")
        stylist = self._user("interval-stylist", "stylist")
        service = Service(
            name="Trim",
            description="Quick trim",
            price_minor=2000,
            duration_minutes=30,
            required_workstation_type="chair",
        )
        chair = Workstation(label="Chair A", workstation_type="chair")
        db.session.add_all([service, chair])
        db.session.commit()

        for start_t, end_t in ((time(10, 0), time(10, 0)), (time(14, 0), time(13, 0))):
            with self.subTest(shift=(start_t, end_t)):
                with self.assertRaises(IntegrityError):
                    db.session.add(
                        WorkingShift(
                            stylist_id=stylist.id,
                            work_date=date(2030, 2, 1),
                            start_time=start_t,
                            end_time=end_t,
                        )
                    )
                    db.session.flush()
                db.session.rollback()

        moment = datetime(2030, 2, 1, 12, 0)
        for end_dt in (moment, moment - timedelta(minutes=15)):
            with self.subTest(unavail_end=end_dt):
                with self.assertRaises(IntegrityError):
                    db.session.add(
                        Unavailability(
                            stylist_id=stylist.id,
                            starts_at=moment,
                            ends_at=end_dt,
                            reason="break",
                        )
                    )
                    db.session.flush()
                db.session.rollback()

        invalid_appointments = [
            dict(starts_at=moment, ends_at=moment, agreed_price_minor=2000, status="confirmed"),
            dict(
                starts_at=moment,
                ends_at=moment - timedelta(minutes=30),
                agreed_price_minor=2000,
                status="confirmed",
            ),
            dict(
                starts_at=moment,
                ends_at=moment + timedelta(minutes=30),
                agreed_price_minor=-100,
                status="confirmed",
            ),
            dict(
                starts_at=moment,
                ends_at=moment + timedelta(minutes=30),
                agreed_price_minor=2000,
                status="pending",
            ),
        ]
        for kwargs in invalid_appointments:
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(IntegrityError):
                    db.session.add(
                        Appointment(
                            customer_id=customer.id,
                            stylist_id=stylist.id,
                            service_id=service.id,
                            workstation_id=chair.id,
                            **kwargs,
                        )
                    )
                    db.session.flush()
                db.session.rollback()

    def test_slot_allocation_dual_unique_constraints_enforce_stylist_and_workstation(self):
        customer = self._user("slot-customer", "customer")
        stylist1 = self._user("slot-stylist-1", "stylist")
        stylist2 = self._user("slot-stylist-2", "stylist")
        service = Service(
            name="Cut",
            description="Cut",
            price_minor=2500,
            duration_minutes=30,
            required_workstation_type="chair",
        )
        chair1 = Workstation(label="Chair 1", workstation_type="chair")
        chair2 = Workstation(label="Chair 2", workstation_type="chair")
        db.session.add_all([service, chair1, chair2])
        db.session.flush()

        start = datetime(2030, 3, 1, 10, 0)
        appt1 = Appointment(
            customer=customer,
            stylist=stylist1,
            service=service,
            workstation=chair1,
            starts_at=start,
            ends_at=start + timedelta(minutes=30),
            agreed_price_minor=2500,
            status="confirmed",
        )
        appt2 = Appointment(
            customer=customer,
            stylist=stylist2,
            service=service,
            workstation=chair2,
            starts_at=start,
            ends_at=start + timedelta(minutes=30),
            agreed_price_minor=2500,
            status="confirmed",
        )
        db.session.add_all([appt1, appt2])
        db.session.flush()
        db.session.add(
            SlotAllocation(
                appointment_id=appt1.id,
                stylist_id=stylist1.id,
                workstation_id=chair1.id,
                slot_start=start,
            )
        )
        db.session.commit()

        # Same stylist + same slot on a different chair violates stylist uniqueness.
        with self.assertRaises(IntegrityError):
            db.session.add(
                SlotAllocation(
                    appointment_id=appt2.id,
                    stylist_id=stylist1.id,
                    workstation_id=chair2.id,
                    slot_start=start,
                )
            )
            db.session.flush()
        db.session.rollback()

        # Different stylist + same slot on the same chair violates workstation uniqueness.
        with self.assertRaises(IntegrityError):
            db.session.add(
                SlotAllocation(
                    appointment_id=appt2.id,
                    stylist_id=stylist2.id,
                    workstation_id=chair1.id,
                    slot_start=start,
                )
            )
            db.session.flush()
        db.session.rollback()

        # Different stylist + different chair at the same time is allowed.
        db.session.add(
            SlotAllocation(
                appointment_id=appt2.id,
                stylist_id=stylist2.id,
                workstation_id=chair2.id,
                slot_start=start,
            )
        )
        db.session.commit()

    def test_sqlite_foreign_keys_block_orphan_inserts_and_referenced_deletes(self):
        self.assertEqual(db.session.execute(text("PRAGMA foreign_keys")).scalar(), 1)

        with self.assertRaises(IntegrityError):
            db.session.add(
                WorkingShift(
                    stylist_id=99999,
                    work_date=date(2030, 4, 1),
                    start_time=time(9, 0),
                    end_time=time(17, 0),
                )
            )
            db.session.flush()
        db.session.rollback()

        customer = self._user("fk-customer", "customer")
        stylist = self._user("fk-stylist", "stylist")
        service = Service(
            name="FK Cut",
            description="Referenced service",
            price_minor=2500,
            duration_minutes=30,
            required_workstation_type="chair",
        )
        chair = Workstation(label="FK Chair", workstation_type="chair")
        db.session.add_all([service, chair])
        db.session.flush()
        start = datetime(2030, 4, 1, 10, 0)
        db.session.add(
            Appointment(
                customer_id=customer.id,
                stylist_id=stylist.id,
                service_id=service.id,
                workstation_id=chair.id,
                starts_at=start,
                ends_at=start + timedelta(minutes=30),
                agreed_price_minor=2500,
                status="completed",
            )
        )
        db.session.commit()

        for model, record_id in (
            (User, customer.id),
            (User, stylist.id),
            (Workstation, chair.id),
            (Service, service.id),
        ):
            with self.subTest(table=model.__tablename__, id=record_id):
                with self.assertRaises(IntegrityError):
                    db.session.execute(delete(model).where(model.id == record_id))
                    db.session.flush()
                db.session.rollback()

    def test_staff_service_composite_primary_key_blocks_duplicate_skill_link(self):
        stylist = self._user("dup-skill-stylist", "stylist")
        service1 = Service(
            name="Cut 1",
            description="First service",
            price_minor=2500,
            duration_minutes=30,
            required_workstation_type="chair",
        )
        service2 = Service(
            name="Cut 2",
            description="Second service",
            price_minor=3000,
            duration_minutes=30,
            required_workstation_type="chair",
        )
        db.session.add_all([service1, service2])
        db.session.flush()
        db.session.add(StaffService(stylist_id=stylist.id, service_id=service1.id))
        db.session.commit()

        with self.assertRaises(IntegrityError):
            db.session.add(StaffService(stylist_id=stylist.id, service_id=service1.id))
            db.session.flush()
        db.session.rollback()

        db.session.add(StaffService(stylist_id=stylist.id, service_id=service2.id))
        db.session.commit()


class _CsrfTokenParser(HTMLParser):
    token = None

    def handle_starttag(self, tag, attrs):
        if tag == "input":
            fields = dict(attrs)
            if fields.get("name") == "csrf_token":
                self.token = fields.get("value")


class SeedPreservationTests(unittest.TestCase):
    def _make_isolated_app(self, secret_key):
        return create_app({
            "TESTING": True,
            "SECRET_KEY": secret_key,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
        })

    def _dispose_app(self, app):
        with app.app_context():
            db.session.remove()
            db.engine.dispose()

    def _login_as(self, app, email, password):
        client = app.test_client()
        page = client.get("/auth/login")
        self.assertEqual(page.status_code, 200)
        parser = _CsrfTokenParser()
        parser.feed(page.get_data(as_text=True))
        self.assertTrue(parser.token, "Missing CSRF token on /auth/login")
        response = client.post(
            "/auth/login",
            data={"csrf_token": parser.token, "email": email, "password": password},
        )
        return client, response

    def test_seed_rerun_preserves_passwords_appointments_and_all_related_rows(self):
        app = self._make_isolated_app("isolated-seed-preservation-test")
        try:
            runner = app.test_cli_runner()
            with mock.patch.dict(os.environ, {"SEED_PASSWORD": ""}, clear=False):
                first = runner.invoke(args=["seed"])
            self.assertEqual(first.exit_code, 0, first.output)
            models = (
                User, Service, StaffService, Workstation, WorkingShift,
                Unavailability, Appointment, SlotAllocation,
            )

            def snapshot():
                db.session.remove()
                result = {}
                for model in models:
                    primary_key = list(model.__table__.primary_key.columns)
                    rows = db.session.scalars(select(model).order_by(*primary_key)).all()
                    result[model.__tablename__] = [
                        tuple(getattr(row, column.name) for column in model.__table__.columns)
                        for row in rows
                    ]
                return result

            with app.app_context():
                before = snapshot()
                self.assertTrue(before["user"])
                self.assertTrue(before["appointment"])
                self.assertTrue(before["slot_allocation"])
            with mock.patch.dict(os.environ, {"SEED_PASSWORD": "DifferentPass99!"}, clear=False):
                second = runner.invoke(args=["seed"])
            self.assertEqual(second.exit_code, 0, second.output)
            self.assertIn("Seed skipped", second.output)
            with app.app_context():
                self.assertEqual(snapshot(), before)
                self.assertTrue(all(row[3] for row in before["user"]))
        finally:
            self._dispose_app(app)

    def test_seed_uses_fixed_default_password_and_allows_real_login(self):
        for env_override in (None, ""):
            with self.subTest(seed_password=env_override):
                app = self._make_isolated_app("isolated-seed-default-password-test")
                try:
                    runner = app.test_cli_runner()
                    patched_env = dict(os.environ)
                    if env_override is None:
                        patched_env.pop("SEED_PASSWORD", None)
                    else:
                        patched_env["SEED_PASSWORD"] = env_override
                    with mock.patch.dict(os.environ, patched_env, clear=True):
                        result = runner.invoke(args=["seed"])
                    self.assertEqual(result.exit_code, 0, result.output)
                    self.assertIn(f"Demo password: {DEFAULT_DEMO_PASSWORD}", result.output)

                    with app.app_context():
                        users = db.session.scalars(select(User).order_by(User.id)).all()
                        self.assertEqual(len(users), 9)
                        for user in users:
                            self.assertNotEqual(user.password_hash, DEFAULT_DEMO_PASSWORD)
                            self.assertTrue(user.check_password(DEFAULT_DEMO_PASSWORD))

                    client, response = self._login_as(app, "admin@example.com", DEFAULT_DEMO_PASSWORD)
                    self.assertEqual(response.status_code, 302)
                    # Staff land on the page they work in.
                    self.assertEqual(response.headers["Location"], "/admin/services")
                    home = client.get("/")
                    self.assertEqual(home.status_code, 200)
                    # The greeting moved into the shared header during the UI
                    # redesign, so assert the session plus the visible name
                    # instead of the old one-line copy.
                    self.assertIn("Demo Admin", home.get_data(as_text=True))
                    with client.session_transaction() as session:
                        self.assertIn("_user_id", session)
                finally:
                    self._dispose_app(app)

    def test_seed_supports_seed_password_env_override_and_rejects_invalid_values(self):
        custom_password = "TeamCustomPass!99"
        app = self._make_isolated_app("isolated-seed-custom-password-test")
        try:
            runner = app.test_cli_runner()
            with mock.patch.dict(os.environ, {"SEED_PASSWORD": custom_password}, clear=False):
                result = runner.invoke(args=["seed"])
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn(f"Demo password: {custom_password}", result.output)

            with app.app_context():
                users = db.session.scalars(select(User).order_by(User.id)).all()
                self.assertEqual(len(users), 9)
                for user in users:
                    self.assertNotEqual(user.password_hash, custom_password)
                    self.assertTrue(user.check_password(custom_password))
                    self.assertFalse(user.check_password(DEFAULT_DEMO_PASSWORD))

            client, response = self._login_as(app, "customer1@example.com", custom_password)
            self.assertEqual(response.status_code, 302)
            self.assertEqual(response.headers["Location"], "/")
            self.assertIn("Demo Customer 1", client.get("/").get_data(as_text=True))
            with client.session_transaction() as session:
                self.assertIn("_user_id", session)
        finally:
            self._dispose_app(app)

        for bad_value in ("short7!", "        ", "a" * 129):
            with self.subTest(bad_value=repr(bad_value)):
                bad_app = self._make_isolated_app("isolated-seed-bad-password-test")
                try:
                    bad_runner = bad_app.test_cli_runner()
                    with mock.patch.dict(os.environ, {"SEED_PASSWORD": bad_value}, clear=False):
                        bad_result = bad_runner.invoke(args=["seed"])
                    self.assertNotEqual(bad_result.exit_code, 0)
                    self.assertIn("SEED_PASSWORD", bad_result.output)
                    with bad_app.app_context():
                        self.assertEqual(inspect(db.engine).get_table_names(), [])
                finally:
                    self._dispose_app(bad_app)

    def test_seed_provides_d2_demo_data_for_cancel_window_and_today_booking(self):
        app = self._make_isolated_app("isolated-seed-d2-test")
        try:
            runner = app.test_cli_runner()
            with mock.patch.dict(os.environ, {"SEED_PASSWORD": ""}, clear=False):
                result = runner.invoke(args=["seed"])
            self.assertEqual(result.exit_code, 0, result.output)

            now = datetime.now().replace(second=0, microsecond=0)
            today = now.date()
            tomorrow = today + timedelta(days=1)

            with app.app_context():
                shift_dates = set(db.session.scalars(select(WorkingShift.work_date)).all())
                self.assertIn(today, shift_dates)
                self.assertIn(tomorrow, shift_dates)

                appointments = db.session.scalars(
                    select(Appointment).order_by(Appointment.starts_at)
                ).all()
                self.assertEqual(len(appointments), 2)
                soon, later = appointments
                self.assertGreater(soon.starts_at, now)
                # The seed never invents a night shift: when it runs outside
                # opening hours the "soon" booking moves to the 09:15 opening,
                # so the 2-hour demo only exists during the working day.
                if soon.starts_at <= now + timedelta(hours=2):
                    pass  # seeded inside the working day
                else:
                    self.assertEqual(soon.starts_at.time(), time(9, 15))
                self.assertGreater(later.starts_at, now + timedelta(hours=2))
                for appointment in appointments:
                    self.assertLessEqual(appointment.starts_at.date(), today + timedelta(days=30))
                soon_id, later_id = soon.id, later.id

            client, login_response = self._login_as(app, "customer1@example.com", DEFAULT_DEMO_PASSWORD)
            self.assertEqual(login_response.status_code, 302)

            page = client.get("/my-appointments")
            self.assertEqual(page.status_code, 200)
            body = page.get_data(as_text=True)
            self.assertIn(f'data-appointment-id="{soon_id}"', body)
            # Outside opening hours the "soon" booking sits at the 09:15 opening,
            # so the 2-hour cancel block only exists when the seed runs after it.
            soon_is_inside_window = soon.starts_at <= datetime.now() + timedelta(hours=2)
            self.assertIn(
                'data-can-cancel="false"' if soon_is_inside_window else 'data-can-cancel="true"',
                body,
            )
            self.assertIn('data-can-reschedule="true"', body)
            self.assertIn(f'data-appointment-id="{later_id}"', body)
            self.assertIn('data-can-cancel="true"', body)

            parser = _CsrfTokenParser()
            parser.feed(body)
            self.assertTrue(parser.token)

            if soon_is_inside_window:
                blocked = client.post(
                    f"/appointments/{soon_id}/cancel",
                    headers={"Accept": "application/json", "X-CSRFToken": parser.token},
                )
                self.assertEqual(blocked.status_code, 409)
                self.assertEqual(blocked.get_json()["error"], "CANCEL_WINDOW_CLOSED")

            allowed = client.post(
                f"/appointments/{later_id}/cancel",
                data={"csrf_token": parser.token},
            )
            self.assertEqual(allowed.status_code, 303)
            with app.app_context():
                # Either the cancel was refused, or it was never attempted, so
                # the "soon" booking is still confirmed in both cases.
                self.assertEqual(db.session.get(Appointment, soon_id).status, "confirmed")
                self.assertEqual(db.session.get(Appointment, later_id).status, "cancelled")
        finally:
            self._dispose_app(app)

        for fixed_now in (
            datetime(2030, 5, 1, 10, 0),
            datetime(2030, 5, 1, 19, 7),
            datetime(2030, 5, 1, 22, 45),
            datetime(2030, 5, 1, 23, 30),
        ):
            with self.subTest(fixed_now=fixed_now.isoformat()):
                clock_app = self._make_isolated_app("isolated-seed-clock-edge-test")
                try:
                    with clock_app.app_context():
                        db.create_all()
                        add_demo_data(
                            DEFAULT_DEMO_PASSWORD,
                            fixed_now.date() + timedelta(days=1),
                            now=fixed_now,
                        )
                        db.session.commit()
                        soon, later = db.session.scalars(
                            select(Appointment).order_by(Appointment.starts_at)
                        ).all()
                        self.assertGreater(soon.starts_at, fixed_now)
                        # Outside opening hours the booking waits for the 09:15
                        # opening, so the 2-hour demo only exists in the daytime.
                        if soon.starts_at > fixed_now + timedelta(hours=2):
                            self.assertEqual(soon.starts_at.time(), time(9, 15))
                        self.assertEqual(soon.starts_at.minute % 15, 0)
                        self.assertGreater(later.starts_at, fixed_now + timedelta(hours=2))
                        shifts = db.session.scalars(
                            select(WorkingShift).where(
                                WorkingShift.stylist_id == soon.stylist_id,
                                WorkingShift.work_date == soon.starts_at.date(),
                            )
                        ).all()
                        self.assertTrue(
                            any(
                                shift.start_time <= soon.starts_at.time()
                                and soon.ends_at.time() <= shift.end_time
                                for shift in shifts
                            )
                        )
                finally:
                    self._dispose_app(clock_app)

    def test_base_template_includes_stylesheet_and_role_appropriate_navigation(self):
        app = self._make_isolated_app("isolated-base-template-test")
        try:
            runner = app.test_cli_runner()
            with mock.patch.dict(os.environ, {"SEED_PASSWORD": ""}, clear=False):
                self.assertEqual(runner.invoke(args=["seed"]).exit_code, 0)

            anon = app.test_client()
            for path in ("/", "/auth/login", "/services"):
                html = anon.get(path).get_data(as_text=True)
                head, body = html.split("</head>", 1)
                self.assertIn('href="/static/css/app.css"', head)
                self.assertNotIn('href="/static/css/app.css"', body)
                self.assertNotIn('class="subnav"', body)
                self.assertIn('href="/services"', body)
                self.assertNotIn('href="/my-appointments"', body)
                self.assertNotIn('href="/staff/schedule"', body)
                self.assertNotIn('href="/admin/services"', body)
                self.assertNotIn('href="/admin/overview"', body)
                self.assertNotIn('href="/auth/accounts"', body)
                self.assertNotIn('href="/auth/staff"', body)

            customer_client, response = self._login_as(app, "customer1@example.com", DEFAULT_DEMO_PASSWORD)
            self.assertEqual(response.status_code, 302)
            for path in ("/", "/services", "/my-appointments"):
                html = customer_client.get(path).get_data(as_text=True)
                head, body = html.split("</head>", 1)
                self.assertIn('href="/static/css/app.css"', head)
                self.assertNotIn('href="/static/css/app.css"', body)
                self.assertNotIn('class="subnav"', body)
                self.assertIn('href="/services"', body)
                self.assertIn('href="/my-appointments"', body)
                self.assertNotIn('href="/staff/schedule"', body)
                self.assertNotIn('href="/admin/services"', body)
                self.assertNotIn('href="/admin/overview"', body)
                self.assertNotIn('href="/auth/accounts"', body)
                self.assertNotIn('href="/auth/staff"', body)

            stylist_client, response = self._login_as(app, "stylist1@example.com", DEFAULT_DEMO_PASSWORD)
            self.assertEqual(response.status_code, 302)
            stylist_home = stylist_client.get("/").get_data(as_text=True)
            self.assertIn('href="/services"', stylist_home)
            self.assertIn('href="/staff/schedule"', stylist_home)
            self.assertNotIn('href="/my-appointments"', stylist_home)
            self.assertNotIn('href="/admin/services"', stylist_home)
            self.assertNotIn('href="/admin/overview"', stylist_home)
            self.assertNotIn('href="/auth/accounts"', stylist_home)
            self.assertNotIn('href="/auth/staff"', stylist_home)
            stylist_schedule = stylist_client.get("/staff/schedule")
            self.assertEqual(stylist_schedule.status_code, 200)
            self.assertIn('href="/staff/schedule"', stylist_schedule.get_data(as_text=True))

            admin_client, response = self._login_as(app, "admin@example.com", DEFAULT_DEMO_PASSWORD)
            self.assertEqual(response.status_code, 302)
            admin_html = admin_client.get("/").get_data(as_text=True)
            self.assertIn('href="/services"', admin_html)
            self.assertIn('href="/admin/services"', admin_html)
            # The header used to duplicate the Appointments tab; it now appears
            # only inside the admin tabs, which is where the page lives.
            self.assertNotIn('href="/admin/overview"', admin_html)
            admin_tabs = admin_client.get("/admin/services").get_data(as_text=True)
            self.assertIn('href="/admin/overview"', admin_tabs)
            self.assertIn('href="/auth/accounts"', admin_html)
            self.assertIn('href="/auth/staff"', admin_html)
            self.assertNotIn('href="/my-appointments"', admin_html)
            self.assertNotIn('href="/staff/schedule"', admin_html)
        finally:
            self._dispose_app(app)

    def test_auth_forms_use_context_appropriate_copy_and_flash_styles(self):
        app = self._make_isolated_app("isolated-auth-form-copy-test")
        try:
            runner = app.test_cli_runner()
            with mock.patch.dict(os.environ, {"SEED_PASSWORD": ""}, clear=False):
                self.assertEqual(runner.invoke(args=["seed"]).exit_code, 0)

            admin_client, response = self._login_as(app, "admin@example.com", DEFAULT_DEMO_PASSWORD)
            self.assertEqual(response.status_code, 302)

            staff_page = admin_client.get("/auth/staff")
            self.assertEqual(staff_page.status_code, 200)
            staff_html = staff_page.get_data(as_text=True)
            self.assertIn("Staff account", staff_html)
            self.assertIn("Create a stylist account", staff_html)
            self.assertIn('href="/admin/services"', staff_html)
            self.assertNotIn("Already registered", staff_html)
            self.assertNotIn("Create an account to book and manage your own appointments.", staff_html)

            parser = _CsrfTokenParser()
            parser.feed(staff_html)
            self.assertTrue(parser.token)
            created = admin_client.post(
                "/auth/staff",
                data={
                    "csrf_token": parser.token,
                    "name": "Contract Stylist",
                    "email": "contract.stylist@example.com",
                    "password": DEFAULT_DEMO_PASSWORD,
                    "password_confirm": DEFAULT_DEMO_PASSWORD,
                },
                follow_redirects=True,
            )
            self.assertEqual(created.status_code, 200)
            created_html = created.get_data(as_text=True)
            self.assertIn('class="alert alert--ok"', created_html)
            self.assertIn("Stylist account created.", created_html)
            self.assertNotIn('class="auth-error"', created_html)

            guest = app.test_client()
            reg_page = guest.get("/auth/register")
            self.assertEqual(reg_page.status_code, 200)
            reg_parser = _CsrfTokenParser()
            reg_parser.feed(reg_page.get_data(as_text=True))
            self.assertTrue(reg_parser.token)
            registered = guest.post(
                "/auth/register",
                data={
                    "csrf_token": reg_parser.token,
                    "name": "Fresh Customer",
                    "email": "fresh.customer@example.com",
                    "password": DEFAULT_DEMO_PASSWORD,
                    "password_confirm": DEFAULT_DEMO_PASSWORD,
                },
                follow_redirects=True,
            )
            self.assertEqual(registered.status_code, 200)
            reg_done_html = registered.get_data(as_text=True)
            self.assertIn('class="alert alert--ok"', reg_done_html)
            self.assertIn("Congratulation ! Your account is ready, you can see your appointments below.", reg_done_html)
            self.assertIn("<h1>My appointments</h1>", reg_done_html)
            self.assertNotIn('class="auth-error"', reg_done_html)

            _, bad_login = self._login_as(app, "customer1@example.com", "WrongPassword!99")
            self.assertEqual(bad_login.status_code, 200)
            bad_login_html = bad_login.get_data(as_text=True)
            self.assertIn('class="auth-error"', bad_login_html)
            self.assertIn("The email or password is incorrect.", bad_login_html)
        finally:
            self._dispose_app(app)

    def test_seed_creates_multiple_workstations_allowing_parallel_stylist_bookings(self):
        app = self._make_isolated_app("isolated-seed-workstations-test")
        try:
            runner = app.test_cli_runner()
            with mock.patch.dict(os.environ, {"SEED_PASSWORD": ""}, clear=False):
                self.assertEqual(runner.invoke(args=["seed"]).exit_code, 0)

            with app.app_context():
                stations = db.session.scalars(
                    select(Workstation).order_by(Workstation.workstation_type, Workstation.label)
                ).all()
                chairs = [ws.label for ws in stations if ws.workstation_type == "chair"]
                colours = [ws.label for ws in stations if ws.workstation_type == "colour"]
                self.assertEqual(chairs, [f"Chair {i}" for i in range(1, 6)])
                self.assertEqual(colours, [f"Perm & Dye Station {i}" for i in range(1, 4)])
                haircut = db.session.scalar(select(Service).where(Service.name == "Haircut"))
                stylist1 = db.session.scalar(select(User).where(User.email == "stylist1@example.com"))
                stylist2 = db.session.scalar(select(User).where(User.email == "stylist2@example.com"))
                service_id, s1_id, s2_id = haircut.id, stylist1.id, stylist2.id

            admin_client, res = self._login_as(app, "admin@example.com", DEFAULT_DEMO_PASSWORD)
            self.assertEqual(res.status_code, 302)
            ws_page = admin_client.get("/admin/workstations")
            self.assertEqual(ws_page.status_code, 200)
            ws_html = ws_page.get_data(as_text=True)
            for label in (
                "Chair 1", "Chair 2", "Chair 3", "Chair 4", "Chair 5",
                "Perm &amp; Dye Station 1", "Perm &amp; Dye Station 2", "Perm &amp; Dye Station 3",
            ):
                self.assertIn(label, ws_html)

            # Both stylists can take a Haircut at the exact same slot on separate chairs.
            target_day = (datetime.now().date() + timedelta(days=2)).isoformat()
            c1, r1 = self._login_as(app, "customer1@example.com", DEFAULT_DEMO_PASSWORD)
            c2, r2 = self._login_as(app, "customer2@example.com", DEFAULT_DEMO_PASSWORD)
            self.assertEqual((r1.status_code, r2.status_code), (302, 302))

            for client, stylist_id in ((c1, s1_id), (c2, s2_id)):
                book_page = client.get(f"/book?service_id={service_id}&stylist_id={stylist_id}")
                self.assertEqual(book_page.status_code, 200)
                parser = _CsrfTokenParser()
                parser.feed(book_page.get_data(as_text=True))
                self.assertTrue(parser.token)
                booked = client.post(
                    "/book",
                    data={
                        "csrf_token": parser.token,
                        "service_id": str(service_id),
                        "stylist_id": str(stylist_id),
                        "date": target_day,
                        "start": "10:00",
                    },
                )
                self.assertEqual(booked.status_code, 303)

            with app.app_context():
                target_start = datetime.combine(datetime.now().date() + timedelta(days=2), time(10, 0))
                parallel_appts = db.session.scalars(
                    select(Appointment).where(Appointment.starts_at == target_start)
                ).all()
                self.assertEqual(len(parallel_appts), 2)
                self.assertEqual(len({appt.workstation_id for appt in parallel_appts}), 2)
        finally:
            self._dispose_app(app)

    def test_seed_provides_four_services_six_stylists_and_balanced_skills(self):
        app = self._make_isolated_app("isolated-seed-services-stylists-test")
        try:
            runner = app.test_cli_runner()
            with mock.patch.dict(os.environ, {"SEED_PASSWORD": ""}, clear=False):
                self.assertEqual(runner.invoke(args=["seed"]).exit_code, 0)

            with app.app_context():
                services = {
                    s.name: (s.duration_minutes, s.price_minor, s.required_workstation_type)
                    for s in db.session.scalars(select(Service)).all()
                }
                self.assertEqual(
                    services,
                    {
                        "Haircut": (30, 2500, "chair"),
                        "Colouring": (60, 6000, "colour"),
                        "Perm": (60, 8500, "colour"),
                        "Facial": (45, 3500, "chair"),
                    },
                )
                stylists = db.session.scalars(
                    select(User).where(User.role == "stylist").order_by(User.email)
                ).all()
                self.assertEqual(
                    [s.email for s in stylists],
                    [f"stylist{i}@example.com" for i in range(1, 7)],
                )
                skills_by_email = {}
                for stylist in stylists:
                    names = sorted(
                        db.session.scalars(
                            select(Service.name)
                            .join(StaffService, StaffService.service_id == Service.id)
                            .where(StaffService.stylist_id == stylist.id)
                        ).all()
                    )
                    skills_by_email[stylist.email] = names
                    self.assertGreaterEqual(len(names), 2)
                self.assertEqual(
                    [email for email, names in skills_by_email.items() if len(names) == 4],
                    ["stylist1@example.com"],
                )
                self.assertEqual(skills_by_email["stylist2@example.com"], ["Colouring", "Haircut", "Perm"])
                self.assertEqual(skills_by_email["stylist3@example.com"], ["Facial", "Haircut"])
                self.assertEqual(skills_by_email["stylist4@example.com"], ["Colouring", "Perm"])
                self.assertEqual(skills_by_email["stylist5@example.com"], ["Colouring", "Haircut"])
                self.assertEqual(skills_by_email["stylist6@example.com"], ["Facial", "Perm"])

                perm = db.session.scalar(select(Service).where(Service.name == "Perm"))
                facial = db.session.scalar(select(Service).where(Service.name == "Facial"))
                stylist6 = db.session.scalar(select(User).where(User.email == "stylist6@example.com"))
                perm_id, facial_id, stylist6_id = perm.id, facial.id, stylist6.id

            # Public catalogue displays all 4 services, their 4 photos, and Perm & Dye station copy.
            anon = app.test_client()
            services_html = anon.get("/services").get_data(as_text=True)
            self.assertIn('data-service-count="4"', services_html)
            for name in ("Haircut", "Colouring", "Perm", "Facial"):
                self.assertIn(name, services_html)
                img_path = f"/static/img/service-{name.lower()}.jpg"
                self.assertIn(img_path, services_html)
                img_resp = anon.get(img_path)
                self.assertEqual(img_resp.status_code, 200)
                img_resp.close()
            self.assertIn("Perm &amp; Dye station", services_html)
            self.assertNotIn("Colouring station", services_html)

            # Perm detail page lists only the 4 Perm-qualified stylists and renders its photo.
            perm_html = anon.get(f"/services/{perm_id}").get_data(as_text=True)
            self.assertIn("/static/img/service-perm.jpg", perm_html)
            for expected_name in ("Demo Stylist 1", "Demo Stylist 2", "Demo Stylist 4", "Demo Stylist 6"):
                self.assertIn(expected_name, perm_html)
            for excluded_name in ("Demo Stylist 3", "Demo Stylist 5"):
                self.assertNotIn(excluded_name, perm_html)

            # Booking 45-minute Facial with stylist6 succeeds and allocates 3 chair cells.
            c2, r2 = self._login_as(app, "customer2@example.com", DEFAULT_DEMO_PASSWORD)
            self.assertEqual(r2.status_code, 302)
            target_day = (datetime.now().date() + timedelta(days=2)).isoformat()
            book_page = c2.get(f"/book?service_id={facial_id}&stylist_id={stylist6_id}")
            self.assertEqual(book_page.status_code, 200)
            parser = _CsrfTokenParser()
            parser.feed(book_page.get_data(as_text=True))
            self.assertTrue(parser.token)
            booked = c2.post(
                "/book",
                data={
                    "csrf_token": parser.token,
                    "service_id": str(facial_id),
                    "stylist_id": str(stylist6_id),
                    "date": target_day,
                    "start": "10:00",
                },
            )
            self.assertEqual(booked.status_code, 303)
            with app.app_context():
                appt = db.session.scalar(
                    select(Appointment).where(Appointment.service_id == facial_id)
                )
                self.assertIsNotNone(appt)
                self.assertEqual(appt.workstation.workstation_type, "chair")
                self.assertEqual(appt.agreed_price_minor, 3500)
                cells = db.session.scalars(
                    select(SlotAllocation).where(SlotAllocation.appointment_id == appt.id)
                ).all()
                self.assertEqual(len(cells), 3)
        finally:
            self._dispose_app(app)

    def test_perm_and_dye_display_labels_in_admin_and_staff_views(self):
        app = self._make_isolated_app("isolated-perm-dye-labels-test")
        try:
            runner = app.test_cli_runner()
            with mock.patch.dict(os.environ, {"SEED_PASSWORD": ""}, clear=False):
                self.assertEqual(runner.invoke(args=["seed"]).exit_code, 0)

            admin_client, res = self._login_as(app, "admin@example.com", DEFAULT_DEMO_PASSWORD)
            self.assertEqual(res.status_code, 302)
            services_html = admin_client.get("/admin/services").get_data(as_text=True)
            self.assertIn("Perm &amp; Dye", services_html)
            self.assertIn("Chair", services_html)

            for form_path in ("/admin/services/new", "/admin/workstations/new"):
                with self.subTest(path=form_path):
                    form_html = admin_client.get(form_path).get_data(as_text=True)
                    self.assertIn('value="colour"', form_html)
                    self.assertIn("Perm &amp; Dye", form_html)

            # Staff schedule displays Perm & Dye #<id> for a colour-station booking.
            with app.app_context():
                appt = db.session.scalar(
                    select(Appointment)
                    .join(Service, Appointment.service_id == Service.id)
                    .where(Service.name == "Colouring")
                )
                appt_date = appt.starts_at.date().isoformat()
                ws_id = appt.workstation_id

            stylist_client, s_res = self._login_as(app, "stylist1@example.com", DEFAULT_DEMO_PASSWORD)
            self.assertEqual(s_res.status_code, 302)
            day_html = stylist_client.get(f"/staff/schedule?date={appt_date}").get_data(as_text=True)
            self.assertIn(f"Perm &amp; Dye #{ws_id}", day_html)
        finally:
            self._dispose_app(app)

    def test_admin_services_hides_add_button_but_keeps_new_route(self):
        app = self._make_isolated_app("isolated-hide-add-service-btn-test")
        try:
            runner = app.test_cli_runner()
            with mock.patch.dict(os.environ, {"SEED_PASSWORD": ""}, clear=False):
                self.assertEqual(runner.invoke(args=["seed"]).exit_code, 0)

            admin_client, res = self._login_as(app, "admin@example.com", DEFAULT_DEMO_PASSWORD)
            self.assertEqual(res.status_code, 302)

            services_html = admin_client.get("/admin/services").get_data(as_text=True)
            self.assertNotIn("Add a service", services_html)
            self.assertNotIn('href="/admin/services/new"', services_html)

            # Route remains reachable directly.
            self.assertEqual(admin_client.get("/admin/services/new").status_code, 200)

            # Other admin list pages keep their Add buttons visible.
            for path, expected_href in (
                ("/admin/staff-services", "/admin/staff-services/new"),
                ("/admin/workstations", "/admin/workstations/new"),
                ("/admin/shifts", "/admin/shifts/new"),
                ("/admin/unavailability", "/admin/unavailability/new"),
            ):
                with self.subTest(path=path):
                    page_html = admin_client.get(path).get_data(as_text=True)
                    self.assertIn(f'href="{expected_href}"', page_html)
        finally:
            self._dispose_app(app)

    def test_add_staff_service_excludes_full_skill_stylist_and_existing_pairs(self):
        app = self._make_isolated_app("isolated-staff-service-filter-test")
        try:
            runner = app.test_cli_runner()
            with mock.patch.dict(os.environ, {"SEED_PASSWORD": ""}, clear=False):
                self.assertEqual(runner.invoke(args=["seed"]).exit_code, 0)

            admin_client, res = self._login_as(app, "admin@example.com", DEFAULT_DEMO_PASSWORD)
            self.assertEqual(res.status_code, 302)

            page = admin_client.get("/admin/staff-services/new")
            self.assertEqual(page.status_code, 200)
            body = page.get_data(as_text=True)

            stylist_select = re.search(
                r'<select[^>]*id="stylist_id"[^>]*>(.*?)</select>', body, re.DOTALL
            )
            service_select = re.search(
                r'<select[^>]*id="service_id"[^>]*>(.*?)</select>', body, re.DOTALL
            )
            self.assertIsNotNone(stylist_select)
            self.assertIsNotNone(service_select)

            # Demo Stylist 1 already offers all 4 services and must not be listed.
            self.assertNotIn("Demo Stylist 1", stylist_select.group(1))
            for idx in range(2, 7):
                self.assertIn(f"Demo Stylist {idx}", stylist_select.group(1))

            # Demo Stylist 2 (first remaining) only lacks Facial.
            service_labels = re.findall(r"<option[^>]*>([^<]+)</option>", service_select.group(1))
            self.assertEqual(service_labels, ["Facial"])

            # Embedded JSON map matches the exact unlinked pairs for every stylist.
            map_match = re.search(r'data-missing-services="([^"]+)"', body)
            self.assertIsNotNone(map_match)
            missing_map = json.loads(html.unescape(map_match.group(1)))
            with app.app_context():
                stylists = {
                    u.email: str(u.id)
                    for u in db.session.scalars(select(User).where(User.role == "stylist")).all()
                }
                self.assertNotIn(stylists["stylist1@example.com"], missing_map)
                self.assertEqual(
                    [item["name"] for item in missing_map[stylists["stylist2@example.com"]]],
                    ["Facial"],
                )
                self.assertEqual(
                    [item["name"] for item in missing_map[stylists["stylist3@example.com"]]],
                    ["Colouring", "Perm"],
                )
                self.assertEqual(
                    [item["name"] for item in missing_map[stylists["stylist6@example.com"]]],
                    ["Colouring", "Haircut"],
                )

                # Assigning every remaining pair shows the empty state cleanly.
                all_services = db.session.scalars(select(Service)).all()
                existing = set(
                    db.session.execute(
                        select(StaffService.stylist_id, StaffService.service_id)
                    ).all()
                )
                for uid_str in stylists.values():
                    uid = int(uid_str)
                    for service in all_services:
                        if (uid, service.id) not in existing:
                            db.session.add(StaffService(stylist_id=uid, service_id=service.id))
                db.session.commit()

            empty_html = admin_client.get("/admin/staff-services/new").get_data(as_text=True)
            self.assertIn("Every stylist is already assigned to every service.", empty_html)
            self.assertNotIn('id="stylist_id"', empty_html)
        finally:
            self._dispose_app(app)

    def test_admin_saves_redirect_303_with_ok_flash(self):
        app = self._make_isolated_app("isolated-admin-save-flash-test")
        try:
            runner = app.test_cli_runner()
            with mock.patch.dict(os.environ, {"SEED_PASSWORD": ""}, clear=False):
                self.assertEqual(runner.invoke(args=["seed"]).exit_code, 0)

            admin_client, res = self._login_as(app, "admin@example.com", DEFAULT_DEMO_PASSWORD)
            self.assertEqual(res.status_code, 302)

            def form_token(path):
                resp = admin_client.get(path)
                self.assertEqual(resp.status_code, 200)
                parser = _CsrfTokenParser()
                parser.feed(resp.get_data(as_text=True))
                self.assertTrue(parser.token)
                return parser.token

            with app.app_context():
                haircut = db.session.scalar(select(Service).where(Service.name == "Haircut"))
                facial = db.session.scalar(select(Service).where(Service.name == "Facial"))
                stylist2 = db.session.scalar(select(User).where(User.email == "stylist2@example.com"))
                haircut_id, facial_id, stylist2_id = haircut.id, facial.id, stylist2.id
                next_ws_id = (db.session.scalar(select(db.func.max(Workstation.id))) or 0) + 1
                next_shift_id = (db.session.scalar(select(db.func.max(WorkingShift.id))) or 0) + 1
                next_unavail_id = (db.session.scalar(select(db.func.max(Unavailability.id))) or 0) + 1

            # 1. Edit service
            token = form_token(f"/admin/services/{haircut_id}/edit")
            r_srv = admin_client.post(
                f"/admin/services/{haircut_id}/edit",
                data={
                    "csrf_token": token,
                    "id": str(haircut_id),
                    "name": "Haircut",
                    "description": "Wash, cut, and finish.",
                    "price_minor": "2500",
                    "duration_minutes": "30",
                    "required_workstation_type": "chair",
                },
            )
            self.assertEqual(r_srv.status_code, 303)
            srv_list = admin_client.get(r_srv.headers["Location"]).get_data(as_text=True)
            self.assertIn('class="alert alert--ok"', srv_list)
            self.assertIn("Haircut", srv_list)

            # 2. Add staff skill
            token = form_token("/admin/staff-services/new")
            r_skill = admin_client.post(
                "/admin/staff-services/add",
                data={
                    "csrf_token": token,
                    "stylist_id": str(stylist2_id),
                    "service_id": str(facial_id),
                },
            )
            self.assertEqual(r_skill.status_code, 303)
            skill_list = admin_client.get(r_skill.headers["Location"]).get_data(as_text=True)
            self.assertIn('class="alert alert--ok"', skill_list)
            self.assertIn("Facial", skill_list)

            # 3. Add workstation + toggle workstation
            token = form_token("/admin/workstations/new")
            r_ws = admin_client.post(
                f"/admin/workstations/{next_ws_id}/add",
                data={
                    "csrf_token": token,
                    "id": str(next_ws_id),
                    "label": "Chair 6",
                    "workstation_type": "chair",
                },
            )
            self.assertEqual(r_ws.status_code, 303)
            ws_list = admin_client.get(r_ws.headers["Location"]).get_data(as_text=True)
            self.assertIn('class="alert alert--ok"', ws_list)
            self.assertIn("Chair 6", ws_list)

            r_toggle = admin_client.post(
                f"/admin/workstations/{next_ws_id}/toggle",
                headers={"X-CSRFToken": token, "Accept": "application/json"},
            )
            self.assertEqual(r_toggle.status_code, 200)
            ws_after_toggle = admin_client.get("/admin/workstations").get_data(as_text=True)
            self.assertIn('class="alert alert--ok"', ws_after_toggle)
            self.assertIn("disabled", ws_after_toggle)

            # 4. Add shift
            token = form_token("/admin/shifts/new")
            future_day = (datetime.now().date() + timedelta(days=12)).isoformat()
            r_shift = admin_client.post(
                f"/admin/shifts/{next_shift_id}/add",
                data={
                    "csrf_token": token,
                    "id": str(next_shift_id),
                    "stylist_id": str(stylist2_id),
                    "work_date": future_day,
                    "start_time": "09:00",
                    "end_time": "17:00",
                },
            )
            self.assertEqual(r_shift.status_code, 303)
            shift_list = admin_client.get(r_shift.headers["Location"]).get_data(as_text=True)
            self.assertIn('class="alert alert--ok"', shift_list)
            self.assertIn("Working shift added.", shift_list)

            # 5. Add unavailability
            token = form_token("/admin/unavailability/new")
            r_unavail = admin_client.post(
                f"/admin/unavailability/{next_unavail_id}/add",
                data={
                    "csrf_token": token,
                    "id": str(next_unavail_id),
                    "stylist_id": str(stylist2_id),
                    "starts_at": f"{future_day}T12:00",
                    "ends_at": f"{future_day}T13:00",
                    "reason": "break",
                },
            )
            self.assertEqual(r_unavail.status_code, 303)
            unavail_list = admin_client.get(r_unavail.headers["Location"]).get_data(as_text=True)
            self.assertIn('class="alert alert--ok"', unavail_list)
            self.assertIn("Unavailability added.", unavail_list)
        finally:
            self._dispose_app(app)


class ResponseContractTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app({
            "TESTING": True,
            "SECRET_KEY": "isolated-response-contract-test",
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
        })
        with self.app.app_context():
            db.create_all()
            self.addCleanup(db.engine.dispose)

        @self.app.get("/_test/error/<int:code>")
        def trigger_http_error(code):
            abort(code)

        @self.app.get("/_test/protected")
        def protected_stub():
            abort(401)

        self.client = self.app.test_client()

    def test_api_paths_always_return_json_even_without_accept_header(self):
        html_accept = {"Accept": "text/html,application/xhtml+xml"}

        unauthed_slots = self.client.get("/api/slots", headers=html_accept)
        self.assertEqual(unauthed_slots.status_code, 401)
        self.assertEqual(unauthed_slots.mimetype, "application/json")
        self.assertEqual(
            unauthed_slots.get_json(),
            {
                "error": "AUTH_REQUIRED",
                "message": "Authentication is required.",
                "login_url": "/auth/login",
            },
        )

        missing_api = self.client.get("/api/does-not-exist", headers=html_accept)
        self.assertEqual(missing_api.status_code, 404)
        self.assertEqual(missing_api.mimetype, "application/json")
        self.assertEqual(missing_api.get_json()["error"], "NOT_FOUND")

    def test_wants_json_recognizes_xhr_json_body_and_accept_header(self):
        for label, headers in (
            ("accept", {"Accept": "application/json"}),
            ("xhr", {"X-Requested-With": "XMLHttpRequest"}),
            ("json_content_type", {"Content-Type": "application/json"}),
        ):
            with self.subTest(trigger=label):
                res = self.client.get("/_test/missing-json-route", headers=headers)
                self.assertEqual(res.status_code, 404)
                self.assertEqual(res.mimetype, "application/json")
                self.assertEqual(res.get_json()["error"], "NOT_FOUND")

        json_post_missing = self.client.post("/_test/missing-json-route", json={"probe": True})
        self.assertEqual(json_post_missing.status_code, 404)
        self.assertEqual(json_post_missing.mimetype, "application/json")
        self.assertEqual(json_post_missing.get_json()["error"], "NOT_FOUND")

        json_post_no_csrf = self.client.post("/auth/login", json={"email": "a@example.com"})
        self.assertEqual(json_post_no_csrf.status_code, 400)
        self.assertEqual(json_post_no_csrf.mimetype, "application/json")
        self.assertEqual(json_post_no_csrf.get_json()["error"], "CSRF_FAILED")

        browser_missing = self.client.get("/_test/missing-html-route", headers={"Accept": "text/html"})
        self.assertEqual(browser_missing.status_code, 404)
        self.assertEqual(browser_missing.mimetype, "text/html")

    def test_html_http_errors_render_styled_error_pages_with_exact_status_codes(self):
        for status_code in (400, 403, 404, 405, 409, 429):
            with self.subTest(status=status_code):
                res = self.client.get(
                    f"/_test/error/{status_code}",
                    headers={"Accept": "text/html"},
                )
                self.assertEqual(res.status_code, status_code)
                self.assertEqual(res.mimetype, "text/html")
                html = res.get_data(as_text=True)
                self.assertIn('class="error-page"', html)
                self.assertIn('href="/static/css/app.css"', html)
                self.assertNotIn("Traceback", html)

        get_logout = self.client.get("/auth/logout", headers={"Accept": "text/html"})
        self.assertEqual(get_logout.status_code, 405)
        self.assertIn('class="error-page"', get_logout.get_data(as_text=True))

    def test_html_csrf_error_renders_dedicated_expired_form_template(self):
        response = self.client.post(
            "/auth/login",
            data={"email": "customer1@example.com", "password": "SalonDemo123!"},
            headers={"Accept": "text/html"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.mimetype, "text/html")
        html = response.get_data(as_text=True)
        self.assertIn("Request expired", html)
        self.assertIn('href="/auth/login"', html)
        self.assertNotIn("Traceback", html)

    def test_json_http_errors_use_stable_error_codes_and_never_leak_internals(self):
        expected = [
            (400, "BAD_REQUEST"),
            (401, "AUTH_REQUIRED"),
            (403, "FORBIDDEN"),
            (404, "NOT_FOUND"),
            (405, "METHOD_NOT_ALLOWED"),
            (409, "CONFLICT"),
            (429, "RATE_LIMITED"),
        ]
        headers = {"Accept": "application/json"}
        for status_code, error_code in expected:
            with self.subTest(status=status_code):
                res = self.client.get(f"/_test/error/{status_code}", headers=headers)
                self.assertEqual(res.status_code, status_code)
                self.assertEqual(res.mimetype, "application/json")
                payload = res.get_json()
                self.assertEqual(payload["error"], error_code)
                self.assertTrue(payload["message"])
                self.assertNotIn("Traceback", res.get_data(as_text=True))

    def test_unhandled_500_exception_hides_traceback_and_sql_in_both_html_and_json(self):
        app = create_app({
            "TESTING": False,
            "PROPAGATE_EXCEPTIONS": False,
            "SECRET_KEY": "isolated-500-contract-test",
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
        })
        app.logger.disabled = True
        try:
            with app.app_context():
                db.create_all()

            @app.get("/_test/boom")
            def html_boom():
                raise RuntimeError("secret SQL sqlite:///salon.sqlite3 failure")

            @app.get("/api/_test/boom")
            def api_boom():
                raise RuntimeError("secret SQL sqlite:///salon.sqlite3 failure")

            client = app.test_client()

            html_res = client.get("/_test/boom", headers={"Accept": "text/html"})
            self.assertEqual(html_res.status_code, 500)
            self.assertEqual(html_res.mimetype, "text/html")
            html_body = html_res.get_data(as_text=True)
            self.assertIn('class="error-page"', html_body)
            for forbidden in ("secret SQL", "salon.sqlite3", "RuntimeError", "Traceback"):
                self.assertNotIn(forbidden, html_body)

            json_res = client.get("/api/_test/boom")
            self.assertEqual(json_res.status_code, 500)
            self.assertEqual(json_res.mimetype, "application/json")
            self.assertEqual(
                json_res.get_json(),
                {"error": "SERVER_ERROR", "message": "An unexpected server error occurred."},
            )
            for forbidden in ("secret SQL", "salon.sqlite3", "RuntimeError", "Traceback"):
                self.assertNotIn(forbidden, json_res.get_data(as_text=True))
        finally:
            with app.app_context():
                db.session.remove()
                db.engine.dispose()
