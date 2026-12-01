"""End-to-end cross-role integration tests across all wired blueprints (Role B).

Every test runs real HTTP requests through the fully wired Flask application
(``auth``, ``slots_api``, ``customer``, ``staff``, ``admin``) against an
isolated in-memory SQLite database seeded with ``flask seed``.
"""

from datetime import datetime, time, timedelta
from html.parser import HTMLParser
import os
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from sqlalchemy import select

from app import create_app
from models import (
    Appointment,
    Service,
    SlotAllocation,
    StaffService,
    User,
    WorkingShift,
    Workstation,
    db,
)
from seed import DEFAULT_DEMO_PASSWORD


class _CsrfParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.token = None

    def handle_starttag(self, tag, attrs):
        if self.token is not None:
            return
        fields = dict(attrs)
        if tag == "input" and fields.get("name") == "csrf_token":
            self.token = fields.get("value")
        elif tag == "meta" and fields.get("name") == "csrf-token":
            self.token = fields.get("content")


class EndToEndIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app({
            "TESTING": True,
            "SECRET_KEY": "isolated-e2e-integration-test",
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
        })
        runner = self.app.test_cli_runner()
        with mock.patch.dict(os.environ, {"SEED_PASSWORD": ""}, clear=False):
            result = runner.invoke(args=["seed"])
        self.assertEqual(result.exit_code, 0, result.output)
        self.addCleanup(self._cleanup_db)

    def _cleanup_db(self):
        with self.app.app_context():
            db.session.remove()
            db.engine.dispose()

    def _csrf_token(self, client, path):
        page = client.get(path)
        self.assertEqual(page.status_code, 200, f"GET {path} returned {page.status_code}")
        parser = _CsrfParser()
        parser.feed(page.get_data(as_text=True))
        self.assertTrue(parser.token, f"Missing CSRF token on {path}")
        return parser.token

    def _login(self, email, password=DEFAULT_DEMO_PASSWORD, *, next_path=None):
        client = self.app.test_client()
        login_url = f"/auth/login?next={next_path}" if next_path else "/auth/login"
        token = self._csrf_token(client, login_url)
        response = client.post(
            login_url,
            data={"csrf_token": token, "email": email, "password": password},
        )
        return client, response

    def test_full_new_customer_journey_register_book_reschedule_and_cancel(self):
        # 1. Public registration with password confirmation -> signed in, on My appointments.
        client = self.app.test_client()
        reg_token = self._csrf_token(client, "/auth/register")
        reg = client.post(
            "/auth/register",
            data={
                "csrf_token": reg_token,
                "name": "Journey Customer",
                "email": "journey.customer@example.com",
                "password": DEFAULT_DEMO_PASSWORD,
                "password_confirm": DEFAULT_DEMO_PASSWORD,
            },
            follow_redirects=True,
        )
        self.assertEqual(reg.status_code, 200)
        self.assertIn("Congratulation ! Your account is ready", reg.get_data(as_text=True))
        self.assertIn("<h1>My appointments</h1>", reg.get_data(as_text=True))

        # Registration signed the customer in, so leave before signing in again.
        client.post("/auth/logout", data={"csrf_token": self._csrf_token(client, "/")})

        # 2. Sign in and browse public catalogue + service detail.
        login_token = self._csrf_token(client, "/auth/login")
        signed_in = client.post(
            "/auth/login",
            data={
                "csrf_token": login_token,
                "email": "journey.customer@example.com",
                "password": DEFAULT_DEMO_PASSWORD,
            },
        )
        self.assertEqual(signed_in.status_code, 302)

        with self.app.app_context():
            haircut = db.session.scalar(select(Service).where(Service.name == "Haircut"))
            stylist1 = db.session.scalar(select(User).where(User.email == "stylist1@example.com"))
            service_id, stylist_id = haircut.id, stylist1.id

        self.assertEqual(client.get("/services").status_code, 200)
        detail = client.get(f"/services/{service_id}")
        self.assertEqual(detail.status_code, 200)
        self.assertIn("Demo Stylist 1", detail.get_data(as_text=True))

        # 3. Fetch live availability on a clean working day (today + 2 days).
        target_day = (datetime.now().date() + timedelta(days=2)).isoformat()
        slots_res = client.get(
            f"/api/slots?service_id={service_id}&stylist_id={stylist_id}&date={target_day}"
        )
        self.assertEqual(slots_res.status_code, 200)
        slots_payload = slots_res.get_json()
        self.assertIn("10:00", slots_payload["slots"])
        self.assertIn("14:00", slots_payload["slots"])

        # 4. Book 10:00 -> 303 PRG redirect to /my-appointments?booked=<id>.
        book_token = self._csrf_token(
            client, f"/book?service_id={service_id}&stylist_id={stylist_id}"
        )
        created = client.post(
            "/book",
            data={
                "csrf_token": book_token,
                "service_id": str(service_id),
                "stylist_id": str(stylist_id),
                "date": target_day,
                "start": "10:00",
            },
        )
        self.assertEqual(created.status_code, 303)
        parsed = urlsplit(created.headers["Location"])
        self.assertEqual(parsed.path, "/my-appointments")
        booked_id = int(parse_qs(parsed.query)["booked"][0])

        # Slot 10:00 is now occupied on /api/slots.
        after_book = client.get(
            f"/api/slots?service_id={service_id}&stylist_id={stylist_id}&date={target_day}"
        ).get_json()
        self.assertNotIn("10:00", after_book["slots"])

        # 5. Reschedule from 10:00 to 14:00 using reschedule-mode /api/slots.
        resched_slots = client.get(
            f"/api/slots?appointment_id={booked_id}&date={target_day}"
        )
        self.assertEqual(resched_slots.status_code, 200)
        self.assertIn("14:00", resched_slots.get_json()["slots"])

        resched_token = self._csrf_token(client, f"/appointments/{booked_id}/reschedule")
        moved = client.post(
            f"/appointments/{booked_id}/reschedule",
            data={"csrf_token": resched_token, "date": target_day, "start": "14:00"},
        )
        self.assertEqual(moved.status_code, 303)
        self.assertEqual(moved.headers["Location"], "/my-appointments")

        after_move = client.get(
            f"/api/slots?service_id={service_id}&stylist_id={stylist_id}&date={target_day}"
        ).get_json()
        self.assertIn("10:00", after_move["slots"])
        self.assertNotIn("14:00", after_move["slots"])

        # 6. Cancel releases 14:00 immediately while preserving appointment history.
        cancel_token = self._csrf_token(client, "/my-appointments")
        cancelled = client.post(
            f"/appointments/{booked_id}/cancel",
            data={"csrf_token": cancel_token},
        )
        self.assertEqual(cancelled.status_code, 303)

        after_cancel = client.get(
            f"/api/slots?service_id={service_id}&stylist_id={stylist_id}&date={target_day}"
        ).get_json()
        self.assertIn("14:00", after_cancel["slots"])
        with self.app.app_context():
            appt = db.session.get(Appointment, booked_id)
            self.assertEqual(appt.status, "cancelled")
            remaining_slots = db.session.scalars(
                select(SlotAllocation).where(SlotAllocation.appointment_id == booked_id)
            ).all()
            self.assertEqual(remaining_slots, [])

    def test_competing_customers_conflict_preserves_winner_and_rejects_loser(self):
        client1, res1 = self._login("customer1@example.com")
        client2, res2 = self._login("customer2@example.com")
        self.assertEqual((res1.status_code, res2.status_code), (302, 302))

        with self.app.app_context():
            colouring = db.session.scalar(select(Service).where(Service.name == "Colouring"))
            stylist1 = db.session.scalar(select(User).where(User.email == "stylist1@example.com"))
            service_id, stylist_id = colouring.id, stylist1.id

        target_day = (datetime.now().date() + timedelta(days=2)).isoformat()
        book_path = f"/book?service_id={service_id}&stylist_id={stylist_id}"
        token1 = self._csrf_token(client1, book_path)
        token2 = self._csrf_token(client2, book_path)

        # Both customers saw 10:00 open; customer1 submits first and wins.
        winner = client1.post(
            "/book",
            data={
                "csrf_token": token1,
                "service_id": str(service_id),
                "stylist_id": str(stylist_id),
                "date": target_day,
                "start": "10:00",
            },
        )
        self.assertEqual(winner.status_code, 303)
        winner_id = int(parse_qs(urlsplit(winner.headers["Location"]).query)["booked"][0])

        # Customer2 submits the exact same time -> 409 SLOT_TAKEN (JSON + HTML).
        loser_json = client2.post(
            "/book",
            data={
                "csrf_token": token2,
                "service_id": str(service_id),
                "stylist_id": str(stylist_id),
                "date": target_day,
                "start": "10:00",
            },
            headers={"Accept": "application/json"},
        )
        self.assertEqual(loser_json.status_code, 409)
        self.assertEqual(loser_json.get_json()["error"], "SLOT_TAKEN")

        # Partial overlap (10:30 for a 60-minute service) also conflicts cleanly.
        overlap_json = client2.post(
            "/book",
            data={
                "csrf_token": token2,
                "service_id": str(service_id),
                "stylist_id": str(stylist_id),
                "date": target_day,
                "start": "10:30",
            },
            headers={"Accept": "application/json"},
        )
        self.assertEqual(overlap_json.status_code, 409)
        self.assertEqual(overlap_json.get_json()["error"], "SLOT_TAKEN")

        with self.app.app_context():
            slots = db.session.scalars(
                select(SlotAllocation).where(SlotAllocation.appointment_id == winner_id)
            ).all()
            self.assertEqual(len(slots), 4)
            customer2 = db.session.scalar(select(User).where(User.email == "customer2@example.com"))
            customer2_appts = db.session.scalars(
                select(Appointment).where(Appointment.customer_id == customer2.id)
            ).all()
            self.assertEqual(customer2_appts, [])

    def test_cross_role_visibility_appointment_consistent_across_customer_stylist_and_admin(self):
        # Create a deterministic appointment on today's date so this check never depends on clock hour.
        with self.app.app_context():
            customer2 = db.session.scalar(select(User).where(User.email == "customer2@example.com"))
            stylist1 = db.session.scalar(select(User).where(User.email == "stylist1@example.com"))
            haircut = db.session.scalar(select(Service).where(Service.name == "Haircut"))
            chair = db.session.scalar(select(Workstation).where(Workstation.workstation_type == "chair"))
            starts_at = datetime.combine(datetime.now().date(), time(11, 0))
            appt = Appointment(
                customer_id=customer2.id,
                stylist_id=stylist1.id,
                service_id=haircut.id,
                workstation_id=chair.id,
                starts_at=starts_at,
                ends_at=starts_at + timedelta(minutes=haircut.duration_minutes),
                agreed_price_minor=haircut.price_minor,
                status="confirmed",
            )
            db.session.add(appt)
            db.session.commit()
            appt_id = appt.id

        cust2_client, _ = self._login("customer2@example.com")
        cust2_html = cust2_client.get("/my-appointments").get_data(as_text=True)
        self.assertIn(f'data-appointment-id="{appt_id}"', cust2_html)
        self.assertIn("Demo Stylist 1", cust2_html)

        cust1_client, _ = self._login("customer1@example.com")
        cust1_html = cust1_client.get("/my-appointments").get_data(as_text=True)
        self.assertNotIn(f'data-appointment-id="{appt_id}"', cust1_html)

        stylist1_client, _ = self._login("stylist1@example.com")
        stylist1_page = stylist1_client.get("/staff/schedule")
        self.assertEqual(stylist1_page.status_code, 200)
        self.assertIn("Demo Customer 2", stylist1_page.get_data(as_text=True))

        admin_client, _ = self._login("admin@example.com")
        overview_page = admin_client.get("/admin/overview")
        self.assertEqual(overview_page.status_code, 200)
        overview_html = overview_page.get_data(as_text=True)
        self.assertIn("Demo Customer 2", overview_html)
        self.assertIn("Demo Stylist 1", overview_html)

    def test_admin_account_lifecycle_integrates_with_booking_and_cancellation(self):
        # 1. Admin creates a brand-new stylist via /auth/staff.
        admin_client, res = self._login("admin@example.com")
        self.assertEqual(res.status_code, 302)
        staff_token = self._csrf_token(admin_client, "/auth/staff")
        created_staff = admin_client.post(
            "/auth/staff",
            data={
                "csrf_token": staff_token,
                "name": "Lifecycle Stylist",
                "email": "lifecycle.stylist@example.com",
                "password": DEFAULT_DEMO_PASSWORD,
                "password_confirm": DEFAULT_DEMO_PASSWORD,
            },
        )
        self.assertEqual(created_staff.status_code, 302)

        # Grant skill and a working shift for today + 3 days.
        target_day = datetime.now().date() + timedelta(days=3)
        with self.app.app_context():
            stylist = db.session.scalar(
                select(User).where(User.email == "lifecycle.stylist@example.com")
            )
            haircut = db.session.scalar(select(Service).where(Service.name == "Haircut"))
            db.session.add_all([
                StaffService(stylist_id=stylist.id, service_id=haircut.id),
                WorkingShift(
                    stylist_id=stylist.id,
                    work_date=target_day,
                    start_time=time(9, 0),
                    end_time=time(17, 0),
                ),
            ])
            db.session.commit()
            stylist_id, service_id = stylist.id, haircut.id

        # 2. New stylist signs in and views their schedule.
        stylist_client, s_res = self._login("lifecycle.stylist@example.com")
        self.assertEqual(s_res.status_code, 302)
        self.assertEqual(stylist_client.get("/staff/schedule").status_code, 200)

        # 3. Customer books an appointment with the new stylist.
        customer_client, c_res = self._login("customer2@example.com")
        self.assertEqual(c_res.status_code, 302)
        book_token = self._csrf_token(
            customer_client, f"/book?service_id={service_id}&stylist_id={stylist_id}"
        )
        booked = customer_client.post(
            "/book",
            data={
                "csrf_token": book_token,
                "service_id": str(service_id),
                "stylist_id": str(stylist_id),
                "date": target_day.isoformat(),
                "start": "11:00",
            },
        )
        self.assertEqual(booked.status_code, 303)
        appt_id = int(parse_qs(urlsplit(booked.headers["Location"]).query)["booked"][0])

        # 4. Admin tries to deactivate stylist while future confirmed booking exists -> 409.
        accounts_token = self._csrf_token(admin_client, "/auth/accounts")
        blocked = admin_client.post(
            f"/auth/accounts/{stylist_id}/toggle",
            headers={"Accept": "application/json", "X-CSRFToken": accounts_token},
        )
        self.assertEqual(blocked.status_code, 409)
        self.assertEqual(blocked.get_json()["error"], "AFFECTED_APPOINTMENTS")
        self.assertEqual(blocked.get_json()["affected_appointment_ids"], [appt_id])
        self.assertEqual(stylist_client.get("/staff/schedule").status_code, 200)

        # 5. Customer cancels -> admin deactivation now succeeds (303).
        cancel_token = self._csrf_token(customer_client, "/my-appointments")
        self.assertEqual(
            customer_client.post(
                f"/appointments/{appt_id}/cancel",
                data={"csrf_token": cancel_token},
            ).status_code,
            303,
        )
        deactivated = admin_client.post(
            f"/auth/accounts/{stylist_id}/toggle",
            data={"csrf_token": accounts_token},
        )
        self.assertEqual(deactivated.status_code, 303)

        # 6. Stylist session is immediately revoked, booking page hides them, history persists.
        revoked = stylist_client.get("/staff/schedule")
        self.assertEqual(revoked.status_code, 302)
        self.assertEqual(urlsplit(revoked.headers["Location"]).path, "/auth/login")

        service_html = customer_client.get(f"/services/{service_id}").get_data(as_text=True)
        self.assertNotIn("Lifecycle Stylist", service_html)
        self.assertEqual(
            customer_client.get(f"/book?service_id={service_id}&stylist_id={stylist_id}").status_code,
            404,
        )
        with self.app.app_context():
            history = db.session.get(Appointment, appt_id)
            self.assertIsNotNone(history)
            self.assertEqual(history.status, "cancelled")
            self.assertEqual(history.stylist_id, stylist_id)

    def test_role_access_matrix_enforced_across_all_wired_blueprints(self):
        anon = self.app.test_client()
        self.assertEqual(anon.get("/services").status_code, 200)
        for protected in (
            "/my-appointments",
            "/staff/schedule",
            "/admin/services",
            "/admin/overview",
            "/auth/accounts",
            "/auth/staff",
        ):
            with self.subTest(role="anon", path=protected):
                res = anon.get(protected)
                self.assertEqual(res.status_code, 302)
                loc = urlsplit(res.headers["Location"])
                self.assertEqual(loc.path, "/auth/login")
                self.assertEqual(parse_qs(loc.query)["next"], [protected])

        api_anon = anon.get("/api/slots")
        self.assertEqual(api_anon.status_code, 401)
        self.assertEqual(api_anon.get_json()["error"], "AUTH_REQUIRED")

        role_expectations = {
            "customer1@example.com": {
                "/my-appointments": 200,
                "/staff/schedule": 403,
                "/admin/services": 403,
                "/admin/overview": 403,
                "/auth/accounts": 403,
                "/auth/staff": 403,
            },
            "stylist1@example.com": {
                "/my-appointments": 403,
                "/api/slots": 403,
                "/staff/schedule": 200,
                "/admin/services": 403,
                "/admin/overview": 403,
                "/auth/accounts": 403,
                "/auth/staff": 403,
            },
            "admin@example.com": {
                "/my-appointments": 403,
                "/api/slots": 403,
                "/staff/schedule": 403,
                "/admin/services": 200,
                "/admin/overview": 200,
                "/auth/accounts": 200,
                "/auth/staff": 200,
            },
        }
        for email, checks in role_expectations.items():
            client, login_res = self._login(email)
            self.assertEqual(login_res.status_code, 302)
            for path, expected_status in checks.items():
                with self.subTest(email=email, path=path):
                    self.assertEqual(client.get(path).status_code, expected_status)

    def test_login_next_round_trip_and_logout_clears_session_with_no_store(self):
        client = self.app.test_client()
        redirected = client.get("/my-appointments")
        self.assertEqual(redirected.status_code, 302)
        login_target = redirected.headers["Location"]
        self.assertEqual(login_target, "/auth/login?next=/my-appointments")

        token = self._csrf_token(client, login_target)
        logged_in = client.post(
            login_target,
            data={
                "csrf_token": token,
                "email": "customer1@example.com",
                "password": DEFAULT_DEMO_PASSWORD,
            },
        )
        self.assertEqual(logged_in.status_code, 302)
        self.assertEqual(logged_in.headers["Location"], "/my-appointments")

        page = client.get("/my-appointments")
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.headers.get("Cache-Control"), "no-store")
        self.assertEqual(page.headers.get("X-Frame-Options"), "DENY")

        logout_token = self._csrf_token(client, "/my-appointments")
        out = client.post("/auth/logout", data={"csrf_token": logout_token})
        self.assertEqual(out.status_code, 302)
        self.assertEqual(out.headers["Location"], "/")
        self.assertEqual(client.get("/my-appointments").status_code, 302)

    def test_wired_homepage_opening_hours_and_no_secret_leakage_across_roles(self):
        anon = self.app.test_client()
        home_html = anon.get("/").get_data(as_text=True)
        self.assertIn("09:00", home_html)
        self.assertIn("17:00", home_html)
        self.assertNotIn("password_hash", home_html)
        self.assertNotIn(DEFAULT_DEMO_PASSWORD, home_html)

        admin_client, _ = self._login("admin@example.com")
        for path in ("/auth/accounts", "/admin/services", "/admin/overview"):
            with self.subTest(path=path):
                body = admin_client.get(path).get_data(as_text=True)
                self.assertNotIn("password_hash", body)
                self.assertNotIn("scrypt:", body)
                self.assertNotIn(DEFAULT_DEMO_PASSWORD, body)
