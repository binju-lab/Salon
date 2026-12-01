from collections import deque
from datetime import datetime
from functools import wraps
import math
import threading
import time
from urllib.parse import unquote, urlsplit

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    jsonify,
    make_response,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_login import current_user, login_required, login_user, logout_user
from flask_wtf import FlaskForm
from sqlalchemy.exc import IntegrityError
from wtforms import EmailField, PasswordField, StringField
from wtforms.validators import DataRequired, Email, EqualTo, Length

from models import Appointment, User, db
from responses import json_error, wants_json

auth = Blueprint("auth", __name__, url_prefix="/auth")
VALID_ACCOUNT_ROLES = ("customer", "stylist", "admin")


def _monotonic_now():
    """Monotonic clock helper; tests patch this to verify rate-limit expiry."""
    return time.monotonic()


class LoginRateLimiter:
    """In-memory sliding-window throttle for failed sign-in attempts.

    Stored per Flask app instance so isolated test apps never share state, and
    keyed by ``(client_ip, email)`` so guessing against one account does not
    lock out other users on the same salon Wi-Fi network.
    """

    def __init__(self):
        self._attempts = {}
        self._lock = threading.Lock()

    def _prune(self, bucket, now, window_seconds):
        cutoff = now - window_seconds
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()

    def retry_after(self, key, *, max_attempts, window_seconds, now=None):
        if max_attempts <= 0 or window_seconds <= 0:
            return 0
        moment = _monotonic_now() if now is None else now
        with self._lock:
            bucket = self._attempts.get(key)
            if not bucket:
                return 0
            self._prune(bucket, moment, window_seconds)
            if not bucket:
                self._attempts.pop(key, None)
                return 0
            if len(bucket) < max_attempts:
                return 0
            remaining = window_seconds - (moment - bucket[0])
            return max(1, int(math.ceil(remaining)))

    def record_failure(self, key, *, window_seconds, now=None):
        if window_seconds <= 0:
            return
        moment = _monotonic_now() if now is None else now
        with self._lock:
            bucket = self._attempts.setdefault(key, deque())
            self._prune(bucket, moment, window_seconds)
            bucket.append(moment)

    def clear(self, key):
        with self._lock:
            self._attempts.pop(key, None)


def _get_login_rate_limiter():
    limiter = current_app.extensions.get("login_rate_limiter")
    if limiter is None:
        limiter = LoginRateLimiter()
        current_app.extensions["login_rate_limiter"] = limiter
    return limiter


def _login_throttle_key(email):
    remote = request.remote_addr or "unknown"
    return (remote, _normalize_email(email) or "")


def _normalize_email(value):
    return value.strip().lower() if value else value


class AccountForm(FlaskForm):
    name = StringField("Name", validators=[DataRequired(), Length(max=100)])
    email = EmailField(
        "Email",
        filters=[_normalize_email],
        validators=[DataRequired(), Length(max=254), Email()],
    )
    password = PasswordField("Password", validators=[DataRequired(), Length(min=8, max=128)])


class RegisterForm(AccountForm):
    """Registration asks for the password twice; staff creation does not."""

    password_confirm = PasswordField(
        "Password again",
        validators=[DataRequired(), EqualTo("password", message="The passwords do not match.")],
    )


class LoginForm(FlaskForm):
    email = EmailField(
        "Email",
        filters=[_normalize_email],
        validators=[DataRequired(), Length(max=254)],
    )
    password = PasswordField("Password", validators=[DataRequired(), Length(max=128)])


def roles_required(*allowed_roles):
    """Guard a route by role. Apply record-level checks inside the route."""
    def decorate(view):
        @wraps(view)
        @login_required
        def protected_view(*args, **kwargs):
            if current_user.role not in allowed_roles:
                abort(403)
            return view(*args, **kwargs)

        return protected_view

    return decorate


def require_appointment_access(appointment):
    """Check who may access a record. Routes still restrict the action and status."""
    if current_user.is_authenticated:
        if current_user.role == "admin":
            return
        if current_user.role == "customer" and current_user.id == appointment.customer_id:
            return
        if current_user.role == "stylist" and current_user.id == appointment.stylist_id:
            return
    abort(403)


def _save_account(form, role):
    user = User(name=form.name.data.strip(), email=form.email.data, role=role)
    user.set_password(form.password.data)
    db.session.add(user)
    try:
        db.session.commit()
    except IntegrityError:
        # The unique email constraint also handles simultaneous registrations.
        db.session.rollback()
        existing_id = db.session.scalar(db.select(User.id).where(User.email == user.email))
        if existing_id is None:
            raise
        form.email.errors.append("That email is already in use.")
        return False
    return True


