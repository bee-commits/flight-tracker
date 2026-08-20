import logging
import os
import re
import threading

from flask import Flask, Response, flash, redirect, render_template, request, url_for
from flask_login import LoginManager, current_user, login_required, login_user, logout_user
from werkzeug.security import check_password_hash, generate_password_hash
from dotenv import load_dotenv

from charts import render_chart_bytes, render_sparkline_bytes
from data_manager import DataManager
from database import (
    add_user_destination,
    create_user,
    delete_user_destination,
    get_all_alerts,
    get_last_checked_time,
    get_latest_record,
    get_price_history,
    get_user_by_email,
    get_user_by_id,
    get_user_destinations,
    init_db,
)
from logger_config import setup_logging
from main import run_price_check

load_dotenv()
setup_logging()  # safe to call again — see the idempotency guard in logger_config.py

logger = logging.getLogger(__name__)

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get("FLASK_KEY", "dev-key-change-me")

init_db()

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = "login"
login_manager.login_message = "Please log in to manage your tracked destinations."
login_manager.login_message_category = "warning"


@login_manager.user_loader
def load_user(user_id):
    return get_user_by_id(user_id)


EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# Tracks whether a manually-triggered check is currently running, so the
# dashboard can disable the button and avoid two checks racing each other.
_check_lock = threading.Lock()
_check_in_progress = False


def _run_check_in_background():
    global _check_in_progress
    try:
        run_price_check()
    except Exception as e:
        logger.error(f"Background price check failed: {e}")
    finally:
        with _check_lock:
            _check_in_progress = False


@app.route("/")
def index():
    """
    Dashboard home: every tracked destination as a departure-board style
    card, showing its current price, a sparkline, and whether it's ever
    triggered an alert.
    """
    try:
        data_manager = DataManager()
        destinations = data_manager.get_destination_data()
    except Exception as e:
        logger.error(f"Could not load destinations from Sheety for dashboard: {e}")
        destinations = []
        flash("Could not load destinations from the spreadsheet — showing cached history only.", "warning")

    cards = []
    for destination in destinations:
        city = destination["city"]
        latest = get_latest_record(city)
        history = get_price_history(city)

        previous_price = history[-2].price if len(history) >= 2 else None
        current_price = latest.price if latest else None

        trend = None
        if current_price is not None and previous_price is not None:
            if current_price < previous_price:
                trend = "down"
            elif current_price > previous_price:
                trend = "up"
            else:
                trend = "flat"

        cards.append({
            "city": city,
            "iata_code": destination.get("iataCode", "—"),
            "current_price": current_price,
            "previous_price": previous_price,
            "trend": trend,
            "has_history": len(history) > 0,
            "was_last_alert": latest.was_alert if latest else False,
            "checked_at": latest.checked_at if latest else None,
        })

    with _check_lock:
        checking = _check_in_progress

    return render_template(
        "index.html",
        cards=cards,
        last_checked=get_last_checked_time(),
        checking=checking,
    )


@app.route("/destination/<city>")
def destination_detail(city):
    """Full price history and chart for one destination."""
    history = get_price_history(city)
    if not history:
        flash(f"No price history yet for '{city}'. Run a price check first.", "warning")
        return redirect(url_for("index"))

    latest = history[-1]

    return render_template(
        "destination.html",
        city=city,
        history=list(reversed(history)),  # most recent first for the table
        latest=latest,
    )


@app.route("/chart/<city>")
def chart_image(city):
    """Streams a freshly-rendered full trend chart as PNG bytes."""
    buf = render_chart_bytes(city)
    if buf is None:
        return "", 404
    return Response(buf.getvalue(), mimetype="image/png")


@app.route("/sparkline/<city>")
def sparkline_image(city):
    """Streams a freshly-rendered compact sparkline as PNG bytes."""
    buf = render_sparkline_bytes(city)
    if buf is None:
        return "", 404
    return Response(buf.getvalue(), mimetype="image/png")


@app.route("/alerts")
def alerts_log():
    """A log of every past price check that triggered an alert."""
    alerts = get_all_alerts(limit=100)
    return render_template("alerts.html", alerts=alerts)


