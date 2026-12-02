"""Request-level checks for Role B's account and access rules."""

from datetime import datetime, timedelta
from html.parser import HTMLParser
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlencode, urlsplit

from flask import abort
from flask_login import current_user
from sqlalchemy import select

from app import create_app
import auth
from auth import is_safe_next, require_appointment_access, roles_required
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
        self.assertEqual(urlsplit(registration.headers["Location"]).path, "/my-appointments")
        # Creating an account signs the customer in straight away.
        self.assertEqual(self.client.get("/_test/session").get_json(), {"role": "customer"})
        with self.app.app_context():
            user = db.session.scalars(select(User)).one()
            self.assertEqual(user.email, email)
            self.assertEqual(user.role, "customer")
            self.assertNotEqual(user.password_hash, DEMO_PASSWORD)
            self.assertTrue(user.check_password(DEMO_PASSWORD))

        # Registration already signed this customer in, so sign out first.
        self.assertEqual(self._post_form("/auth/logout", form_path="/").status_code, 302)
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
            "name": "New Stylist", "email": staff_email, "password": DEMO_PASSWORD,
            "password_confirm": DEMO_PASSWORD, "role": "admin",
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
        blocked = self._login(email)
        # The password is right, so the answer names the real reason.
        self.assertEqual(blocked.status_code, 403)
        self.assertIn("Deactivated", blocked.get_data(as_text=True))
        self.assertNotIn("The email or password is incorrect.", blocked.get_data(as_text=True))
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

    def test_security_headers_are_set_and_sensitive_responses_are_not_cached(self):
        _, email = self._add_user("Header Customer", "customer")

        for path in ("/", "/auth/login", "/services"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.headers.get("X-Content-Type-Options"), "nosniff")
                self.assertEqual(response.headers.get("X-Frame-Options"), "DENY")
                self.assertEqual(response.headers.get("Referrer-Policy"), "same-origin")

        login_page = self.client.get("/auth/login")
        self.assertEqual(login_page.headers.get("Cache-Control"), "no-store")

        static_css = self.client.get("/static/css/app.css")
        self.assertEqual(static_css.status_code, 200)
        self.assertEqual(static_css.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertNotEqual(static_css.headers.get("Cache-Control"), "no-store")
        static_css.close()

        api_denied = self.client.get("/api/slots")
        self.assertEqual(api_denied.status_code, 401)
        self.assertEqual(api_denied.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(api_denied.headers.get("X-Frame-Options"), "DENY")

        self.assertEqual(self._login(email).status_code, 302)
        authed = self.client.get("/_test/session")
        self.assertEqual(authed.status_code, 200)
        self.assertEqual(authed.headers.get("Cache-Control"), "no-store")

    def test_login_rate_limit_blocks_repeated_failures_and_recovers_after_window(self):
        _, email = self._add_user("Rate Limited", "customer")
        _, other_email = self._add_user("Unaffected User", "customer")
        self.app.config["LOGIN_RATE_LIMIT_MAX_ATTEMPTS"] = 3
        self.app.config["LOGIN_RATE_LIMIT_WINDOW_SECONDS"] = 60

        clock = [1000.0]
        with mock.patch.object(auth, "_monotonic_now", side_effect=lambda: clock[0]):
            for attempt in range(3):
                clock[0] += 1.0
                res = self._login(email, f"wrong-pass-{attempt}")
                self.assertEqual(res.status_code, 200)

            # Fourth attempt is throttled even with the correct password.
            clock[0] += 1.0
            blocked_html = self._login(email, DEMO_PASSWORD)
            self.assertEqual(blocked_html.status_code, 429)
            self.assertIn("Retry-After", blocked_html.headers)
            self.assertGreater(int(blocked_html.headers["Retry-After"]), 0)
            self.assertIn("Too many failed sign-in attempts", blocked_html.get_data(as_text=True))
            self.assertEqual(self.client.get("/_test/session").status_code, 302)

            # JSON caller receives structured 429 RATE_LIMITED with Retry-After.
            page = self.client.get("/auth/login")
            parser = CsrfFieldParser()
            parser.feed(page.get_data(as_text=True))
            blocked_json = self.client.post(
                "/auth/login",
                data={"csrf_token": parser.token, "email": email, "password": DEMO_PASSWORD},
                headers={"Accept": "application/json"},
            )
            self.assertEqual(blocked_json.status_code, 429)
            self.assertEqual(blocked_json.get_json()["error"], "RATE_LIMITED")
            self.assertGreater(blocked_json.get_json()["retry_after"], 0)
            self.assertIn("Retry-After", blocked_json.headers)

            # Another user from the same IP is not locked out.
            other_client = self.app.test_client()
            other_page = other_client.get("/auth/login")
            other_parser = CsrfFieldParser()
            other_parser.feed(other_page.get_data(as_text=True))
            other_login = other_client.post(
                "/auth/login",
                data={"csrf_token": other_parser.token, "email": other_email, "password": DEMO_PASSWORD},
            )
            self.assertEqual(other_login.status_code, 302)

            # Advancing past the window restores login for the original account.
            clock[0] += 65.0
            recovered = self._login(email, DEMO_PASSWORD)
            self.assertEqual(recovered.status_code, 302)
            self.assertEqual(self.client.get("/_test/session").status_code, 200)

    def test_successful_login_clears_previous_failed_attempts(self):
        _, email = self._add_user("Reset Counter", "customer")
        self.app.config["LOGIN_RATE_LIMIT_MAX_ATTEMPTS"] = 3
        self.app.config["LOGIN_RATE_LIMIT_WINDOW_SECONDS"] = 300

        self.assertEqual(self._login(email, "wrong-1").status_code, 200)
        self.assertEqual(self._login(email, "wrong-2").status_code, 200)
        self.assertEqual(self._login(email, DEMO_PASSWORD).status_code, 302)
        self.assertEqual(self._post_form("/auth/logout", form_path="/").status_code, 302)

        # Two more failures after a clean login stay below the limit of 3.
        self.assertEqual(self._login(email, "wrong-3").status_code, 200)
        self.assertEqual(self._login(email, "wrong-4").status_code, 200)
        self.assertEqual(self._login(email, DEMO_PASSWORD).status_code, 302)

    def test_registration_password_confirmation_mismatch_and_missing_are_rejected(self):
        missing_confirm = self._post_form(
            "/auth/register",
            name="Missing Confirm",
            email="missing.confirm@example.com",
            password=DEMO_PASSWORD,
        )
        self.assertEqual(missing_confirm.status_code, 200)

        mismatched = self._post_form(
            "/auth/register",
            name="Mismatch Customer",
            email="mismatch.customer@example.com",
            password=DEMO_PASSWORD,
            password_confirm="DifferentPass!99",
        )
        self.assertEqual(mismatched.status_code, 200)
        html = mismatched.get_data(as_text=True)
        self.assertIn("The passwords do not match.", html)
        self.assertIn(f'name="password" type="password"', html)
        self.assertNotIn('value="DifferentPass!99"', html)

        with self.app.app_context():
            self.assertEqual(db.session.scalars(select(User)).all(), [])

    def test_registration_enforces_password_name_and_email_boundaries(self):
        invalid_cases = [
            ("Short Pass", "short@example.com", "1234567"),
            ("Long Pass", "long@example.com", "a" * 129),
            ("N" * 101, "longname@example.com", DEMO_PASSWORD),
            ("Bad Email", "not-an-email", DEMO_PASSWORD),
        ]
        for name, email, password in invalid_cases:
            with self.subTest(email=email):
                res = self._post_form(
                    "/auth/register",
                    name=name,
                    email=email,
                    password=password,
                    password_confirm=password,
                )
                self.assertEqual(res.status_code, 200)

        with self.app.app_context():
            self.assertEqual(db.session.scalars(select(User)).all(), [])

        for label, password in (("min-8", "Abcd1234"), ("max-128", "P" * 128)):
            with self.subTest(label=label):
                self.client = self.app.test_client()
                res = self._post_form(
                    "/auth/register",
                    name=f"Valid {label}",
                    email=f"{label}@example.com",
                    password=password,
                    password_confirm=password,
                )
                self.assertEqual(res.status_code, 302)

    def test_login_rotates_session_and_deactivated_user_gets_json_401(self):
        user_id, email = self._add_user("Session User", "customer")
        with self.client.session_transaction() as sess:
            sess["pre_login_marker"] = "untrusted"

        self.assertEqual(self._login(email).status_code, 302)
        with self.client.session_transaction() as sess:
            self.assertNotIn("pre_login_marker", sess)
            self.assertIn("_user_id", sess)

        with self.app.app_context():
            db.session.get(User, user_id).is_active = False
            db.session.commit()

        api_res = self.client.get("/_test/json/protected", headers={"Accept": "application/json"})
        self.assertEqual(api_res.status_code, 401)
        payload = api_res.get_json()
        self.assertEqual(payload["error"], "AUTH_REQUIRED")
        self.assertEqual(payload["login_url"], "/auth/login")

    def test_is_safe_next_rejects_control_chars_double_encoding_and_relative_paths(self):
        self.assertTrue(is_safe_next("/my-appointments?booked=7"))
        self.assertTrue(is_safe_next("/appointments/12/reschedule"))
        for unsafe in (
            "",
            None,
            "admin/services",
            "//evil.example/path",
            "///evil.example",
            "/%252F%252Fevil.example",
            "/services/../admin",
            "/\r\nSet-Cookie:a=b",
            "/\x00/services",
            "javascript:alert(1)",
            "https://evil.example/login",
        ):
            with self.subTest(unsafe=unsafe):
                self.assertFalse(is_safe_next(unsafe))

    def test_auth_state_reports_anonymous_authenticated_and_mid_session_deactivation(self):
        user_id, email = self._add_user("State Customer", "customer")

        anon_res = self.client.get("/auth/state")
        self.assertEqual(anon_res.status_code, 200)
        self.assertEqual(anon_res.get_json(), {"authenticated": False, "active": True})

        self.assertEqual(self._login(email).status_code, 302)
        authed_res = self.client.get("/auth/state")
        self.assertEqual(authed_res.status_code, 200)
        authed_payload = authed_res.get_json()
        self.assertEqual(
            authed_payload,
            {
                "authenticated": True,
                "active": True,
                "name": "State Customer",
                "email": email,
            },
        )
        self.assertNotIn("password_hash", authed_payload)

        # Deactivating mid-session makes /auth/state report active=False with identity details.
        with self.app.app_context():
            db.session.get(User, user_id).is_active = False
            db.session.commit()

        blocked_res = self.client.get("/auth/state")
        self.assertEqual(blocked_res.status_code, 200)
        self.assertEqual(
            blocked_res.get_json(),
            {
                "authenticated": False,
                "active": False,
                "name": "State Customer",
                "email": email,
            },
        )

        # Reactivating clears the active=False warning (and a logged-out session
        # carrying only blocked_account_id falls back to anonymous active=True).
        with self.app.app_context():
            db.session.get(User, user_id).is_active = True
            db.session.commit()

        recovered_res = self.client.get("/auth/state")
        self.assertEqual(recovered_res.status_code, 200)
        self.assertTrue(recovered_res.get_json()["active"])

        with self.client.session_transaction() as sess:
            sess.pop("_user_id", None)
            sess["blocked_account_id"] = user_id

        cleared_res = self.client.get("/auth/state")
        self.assertEqual(cleared_res.status_code, 200)
        self.assertEqual(cleared_res.get_json(), {"authenticated": False, "active": True})

    def test_auth_state_reports_unauthenticated_after_logout_and_idle_expiry(self):
        _, email = self._add_user("Idle Customer", "customer")
        self.assertEqual(self._login(email).status_code, 302)
        self.assertTrue(self.client.get("/auth/state").get_json()["authenticated"])

        self.assertEqual(self._post_form("/auth/logout", form_path="/").status_code, 302)
        self.assertEqual(
            self.client.get("/auth/state").get_json(),
            {"authenticated": False, "active": True},
        )

        # Log in with normal 2h lifetime, then expire the permanent session window.
        expired_app = create_app({
            "TESTING": True,
            "SECRET_KEY": "isolated-idle-expiry-test",
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
        })
        try:
            self.assertEqual(expired_app.config["PERMANENT_SESSION_LIFETIME"], timedelta(hours=2))
            with expired_app.app_context():
                db.create_all()
                user = User(name="Expired User", email="expired@example.com", role="customer")
                user.set_password(DEMO_PASSWORD)
                db.session.add(user)
                db.session.commit()

            client = expired_app.test_client()
            login_page = client.get("/auth/login")
            parser = CsrfFieldParser()
            parser.feed(login_page.get_data(as_text=True))
            self.assertTrue(parser.token)
            res = client.post(
                "/auth/login",
                data={
                    "csrf_token": parser.token,
                    "email": "expired@example.com",
                    "password": DEMO_PASSWORD,
                },
            )
            self.assertEqual(res.status_code, 302)
            self.assertTrue(client.get("/auth/state").get_json()["authenticated"])

            expired_app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(seconds=-1)
            self.assertEqual(
                client.get("/auth/state").get_json(),
                {"authenticated": False, "active": True},
            )
        finally:
            with expired_app.app_context():
                db.session.remove()
                db.engine.dispose()

    def test_secret_key_persists_across_dev_restarts_and_is_required_in_production(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_uri = f"sqlite:///{(Path(tmpdir) / 'restart.sqlite3').as_posix()}"
            clean_env = {
                k: v for k, v in os.environ.items()
                if k not in ("SECRET_KEY", "FLASK_ENV", "SALON_ENV")
            }
            with mock.patch.dict(os.environ, clean_env, clear=True):
                app1 = create_app(
                    {"TESTING": True, "SQLALCHEMY_DATABASE_URI": db_uri},
                    instance_path=tmpdir,
                )
                try:
                    with app1.app_context():
                        db.create_all()
                        user = User(
                            name="Restart User",
                            email="restart@example.com",
                            role="customer",
                        )
                        user.set_password(DEMO_PASSWORD)
                        db.session.add(user)
                        db.session.commit()

                    client1 = app1.test_client()
                    page = client1.get("/auth/login")
                    parser = CsrfFieldParser()
                    parser.feed(page.get_data(as_text=True))
                    login_res = client1.post(
                        "/auth/login",
                        data={
                            "csrf_token": parser.token,
                            "email": "restart@example.com",
                            "password": DEMO_PASSWORD,
                        },
                    )
                    self.assertEqual(login_res.status_code, 302)
                    session_cookie = client1.get_cookie("session")
                    self.assertIsNotNone(session_cookie)
                finally:
                    with app1.app_context():
                        db.session.remove()
                        db.engine.dispose()

                # Second create_app simulates a server restart reading the same instance_path.
                app2 = create_app(
                    {"TESTING": True, "SQLALCHEMY_DATABASE_URI": db_uri},
                    instance_path=tmpdir,
                )
                try:
                    self.assertEqual(app1.config["SECRET_KEY"], app2.config["SECRET_KEY"])
                    self.assertTrue((Path(tmpdir) / ".secret_key").is_file())
                    client2 = app2.test_client()
                    client2.set_cookie("session", session_cookie.value)
                    state_res = client2.get("/auth/state")
                    self.assertEqual(state_res.status_code, 200)
                    self.assertTrue(state_res.get_json()["authenticated"])
                    self.assertEqual(state_res.get_json()["email"], "restart@example.com")
                finally:
                    with app2.app_context():
                        db.session.remove()
                        db.engine.dispose()

            # Explicit SECRET_KEY env var overrides the persisted dev key.
            with mock.patch.dict(
                os.environ, {**clean_env, "SECRET_KEY": "explicit-env-secret"}, clear=True
            ):
                app_env = create_app(
                    {"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"},
                    instance_path=tmpdir,
                )
                try:
                    self.assertEqual(app_env.config["SECRET_KEY"], "explicit-env-secret")
                finally:
                    with app_env.app_context():
                        db.session.remove()
                        db.engine.dispose()

            # Production mode without SECRET_KEY must fail fast.
            for env_var in ("SALON_ENV", "FLASK_ENV"):
                with self.subTest(env_var=env_var):
                    with mock.patch.dict(
                        os.environ, {**clean_env, env_var: "production"}, clear=True
                    ):
                        with self.assertRaises(RuntimeError):
                            create_app(instance_path=tmpdir)