@auth.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("index"))
    form = RegisterForm()
    if form.validate_on_submit():
        if _save_account(form, "customer"):
            # Sign the new customer straight in: the next step is a booking.
            user = db.session.scalar(db.select(User).where(User.email == form.email.data))
            session.clear()
            login_user(user)
            flash("Congratulation ! Your account is ready, you can see your appointments below.", "ok")
            return redirect(url_for("customer.my_appointments"))
    elif request.method == "POST" and form.password_confirm.errors:
        # Keep the first password, empty the box that has to be typed again.
        form.password_confirm.data = ""
    return render_template("auth/form.html", form=form, title="Create customer account")


def is_safe_next(target):
    """Allow only a local absolute path for the post-login redirect.

    Decode percent escapes before checking so encoded protocol-relative or
    backslash-based URLs cannot bypass the same-origin rule.
    """
    if not target:
        return False
    decoded = target
    for _ in range(3):
        decoded = unquote(decoded)
    if (
        any(ord(char) < 32 or ord(char) == 127 for char in decoded)
        or "\\" in decoded
        or decoded.startswith("//")
    ):
        return False
    try:
        parts = urlsplit(decoded)
    except ValueError:
        return False
    return (
        not parts.scheme
        and not parts.netloc
        and parts.path.startswith("/")
        and not parts.path.startswith("//")
        and ".." not in parts.path.split("/")
    )


def _login_destination():
    target = request.args.get("next")
    if is_safe_next(target):
        return target
    # Staff land on the page they work in, not on the shop front.
    role = getattr(current_user, "role", None)
    if role == "stylist":
        return url_for("staff.stylist_day")
    if role == "admin":
        return url_for("admin.services")
    return url_for("index")


@auth.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(_login_destination())
    form = LoginForm()
    if form.validate_on_submit():
        max_attempts = current_app.config.get("LOGIN_RATE_LIMIT_MAX_ATTEMPTS", 5)
        window_seconds = current_app.config.get("LOGIN_RATE_LIMIT_WINDOW_SECONDS", 300)
        limiter = _get_login_rate_limiter()
        key = _login_throttle_key(form.email.data)
        wait_seconds = limiter.retry_after(
            key,
            max_attempts=max_attempts,
            window_seconds=window_seconds,
        )
        if wait_seconds > 0:
            message = "Too many failed sign-in attempts. Please try again later."
            if wants_json():
                payload, status = json_error(
                    "RATE_LIMITED",
                    message,
                    429,
                    retry_after=wait_seconds,
                )
                response = make_response(payload, status)
                response.headers["Retry-After"] = str(wait_seconds)
                return response
            flash(message, "error")
            response = make_response(
                render_template("auth/form.html", form=form, title="Sign in", is_login=True),
                429,
            )
            response.headers["Retry-After"] = str(wait_seconds)
            return response

        user = db.session.scalar(db.select(User).where(User.email == form.email.data))
        if user is not None and user.check_password(form.password.data):
            if not user.is_active:
                # The password is right, so do not pretend it was wrong.
                limiter.clear(key)
                message = "This account has been deactivated by the salon administrator."
                if wants_json():
                    return json_error("FORBIDDEN", message, 403)
                return (
                    render_template(
                        "auth/form.html",
                        form=form,
                        title="Sign in",
                        is_login=True,
                        deactivated_account=user,
                    ),
                    403,
                )
            limiter.clear(key)
            session.clear()
            session.permanent = True          # slides on every request, 2h window
            login_user(user)
            return redirect(_login_destination())
        limiter.record_failure(key, window_seconds=window_seconds)
        flash("The email or password is incorrect.", "error")
    # The form has no explicit action, so a safe ?next=... query survives a
    # validation error and is checked again after successful authentication.
    return render_template("auth/form.html", form=form, title="Sign in", is_login=True)


@auth.get("/state")
def state():
    """What the page needs to know about the session right now."""
    if current_user.is_authenticated:
        return jsonify({
            "authenticated": True,
            "active": True,
            "name": current_user.name,
            "email": current_user.email,
        })
    blocked = session.get("blocked_account_id")
    if blocked is not None:
        user = db.session.get(User, blocked)
        if user is not None and not user.is_active:
            return jsonify({
                "authenticated": False,
                "active": False,
                "name": user.name,
                "email": user.email,
            })
    return jsonify({"authenticated": False, "active": True})


@auth.post("/logout")
@login_required
def logout():
    logout_user()
    session.clear()
    return redirect(url_for("index"))


@auth.route("/staff", methods=["GET", "POST"])
@roles_required("admin")
def create_staff():
    form = RegisterForm()
    if form.validate_on_submit():
        if _save_account(form, "stylist"):
            flash("Stylist account created.", "ok")
            return redirect(url_for("auth.create_staff"))
    elif request.method == "POST" and form.password_confirm.errors:
        # Same rule as customer registration: retype only the second box.
        form.password_confirm.data = ""
    return render_template(
        "auth/form.html",
        form=form,
        title="Create stylist account",
        is_staff_creation=True,
    )


def _current_time():
    return datetime.now().replace(second=0, microsecond=0)