@app.route("/check-now", methods=["POST"])
def check_now():
    """
    Triggers a price check in a background thread so the request returns
    immediately instead of blocking on several minutes of sequential API
    calls. Only one check is allowed to run at a time.
    """
    global _check_in_progress

    with _check_lock:
        if _check_in_progress:
            flash("A price check is already running — please wait for it to finish.", "warning")
            return redirect(url_for("index"))
        _check_in_progress = True

    thread = threading.Thread(target=_run_check_in_background, daemon=True)
    thread.start()

    flash(
        "Price check started in the background. This can take a minute or "
        "two depending on how many destinations you're tracking — refresh "
        "this page to see updated results.",
        "info"
    )
    return redirect(url_for("index"))


@app.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("my_destinations"))

    if request.method == "POST":
        email = request.form.get("email", "").strip()
        name = request.form.get("name", "").strip()
        password = request.form.get("password", "")

        if not EMAIL_PATTERN.match(email):
            flash("Please enter a valid email address.", "warning")
        elif not name:
            flash("Please enter your name.", "warning")
        elif len(password) < 8:
            flash("Password must be at least 8 characters.", "warning")
        elif get_user_by_email(email):
            flash("An account with that email already exists — log in instead.", "warning")
            return redirect(url_for("login"))
        else:
            password_hash = generate_password_hash(password, method="pbkdf2:sha256", salt_length=8)
            user = create_user(email=email, name=name, password_hash=password_hash)
            login_user(user)
            flash("Account created! Add your first tracked destination below.", "info")
            return redirect(url_for("my_destinations"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("my_destinations"))

    if request.method == "POST":
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_email(email)

        if not user or not check_password_hash(user.password_hash, password):
            flash("Incorrect email or password.", "warning")
        else:
            login_user(user)
            return redirect(url_for("my_destinations"))

    return render_template("login.html")


@app.route("/logout")
def logout():
    logout_user()
    return redirect(url_for("index"))


@app.route("/my-destinations", methods=["GET", "POST"])
@login_required
def my_destinations():
    """
    A logged-in user's personal list of tracked destinations and price
    thresholds — separate from the shared Sheety-driven board. Adding one
    here means the scheduler will check that route too and email this
    user individually if it drops below their threshold.
    """
    if request.method == "POST":
        city = request.form.get("city", "").strip()
        iata_code = request.form.get("iata_code", "").strip().upper()
        threshold_raw = request.form.get("price_threshold", "").strip()

        threshold = None
        try:
            threshold = float(threshold_raw)
            if threshold <= 0:
                threshold = None
        except ValueError:
            pass

        if not city or len(iata_code) != 3 or not iata_code.isalpha():
            flash("Please enter a city name and a valid 3-letter airport code (e.g. CDG).", "warning")
        elif threshold is None:
            flash("Please enter a valid price threshold — a positive number.", "warning")
        else:
            add_user_destination(current_user.id, city, iata_code, threshold)
            flash(f"Now tracking {city} ({iata_code}) — you'll be alerted under GBP {threshold:.0f}.", "info")

        return redirect(url_for("my_destinations"))

    destinations = get_user_destinations(current_user.id)
    enriched = []
    for dest in destinations:
        latest = get_latest_record(dest.city)
        enriched.append({
            "id": dest.id,
            "city": dest.city,
            "iata_code": dest.iata_code,
            "threshold": dest.price_threshold,
            "current_price": latest.price if latest else None,
            "below_threshold": latest is not None and latest.price < dest.price_threshold,
        })

    return render_template("my_destinations.html", destinations=enriched)


@app.route("/my-destinations/<int:destination_id>/delete", methods=["POST"])
@login_required
def delete_destination(destination_id):
    if delete_user_destination(destination_id, current_user.id):
        flash("Destination removed.", "info")
    else:
        flash("Could not find that destination.", "warning")
    return redirect(url_for("my_destinations"))


if __name__ == "__main__":
    # threaded=True so the background price check doesn't block other
    # requests while it's running.
    app.run(debug=False, threaded=True)