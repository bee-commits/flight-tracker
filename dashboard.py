import logging
import os
import threading

from flask import Flask, Response, flash, redirect, render_template, url_for
from dotenv import load_dotenv

from charts import render_chart_bytes, render_sparkline_bytes
from data_manager import DataManager
from database import (
    get_all_alerts,
    get_last_checked_time,
    get_latest_record,
    get_price_history,
    init_db,
)
from logger_config import setup_logging
from main import run_price_check

load_dotenv()
setup_logging()  # Safe to call again due to idempotency guard

logger = logging.getLogger(__name__)

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("FLASK_KEY", "dev-key-change-me")

init_db()

# Tracks whether a manually-triggered check is currently running
_check_lock = threading.Lock()
_check_in_progress = False


def _run_check_in_background(app_context):
    """Executes the price check within the Flask application context."""
    global _check_in_progress
    with app_context:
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
        flash(
            "Could not load destinations from the spreadsheet — showing cached history only.",
            "warning",
        )

    cards = []
    for destination in destinations:
        city = destination.get("city")
        if not city:
            continue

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
        history=list(reversed(history)),  # Most recent first for the table
        latest=latest,
    )


@app.route("/chart/<city>")
def chart_image(city):
    """Streams a freshly-rendered full trend chart as PNG bytes."""
    buf = render_chart_bytes(city)
    if buf is None:
        return "", 404
    buf.seek(0)
    response = Response(buf.getvalue(), mimetype="image/png")
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return response


@app.route("/sparkline/<city>")
def sparkline_image(city):
    """Streams a freshly-rendered compact sparkline as PNG bytes."""
    buf = render_sparkline_bytes(city)
    if buf is None:
        return "", 404
    buf.seek(0)
    response = Response(buf.getvalue(), mimetype="image/png")
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return response


@app.route("/alerts")
def alerts_log():
    """A log of every past price check that triggered an alert."""
    alerts = get_all_alerts(limit=100)
    return render_template("alerts.html", alerts=alerts)


@app.route("/check-now", methods=["POST"])
def check_now():
    """
    Triggers a price check in a background thread so the request returns
    immediately instead of blocking.
    """
    global _check_in_progress

    with _check_lock:
        if _check_in_progress:
            flash("A price check is already running — please wait for it to finish.", "warning")
            return redirect(url_for("index"))
        _check_in_progress = True

    thread = threading.Thread(
        target=_run_check_in_background,
        args=(app.app_context(),),
        daemon=True,
    )
    thread.start()

    flash(
        "Price check started in the background. This can take a minute or "
        "two depending on how many destinations you're tracking — refresh "
        "this page to see updated results.",
        "info",
    )
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=False, threaded=True)