def _future_confirmed_stylist_appointment_ids(stylist_id, now=None):
    cutoff = now or _current_time()
    return db.session.scalars(
        db.select(Appointment.id)
        .where(
            Appointment.stylist_id == stylist_id,
            Appointment.status == "confirmed",
            Appointment.starts_at > cutoff,
        )
        .order_by(Appointment.id)
    ).all()


def _upcoming_counts_by_user(users, now=None):
    cutoff = now or _current_time()
    counts = {user.id: 0 for user in users}
    rows = db.session.execute(
        db.select(Appointment.customer_id, Appointment.stylist_id).where(
            Appointment.status == "confirmed",
            Appointment.starts_at > cutoff,
        )
    ).all()
    for customer_id, stylist_id in rows:
        if customer_id in counts:
            counts[customer_id] += 1
        if stylist_id in counts and stylist_id != customer_id:
            counts[stylist_id] += 1
    return counts


def _account_payload(user, upcoming_count):
    return {
        "id": user.id,
        "name": user.name,
        "email": user.email,
        "role": user.role,
        "is_active": user.is_active,
        "upcoming_appointments": upcoming_count,
    }


def _render_accounts_page(role_filter=None, *, error=None, status=200):
    all_users = db.session.scalars(
        db.select(User).order_by(User.role, User.id)
    ).all()
    filtered_users = (
        [user for user in all_users if user.role == role_filter]
        if role_filter
        else all_users
    )
    upcoming_counts = _upcoming_counts_by_user(filtered_users)
    counts = {
        "total": len(all_users),
        # Active / inactive follow the current filter, not the whole table.
        "active": sum(1 for user in filtered_users if user.is_active),
        "inactive": sum(1 for user in filtered_users if not user.is_active),
        "customer": sum(1 for user in all_users if user.role == "customer"),
        "stylist": sum(1 for user in all_users if user.role == "stylist"),
        "admin": sum(1 for user in all_users if user.role == "admin"),
    }
    return (
        render_template(
            "auth/accounts.html",
            accounts=filtered_users,
            upcoming_counts=upcoming_counts,
            counts=counts,
            role_filter=role_filter,
            error=error,
        ),
        status,
    )


@auth.get("/accounts")
@roles_required("admin")
def accounts():
    role_filter = (request.args.get("role") or "").strip() or None
    if role_filter is not None and role_filter not in VALID_ACCOUNT_ROLES:
        if wants_json():
            return json_error(
                "VALIDATION_FAILED",
                "Role filter must be one of customer, stylist, or admin.",
                400,
                fields={"role": "must be customer, stylist, or admin"},
            )
        return _render_accounts_page(
            error="Invalid role filter. Choose all, customer, stylist, or admin.",
            status=400,
        )

    if wants_json():
        query = db.select(User).order_by(User.role, User.id)
        if role_filter:
            query = query.where(User.role == role_filter)
        users = db.session.scalars(query).all()
        upcoming_counts = _upcoming_counts_by_user(users)
        return jsonify({
            "role": role_filter,
            "accounts": [
                _account_payload(user, upcoming_counts[user.id]) for user in users
            ],
        })

    return _render_accounts_page(role_filter)


@auth.post("/accounts/<int:user_id>/toggle")
@roles_required("admin")
def toggle_account(user_id):
    role_filter = (request.form.get("role") or request.args.get("role") or "").strip() or None
    if role_filter not in VALID_ACCOUNT_ROLES:
        role_filter = None

    user = db.session.get(User, user_id)
    if user is None:
        if wants_json():
            return json_error("NOT_FOUND", "Account not found.", 404)
        abort(404)

    if user.id == current_user.id:
        message = "You cannot deactivate your own admin account."
        if wants_json():
            return json_error("INVALID_STATE", message, 409)
        return _render_accounts_page(role_filter, error=message, status=409)

    if user.is_active and user.role == "stylist":
        affected_ids = _future_confirmed_stylist_appointment_ids(user.id)
        if affected_ids:
            id_list = ", ".join(f"#{appointment_id}" for appointment_id in affected_ids)
            message = (
                f"Cannot deactivate {user.name} while future confirmed "
                f"appointment(s) exist ({id_list}). Cancel or reschedule them first."
            )
            if wants_json():
                return json_error(
                    "AFFECTED_APPOINTMENTS",
                    message,
                    409,
                    affected_appointment_ids=affected_ids,
                    count=len(affected_ids),
                )
            return _render_accounts_page(role_filter, error=message, status=409)

    user.is_active = not user.is_active
    db.session.commit()

    if wants_json():
        upcoming = _upcoming_counts_by_user([user])[user.id]
        return jsonify(_account_payload(user, upcoming))

    state_label = "reactivated" if user.is_active else "deactivated"
    flash(f"Account for {user.name} ({user.email}) has been {state_label}.", "ok")
    destination = (
        url_for("auth.accounts", role=role_filter)
        if role_filter
        else url_for("auth.accounts")
    )
    return redirect(destination, code=303)
