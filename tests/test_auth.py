"""Request-level checks for Role B's account and access rules."""

from datetime import datetime, timedelta
from html.parser import HTMLParser
import unittest
from urllib.parse import parse_qs, urlencode, urlsplit

from flask import abort
from flask_login import current_user
from sqlalchemy import select

from app import create_app
from auth import require_appointment_access, roles_required
from models import Appointment, Service, User, Workstation, db


DEMO_PASSWORD = "CourseTestOnly!42"


class CsrfFieldParser(HTMLParser):
    token = None

    def handle_starttag(self, tag, attrs):
        if tag == "input":
            fields = dict(attrs)
            if fields.get("name") == "csrf_token":
                self.token = fields.get("value")


class AuthenticationTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app({
            "TESTING": True,
            "SECRET_KEY": "isolated-auth-test",
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
        })
        with self.app.app_context():
            db.create_all()
            self.addCleanup(db.engine.dispose)

        @self.app.get("/_test/session")
        @roles_required("customer", "stylist", "admin")
        def session_view():
            return {"role": current_user.role}

        @self.app.get("/_test/appointment")
        @roles_required("customer", "stylist", "admin")
        def appointment_view():
            # Test harness for the shared record permission check used by future routes.
            require_appointment_access(self.appointment)
            return "", 204

        @self.app.get("/_test/json/protected")
        @roles_required("customer")
        def json_protected_view():
            return {"role": current_user.role}

        @self.app.post("/_test/json/write")
        @roles_required("customer")
        def json_write_view():
            return {"saved": True}

        @self.app.get("/_test/json/conflict")
        def json_conflict_view():
            abort(409)

        @self.app.get("/_test/json/server-error")
        def json_server_error_view():
            abort(500)

        self.client = self.app.test_client()

    def _add_user(self, name, role):
        email = name.lower().replace(" ", ".") + "@example.com"
        with self.app.app_context():
            user = User(name=name, email=email, role=role)
            user.set_password(DEMO_PASSWORD)
            db.session.add(user)
            db.session.commit()
            return user.id, email

    def _post_form(self, path, *, form_path=None, **fields):
        page = self.client.get(form_path or path)
        self.assertEqual(page.status_code, 200)
        parser = CsrfFieldParser()
        parser.feed(page.get_data(as_text=True))
        self.assertTrue(parser.token, f"Missing CSRF form field on {form_path or path}")
        return self.client.post(path, data={"csrf_token": parser.token, **fields})

    def _login(self, email, password=DEMO_PASSWORD):
        return self._post_form("/auth/login", email=email, password=password)

    def test_registration_always_creates_customer_and_login_and_logout_work(self):
        email = "new.customer@example.com"
        registration = self._post_form(
            "/auth/register", name="New Customer", email="NEW.CUSTOMER@example.com",
            password=DEMO_PASSWORD, password_confirm=DEMO_PASSWORD, role="admin",
        )
        self.assertEqual(registration.status_code, 302)
        with self.app.app_context():
            user = db.session.scalars(select(User)).one()
            self.assertEqual(user.email, email)
            self.assertEqual(user.role, "customer")
            self.assertNotEqual(user.password_hash, DEMO_PASSWORD)
            self.assertTrue(user.check_password(DEMO_PASSWORD))

        self.assertEqual(self._login(email, "wrong-password").status_code, 200)
        self.assertEqual(self.client.get("/_test/session").status_code, 302)
        self.assertEqual(self._login(email).status_code, 302)
        self.assertEqual(self.client.get("/_test/session").get_json(), {"role": "customer"})

        self.assertEqual(self.client.get("/auth/logout").status_code, 405)
        self.assertEqual(self._post_form("/auth/logout", form_path="/").status_code, 302)
        self.assertEqual(self.client.get("/_test/session").status_code, 302)

    def test_duplicate_registration_preserves_existing_user(self):
        user_id, email = self._add_user("Original", "customer")
        response = self._post_form(
            "/auth/register", name="Replacement", email=email.upper(),
            password=DEMO_PASSWORD, password_confirm=DEMO_PASSWORD
        )
        self.assertEqual(response.status_code, 200)
        with self.app.app_context():
            user = db.session.scalars(select(User)).one()
            self.assertEqual((user.id, user.name), (user_id, "Original"))

    def test_missing_and_invalid_csrf_tokens_are_rejected(self):
        _, email = self._add_user("Customer", "customer")
        login_data = {"email": email, "password": DEMO_PASSWORD}
        self.assertEqual(self.client.post("/auth/login", data=login_data).status_code, 400)
        self.assertEqual(
            self.client.post("/auth/login", data={**login_data, "csrf_token": "invalid"}).status_code,
            400,
        )
        self.assertEqual(self.client.get("/_test/session").status_code, 302)

        self.assertEqual(self._login(email).status_code, 302)
        self.assertEqual(self.client.post("/auth/logout").status_code, 400)
        self.assertEqual(self.client.get("/_test/session").status_code, 200)

    def test_only_admin_can_create_staff_account(self):
        _, customer_email = self._add_user("Customer", "customer")
        _, admin_email = self._add_user("Admin", "admin")
        staff_email = "new.stylist@example.com"
        staff_data = {
            "name": "New Stylist", "email": staff_email, "password": DEMO_PASSWORD, "role": "admin",
        }
        self.assertEqual(self.client.get("/auth/staff").status_code, 302)
        self.assertEqual(self._login(customer_email).status_code, 302)
        self.assertEqual(self.client.get("/auth/staff").status_code, 403)
        self.assertEqual(self._post_form("/auth/staff", form_path="/", **staff_data).status_code, 403)
        with self.app.app_context():
            self.assertIsNone(db.session.scalar(select(User).where(User.email == staff_email)))

        self.client = self.app.test_client()
        self.assertEqual(self._login(admin_email).status_code, 302)
        self.assertEqual(self._post_form("/auth/staff", **staff_data).status_code, 302)
        with self.app.app_context():
            self.assertEqual(db.session.scalars(select(User).where(User.email == staff_email)).one().role, "stylist")

    def test_appointment_access_checks_customer_and_stylist_ownership(self):
        customer_id, customer_email = self._add_user("Customer", "customer")
        _, other_customer_email = self._add_user("Other Customer", "customer")
        stylist_id, stylist_email = self._add_user("Stylist", "stylist")
        _, other_stylist_email = self._add_user("Other Stylist", "stylist")
        _, admin_email = self._add_user("Admin", "admin")
        self.appointment = Appointment(customer_id=customer_id, stylist_id=stylist_id)

        for email, status in [
            (customer_email, 204), (other_customer_email, 403),
            (stylist_email, 204), (other_stylist_email, 403),
            (admin_email, 204),
        ]:
            with self.subTest(email=email):
                self.client = self.app.test_client()
                self.assertEqual(self._login(email).status_code, 302)
                self.assertEqual(self.client.get("/_test/appointment").status_code, status)

    def test_deactivation_revokes_session_and_blocks_login(self):
        user_id, email = self._add_user("Customer", "customer")
        self.assertEqual(self._login(email).status_code, 302)
        self.assertEqual(self.client.get("/_test/session").status_code, 200)

        with self.app.app_context():
            db.session.get(User, user_id).is_active = False
            db.session.commit()

        self.assertEqual(self.client.get("/_test/session").status_code, 302)
        self.assertEqual(self._login(email).status_code, 200)
        self.assertEqual(self.client.get("/_test/session").status_code, 302)

    def test_json_authentication_and_csrf_errors_have_stable_contract(self):
        _, email = self._add_user("Json Customer", "customer")
        headers = {"Accept": "application/json"}
        response = self.client.get("/_test/json/protected?from=availability", headers=headers)
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.mimetype, "application/json")
        payload = response.get_json()
        self.assertEqual(payload["error"], "AUTH_REQUIRED")
        self.assertIn("message", payload)
        self.assertEqual(urlsplit(payload["login_url"]).path, "/auth/login")
        self.assertEqual(urlsplit(payload["login_url"]).query, "")

        # Use a real login-page token so these writes reach authentication,
        # rather than being rejected by the CSRF middleware first.
        login_page = self.client.get("/auth/login")
        parser = CsrfFieldParser()
        parser.feed(login_page.get_data(as_text=True))
        self.assertTrue(parser.token)
        json_write = self.client.post(
            "/_test/json/write", data={"csrf_token": parser.token}, headers=headers
        )
        self.assertEqual(json_write.status_code, 401)
        self.assertEqual(json_write.get_json()["error"], "AUTH_REQUIRED")
        self.assertEqual(urlsplit(json_write.get_json()["login_url"]).path, "/auth/login")
        self.assertEqual(urlsplit(json_write.get_json()["login_url"]).query, "")

        html_write = self.client.post("/_test/json/write", data={"csrf_token": parser.token})
        self.assertEqual(html_write.status_code, 302)
        self.assertEqual(urlsplit(html_write.headers["Location"]).path, "/auth/login")
        self.assertEqual(urlsplit(html_write.headers["Location"]).query, "")

        self.assertEqual(self._login(email).status_code, 302)
        valid = self.client.get("/_test/json/protected", headers=headers)
        self.assertEqual(valid.status_code, 200)
        self.assertEqual(valid.get_json(), {"role": "customer"})

        csrf = self.client.post("/_test/json/write", data={}, headers=headers)
        self.assertEqual(csrf.status_code, 400)
        self.assertEqual(csrf.mimetype, "application/json")
        self.assertEqual(csrf.get_json(), {
            "error": "CSRF_FAILED",
            "message": "The CSRF token is missing, invalid, or expired.",
            "fields": {"csrf_token": "missing, invalid, or expired"},
        })
        self.assertEqual(self.client.get("/_test/json/protected", headers=headers).status_code, 200)

    def test_json_role_and_record_denials_keep_the_current_403_contract(self):
        customer_id, _ = self._add_user("Owner", "customer")
        _, other_customer_email = self._add_user("Other Json Customer", "customer")
        stylist_id, stylist_email = self._add_user("Json Stylist", "stylist")
        self.appointment = Appointment(customer_id=customer_id, stylist_id=stylist_id)
        headers = {"Accept": "application/json"}

        self.assertEqual(self._login(stylist_email).status_code, 302)
        role_denied = self.client.get("/_test/json/protected", headers=headers)
        self.assertEqual(role_denied.status_code, 403)
        self.assertEqual(role_denied.mimetype, "application/json")
        self.assertEqual(role_denied.get_json()["error"], "FORBIDDEN")

        self.client = self.app.test_client()
        self.assertEqual(self._login(other_customer_email).status_code, 302)
        record_denied = self.client.get("/_test/appointment", headers=headers)
        self.assertEqual(record_denied.status_code, 403)
        self.assertEqual(record_denied.mimetype, "application/json")
        self.assertEqual(record_denied.get_json()["error"], "FORBIDDEN")

        for path, status, code in [
            ("/api/not-implemented", 404, "NOT_FOUND"),
            ("/_test/json/conflict", 409, "CONFLICT"),
            ("/_test/json/server-error", 500, "SERVER_ERROR"),
        ]:
            with self.subTest(path=path):
                response = self.client.get(path, headers=headers)
                self.assertEqual(response.status_code, status)
                self.assertEqual(response.mimetype, "application/json")
                self.assertEqual(response.get_json()["error"], code)
                self.assertIn("message", response.get_json())
                self.assertNotIn("Traceback", response.get_data(as_text=True))

    def test_login_next_redirect_is_limited_to_local_paths(self):
        _, email = self._add_user("Next Customer", "customer")
        protected_get = self.client.get("/_test/session?from=html")
        self.assertEqual(protected_get.status_code, 302)
        login_destination = urlsplit(protected_get.headers["Location"])
        self.assertEqual(login_destination.path, "/auth/login")
        self.assertEqual(
            parse_qs(login_destination.query),
            {"next": ["/_test/session?from=html"]},
        )
        cases = [
            ("/staff/schedule?date=2030-01-02", True),
            ("https://evil.example/", False),
            ("//evil.example/", False),
            ("/\\evil.example", False),
            ("/%2Fevil.example", False),
            ("/%2e%2e//evil.example", False),
        ]
        for target, allowed in cases:
            with self.subTest(target=target):
                self.client = self.app.test_client()
                login_path = "/auth/login?" + urlencode({"next": target})
                response = self._post_form(
                    login_path, form_path=login_path, email=email, password=DEMO_PASSWORD
                )
                self.assertEqual(response.status_code, 302)
                location = urlsplit(response.headers["Location"])
                if allowed:
                    expected = urlsplit(target)
                    self.assertEqual(location.path, expected.path)
                    self.assertEqual(location.query, expected.query)
                else:
                    self.assertEqual(location.path, "/")
                    self.assertNotIn("evil.example", response.headers["Location"])

    def _add_booking_record(self, customer_id, stylist_id, *, starts_at, status="confirmed"):
        with self.app.app_context():
            service = Service(
                name="Cut",
                description="Standard cut",
                price_minor=2500,
                duration_minutes=30,
                required_workstation_type="chair",
            )
            workstation = Workstation(label="Chair 1", workstation_type="chair")
            db.session.add_all([service, workstation])
            db.session.flush()
            appointment = Appointment(
                customer_id=customer_id,
                stylist_id=stylist_id,
                service_id=service.id,
                workstation_id=workstation.id,
                starts_at=starts_at,
                ends_at=starts_at + timedelta(minutes=30),
                agreed_price_minor=2500,
                status=status,
            )
            db.session.add(appointment)
            db.session.commit()
            return appointment.id

    def test_only_admin_can_view_and_filter_accounts(self):
        _, customer_email = self._add_user("Customer One", "customer")
        _, stylist_email = self._add_user("Stylist One", "stylist")
        _, admin_email = self._add_user("Admin One", "admin")

        self.assertEqual(self.client.get("/auth/accounts").status_code, 302)
        anon_json = self.client.get("/auth/accounts", headers={"Accept": "application/json"})
        self.assertEqual(anon_json.status_code, 401)
        self.assertEqual(anon_json.get_json()["error"], "AUTH_REQUIRED")

        for non_admin_email in (customer_email, stylist_email):
            with self.subTest(email=non_admin_email):
                self.client = self.app.test_client()
                self.assertEqual(self._login(non_admin_email).status_code, 302)
                self.assertEqual(self.client.get("/auth/accounts").status_code, 403)
                denied_json = self.client.get("/auth/accounts", headers={"Accept": "application/json"})
                self.assertEqual(denied_json.status_code, 403)
                self.assertEqual(denied_json.get_json()["error"], "FORBIDDEN")

        self.client = self.app.test_client()
        self.assertEqual(self._login(admin_email).status_code, 302)
        html_page = self.client.get("/auth/accounts")
        self.assertEqual(html_page.status_code, 200)
        body = html_page.get_data(as_text=True)
        self.assertIn(customer_email, body)
        self.assertIn(stylist_email, body)
        self.assertIn(admin_email, body)

        stylists_only = self.client.get(
            "/auth/accounts?role=stylist", headers={"Accept": "application/json"}
        )
        self.assertEqual(stylists_only.status_code, 200)
        payload = stylists_only.get_json()
        self.assertEqual(payload["role"], "stylist")
        self.assertEqual(len(payload["accounts"]), 1)
        self.assertEqual(payload["accounts"][0]["email"], stylist_email)
        self.assertNotIn("password_hash", payload["accounts"][0])
        self.assertNotIn("password", payload["accounts"][0])

        bad_html = self.client.get("/auth/accounts?role=owner")
        self.assertEqual(bad_html.status_code, 400)
        bad_json = self.client.get(
            "/auth/accounts?role=owner", headers={"Accept": "application/json"}
        )
        self.assertEqual(bad_json.status_code, 400)
        self.assertEqual(bad_json.get_json()["error"], "VALIDATION_FAILED")

    def test_admin_can_deactivate_and_reactivate_customer_preserving_history(self):
        customer_id, customer_email = self._add_user("Booked Customer", "customer")
        stylist_id, _ = self._add_user("Assigned Stylist", "stylist")
        _, admin_email = self._add_user("Admin User", "admin")
        appointment_id = self._add_booking_record(
            customer_id,
            stylist_id,
            starts_at=datetime.now().replace(second=0, microsecond=0) - timedelta(days=1),
            status="completed",
        )

        # Customer signs in on a separate client session.
        customer_client = self.app.test_client()
        login_page = customer_client.get("/auth/login")
        login_parser = CsrfFieldParser()
        login_parser.feed(login_page.get_data(as_text=True))
        self.assertEqual(
            customer_client.post(
                "/auth/login",
                data={"csrf_token": login_parser.token, "email": customer_email, "password": DEMO_PASSWORD},
            ).status_code,
            302,
        )
        self.assertEqual(customer_client.get("/_test/session").status_code, 200)

        # Admin deactivates customer through the web form.
        self.assertEqual(self._login(admin_email).status_code, 302)
        deactivated = self._post_form(
            f"/auth/accounts/{customer_id}/toggle",
            form_path="/auth/accounts?role=customer",
            role="customer",
        )
        self.assertEqual(deactivated.status_code, 303)
        self.assertEqual(deactivated.headers["Location"], "/auth/accounts?role=customer")

        # Existing customer session is revoked immediately and appointment history remains intact.
        self.assertEqual(customer_client.get("/_test/session").status_code, 302)
        with self.app.app_context():
            self.assertFalse(db.session.get(User, customer_id).is_active)
            saved_appt = db.session.get(Appointment, appointment_id)
            self.assertIsNotNone(saved_appt)
            self.assertEqual(saved_appt.customer_id, customer_id)

        # Reactivating restores login ability.
        reactivated = self._post_form(
            f"/auth/accounts/{customer_id}/toggle",
            form_path="/auth/accounts",
        )
        self.assertEqual(reactivated.status_code, 303)
        self.assertEqual(reactivated.headers["Location"], "/auth/accounts")
        with self.app.app_context():
            self.assertTrue(db.session.get(User, customer_id).is_active)

        self.client = self.app.test_client()
        self.assertEqual(self._login(customer_email).status_code, 302)
        self.assertEqual(self.client.get("/_test/session").status_code, 200)

    def test_admin_cannot_deactivate_own_account(self):
        admin_id, admin_email = self._add_user("Self Admin", "admin")
        self.assertEqual(self._login(admin_email).status_code, 302)

        html_attempt = self._post_form(
            f"/auth/accounts/{admin_id}/toggle",
            form_path="/auth/accounts",
        )
        self.assertEqual(html_attempt.status_code, 409)
        self.assertIn("cannot deactivate your own admin account", html_attempt.get_data(as_text=True))

        page = self.client.get("/auth/accounts")
        parser = CsrfFieldParser()
        parser.feed(page.get_data(as_text=True))
        json_attempt = self.client.post(
            f"/auth/accounts/{admin_id}/toggle",
            headers={"Accept": "application/json", "X-CSRFToken": parser.token},
        )
        self.assertEqual(json_attempt.status_code, 409)
        self.assertEqual(json_attempt.get_json()["error"], "INVALID_STATE")
        with self.app.app_context():
            self.assertTrue(db.session.get(User, admin_id).is_active)

    def test_deactivating_stylist_with_future_confirmed_appointment_is_blocked(self):
        customer_id, _ = self._add_user("Future Customer", "customer")
        stylist_id, _ = self._add_user("Busy Stylist", "stylist")
        _, admin_email = self._add_user("Guard Admin", "admin")
        future_id = self._add_booking_record(
            customer_id,
            stylist_id,
            starts_at=datetime.now().replace(second=0, microsecond=0) + timedelta(days=2),
            status="confirmed",
        )

        self.assertEqual(self._login(admin_email).status_code, 302)
        html_blocked = self._post_form(
            f"/auth/accounts/{stylist_id}/toggle",
            form_path="/auth/accounts",
        )
        self.assertEqual(html_blocked.status_code, 409)
        self.assertIn(f"#{future_id}", html_blocked.get_data(as_text=True))

        page = self.client.get("/auth/accounts")
        parser = CsrfFieldParser()
        parser.feed(page.get_data(as_text=True))
        json_blocked = self.client.post(
            f"/auth/accounts/{stylist_id}/toggle",
            headers={"Accept": "application/json", "X-CSRFToken": parser.token},
        )
        self.assertEqual(json_blocked.status_code, 409)
        payload = json_blocked.get_json()
        self.assertEqual(payload["error"], "AFFECTED_APPOINTMENTS")
        self.assertEqual(payload["affected_appointment_ids"], [future_id])
        self.assertEqual(payload["count"], 1)
        with self.app.app_context():
            self.assertTrue(db.session.get(User, stylist_id).is_active)

        # Once the future booking is cancelled, deactivation succeeds.
        with self.app.app_context():
            db.session.get(Appointment, future_id).status = "cancelled"
            db.session.commit()

        allowed = self._post_form(
            f"/auth/accounts/{stylist_id}/toggle",
            form_path="/auth/accounts",
        )
        self.assertEqual(allowed.status_code, 303)
        with self.app.app_context():
            self.assertFalse(db.session.get(User, stylist_id).is_active)

    def test_toggle_account_enforces_csrf_method_role_and_not_found(self):
        target_id, customer_email = self._add_user("Target Customer", "customer")
        _, admin_email = self._add_user("Check Admin", "admin")

        self.assertEqual(self._login(customer_email).status_code, 302)
        self.assertEqual(
            self._post_form(f"/auth/accounts/{target_id}/toggle", form_path="/").status_code,
            403,
        )

        self.client = self.app.test_client()
        self.assertEqual(self._login(admin_email).status_code, 302)
        self.assertEqual(self.client.get(f"/auth/accounts/{target_id}/toggle").status_code, 405)

        no_csrf = self.client.post(
            f"/auth/accounts/{target_id}/toggle",
            headers={"Accept": "application/json"},
        )
        self.assertEqual(no_csrf.status_code, 400)
        self.assertEqual(no_csrf.get_json()["error"], "CSRF_FAILED")

        page = self.client.get("/auth/accounts")
        parser = CsrfFieldParser()
        parser.feed(page.get_data(as_text=True))
        missing = self.client.post(
            "/auth/accounts/99999/toggle",
            headers={"Accept": "application/json", "X-CSRFToken": parser.token},
        )
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.get_json()["error"], "NOT_FOUND")

    def test_accounts_json_toggle_returns_safe_payload_without_password_hash(self):
        target_id, target_email = self._add_user("Json Target", "customer")
        _, admin_email = self._add_user("Json Admin", "admin")
        self.assertEqual(self._login(admin_email).status_code, 302)

        page = self.client.get("/auth/accounts")
        parser = CsrfFieldParser()
        parser.feed(page.get_data(as_text=True))
        response = self.client.post(
            f"/auth/accounts/{target_id}/toggle",
            headers={"Accept": "application/json", "X-CSRFToken": parser.token},
        )
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["id"], target_id)
        self.assertEqual(payload["email"], target_email)
        self.assertFalse(payload["is_active"])
        self.assertNotIn("password_hash", payload)
        self.assertNotIn("password", payload)
