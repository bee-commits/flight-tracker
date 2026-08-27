import csv
import io
import logging
import os
import re
import threading
from flask import Flask, Response, flash, jsonify, redirect, render_template, request, url_for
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
setup_logging()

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

# State locks for asynchronous tasks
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
    try:
        data_manager = DataManager()
        destinations = data_manager.get_destination_data()
    except Exception as e:
        logger.error(f"Could not load destinations: {e}")
        destinations = []

    return render_template("index.html", destinations=destinations)


@app.route("/destination/<city>")
def destination_detail(city):
    history = get_price_history(city)
    if not history:
        flash(f"No price history available for '{city}'. Run a price check first.", "warning")
        return redirect(url_for("index"))

    return render_template(
        "destination.html",
        city=city,
        history=list(reversed(history)),
        latest=history[-1],
    )


@app.route("/chart/<city>")
def chart_image(city):
    buf = render_chart_bytes(city)
    if buf is None:
        return "", 404
    return Response(buf.getvalue(), mimetype="image/png")


@app.route("/sparkline/<city>")
def sparkline_image(city):
    buf = render_sparkline_bytes(city)
    if buf is None:
        return "", 404
    return Response(buf.getvalue(), mimetype="image/png")


@app.route("/api/history/<city>")
def city_history_api(city):
    history = get_price_history(city)
    data = [
        {
            "date": record.checked_at.strftime("%b %d, %H:%M"),
            "price": record.price,
            "was_alert": record.was_alert
        }
        for record in history
    ]
    return jsonify(data)


@app.route("/alerts")
def alerts_log():
    alerts = get_all_alerts(limit=100)
    return render_template("alerts.html", alerts=alerts)


@app.route("/check-now", methods=["POST"])
def check_now():
    global _check_in_progress

    with _check_lock:
        if _check_in_progress:
            return jsonify({
                "status": "warning",
                "message": "A price check is already running — please wait for it to finish."
            }), 409

        _check_in_progress = True

    threading.Thread(target=_run_check_in_background, daemon=True).start()

    return jsonify({
        "status": "success",
        "message": "Price check started in the background. It may take a minute or two to update."
    }), 200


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
    if request.method == "POST":
        city = request.form.get("city", "").strip()
        iata_code = request.form.get("iata_code", "").strip().upper()
        threshold_raw = request.form.get("price_threshold", "").strip()

        try:
            threshold = float(threshold_raw)
            if threshold <= 0:
                threshold = None
        except ValueError:
            threshold = None

        if not city or len(iata_code) != 3 or not iata_code.isalpha():
            flash("Please enter a valid city name and 3-letter IATA code (e.g. CDG).", "warning")
        elif threshold is None:
            flash("Please enter a valid positive price threshold.", "warning")
        else:
            add_user_destination(current_user.id, city, iata_code, threshold)
            flash(f"Now tracking {city} ({iata_code}) for prices below GBP {threshold:.0f}.", "info")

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


@app.route('/export/<city_name>')
def export_csv(city_name):
    history = get_price_history(city_name)

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(['Date', 'Price (GBP)', 'Was Alert Triggered'])

    for row in history:
        formatted_date = row.checked_at.strftime("%Y-%m-%d %H:%M:%S")
        writer.writerow([formatted_date, row.price, row.was_alert])

    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={city_name}_price_history.csv"}
    )


if __name__ == "__main__":
    app.run(debug=False, threaded=True)