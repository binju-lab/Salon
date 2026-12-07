import os
import secrets
from datetime import timedelta
from pathlib import Path

from flask import Flask, render_template, session
from flask_login import LoginManager
from flask_wtf.csrf import CSRFProtect

from auth import auth
from availability import slots_api  # A 交付：/api/slots
from customer import customer  # C 交付
from hours import last_start, weekly_opening_hours  # C 交付：首页营业时间
from staff import staff  # D 交付
from admin import admin  # D 交付
from models import User, db
from responses import (
    register_error_handlers,
    register_login_response_handler,
    register_security_headers,
)
from seed import register_seed_command

login_manager = LoginManager()
login_manager.login_view = "auth.login"
login_manager.login_message = "Please sign in first."
csrf = CSRFProtect()


@login_manager.user_loader
def load_user(user_id):
    try:
        user = db.session.get(User, int(user_id))
    except ValueError:
        return None
    if user is None:
        return None
    if not user.is_active:
        # Keep the identity around so the page can explain the refusal.
        session["blocked_account_id"] = user.id
        return None
    return user


def _read_dotenv_secret_key(root_path):
    """Read SECRET_KEY from a local .env file when present (stdlib only)."""
    dotenv_path = Path(root_path) / ".env"
    if not dotenv_path.is_file():
        return None
    for raw_line in dotenv_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key.strip() == "SECRET_KEY":
            cleaned = value.strip().strip('"').strip("'").strip()
            if cleaned:
                return cleaned
    return None


def _resolve_secret_key(app, test_config=None):
    """Return an explicit key or persist a local dev key inside instance/.

    Persisting the generated dev key inside the gitignored ``instance/`` folder
    prevents restarts from invalidating active sessions while keeping secrets
    out of source control. Production deployments must supply ``SECRET_KEY``.
    """
    if test_config and test_config.get("SECRET_KEY"):
        return test_config["SECRET_KEY"]

    env_key = (os.environ.get("SECRET_KEY") or "").strip()
    if env_key:
        return env_key

    dotenv_key = _read_dotenv_secret_key(app.root_path)
    if dotenv_key:
        return dotenv_key

    env_mode = (os.environ.get("SALON_ENV") or os.environ.get("FLASK_ENV") or "").strip().lower()
    if env_mode == "production" and not (test_config and test_config.get("TESTING")):
        raise RuntimeError(
            "SECRET_KEY environment variable must be set when running in production."
        )

    instance_dir = Path(app.instance_path)
    instance_dir.mkdir(parents=True, exist_ok=True)
    key_file = instance_dir / ".secret_key"
    if key_file.is_file():
        stored = key_file.read_text(encoding="utf-8").strip()
        if stored:
            return stored
    generated = secrets.token_hex(32)
    key_file.write_text(generated, encoding="utf-8")
    return generated


def create_app(test_config=None, *, instance_path=None):
    flask_kwargs = {"instance_path": str(instance_path)} if instance_path is not None else {}
    app = Flask(__name__, **flask_kwargs)
    app.config.from_mapping(
        SECRET_KEY=_resolve_secret_key(app, test_config),
        SQLALCHEMY_DATABASE_URI="sqlite:///salon.sqlite3",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=2),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        LOGIN_RATE_LIMIT_MAX_ATTEMPTS=5,
        LOGIN_RATE_LIMIT_WINDOW_SECONDS=300,
    )
    if test_config is not None:
        app.config.update(test_config)

    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)
    register_login_response_handler(login_manager)
    @app.context_processor
    def inject_opening_hours():
        """Template helper: the homepage card reads the roster, not copy."""
        return {"opening_hours": weekly_opening_hours, "last_start": last_start}

    app.register_blueprint(auth)
    app.register_blueprint(slots_api)
    app.register_blueprint(customer)
    app.register_blueprint(staff)
    app.register_blueprint(admin)
    register_error_handlers(app)
    register_security_headers(app)
    register_seed_command(app)

    @app.get("/")
    def index():
        return render_template("auth/demo.html")

    return app
