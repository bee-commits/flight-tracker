"""
Generates price trend charts from the local price history database, in two
forms:

- On-disk PNGs (generate_all_charts / generate_price_chart) — saved after
  every scheduled run, useful as a standing snapshot independent of the
  dashboard being up.
- In-memory chart bytes (render_chart_bytes / render_sparkline_bytes) —
  rendered fresh from the database on each request, used by the Flask
  dashboard so charts are always current rather than possibly stale PNGs.

Uses matplotlib's "Agg" backend, which renders to a buffer/file without
needing a display — required since this runs headless on a schedule/server.

Colors match the dashboard's dark "departure board" theme (see
static/css/dashboard.css) so charts embed seamlessly instead of showing up
as a mismatched white box.
"""
import io
import logging
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt

from database import get_all_cities, get_price_history

logger = logging.getLogger(__name__)

CHARTS_DIR = "charts"

# Dashboard theme tokens (kept in sync with static/css/dashboard.css)
BG_CARD = "#131C2E"
TEXT_PRIMARY = "#E8EDF5"
TEXT_MUTED = "#8593AD"
GRID_COLOR = "#22304A"
ACCENT_TEAL = "#4FD1C5"
ACCENT_AMBER = "#F5A623"


def _draw_chart(ax, records, small=False):
    """Shared drawing logic for both the full chart and the sparkline."""
    dates = [r.checked_at for r in records]
    prices = [r.price for r in records]
    alert_dates = [r.checked_at for r in records if r.was_alert]
    alert_prices = [r.price for r in records if r.was_alert]

    ax.plot(
        dates,
        prices,
        linewidth=2.5 if small else 2,
        color=ACCENT_TEAL,
        marker=None if small else "o",
        markersize=5,
    )

    if alert_dates:
        ax.scatter(
            alert_dates,
            alert_prices,
            color=ACCENT_AMBER,
            s=40 if small else 80,
            zorder=5,
            label=None if small else "Alert sent",
        )

    ax.set_facecolor(BG_CARD)

    if small:
        # Sparkline: no axes, ticks, or labels — just the shape of the trend
        ax.axis("off")
    else:
        ax.set_xlabel("Date Checked", color=TEXT_MUTED)
        ax.set_ylabel("Price (GBP)", color=TEXT_MUTED)

        if len(dates) > 1:
            ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %d, %H:%M"))
        else:
            ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %d"))

        ax.tick_params(colors=TEXT_MUTED, rotation=45)
        ax.grid(True, alpha=0.3, color=GRID_COLOR)
        for spine in ax.spines.values():
            spine.set_color(GRID_COLOR)
        if alert_dates:
            legend = ax.legend(facecolor=BG_CARD, edgecolor=GRID_COLOR)
            for text in legend.get_texts():
                text.set_color(TEXT_PRIMARY)


def _save_to_buffer(fig):
    """Safely saves matplotlib figure to a BytesIO buffer and closes the figure."""
    buf = io.BytesIO()
    try:
        fig.savefig(buf, format="png", dpi=100, facecolor=BG_CARD, bbox_inches="tight")
        buf.seek(0)
        return buf
    finally:
        plt.close(fig)


def render_chart_bytes(city):
    """
    Renders a full price trend chart for one city directly to PNG bytes,
    for the Flask dashboard to stream in a response. Returns None if
    there's no history yet for that city.
    """
    records = get_price_history(city=city)
    if not records:
        return None

    fig, ax = plt.subplots(figsize=(8, 4))
    try:
        _draw_chart(ax, records, small=False)
        ax.set_title(f"Price Trend: London to {city}", color=TEXT_PRIMARY, fontsize=13)
        fig.tight_layout()
        return _save_to_buffer(fig)
    except Exception as e:
        logger.error(f"Failed to render chart bytes for '{city}': {e}")
        plt.close(fig)
        return None


def render_sparkline_bytes(city):
    """
    Renders a small, axis-free trend line for a city — used on the
    dashboard's destination cards. Returns None if there's no history yet.
    """
    records = get_price_history(city=city)
    if not records:
        return None

    fig, ax = plt.subplots(figsize=(2.4, 0.7))
    try:
        _draw_chart(ax, records, small=True)
        fig.subplots_adjust(left=0, right=1, top=1, bottom=0)
        return _save_to_buffer(fig)
    except Exception as e:
        logger.error(f"Failed to render sparkline bytes for '{city}': {e}")
        plt.close(fig)
        return None


def generate_price_chart(city):
    """
    Builds and saves a price trend chart PNG for one city to disk (charts/).
    Kept for the scheduled run in main.py, which snapshots a chart after
    every price check independent of whether the dashboard is running.
    """
    buf = render_chart_bytes(city)
    if buf is None:
        logger.warning(f"No price history for '{city}' yet — skipping chart.")
        return None

    os.makedirs(CHARTS_DIR, exist_ok=True)
    safe_city_name = city.lower().replace(" ", "_")
    filepath = os.path.join(CHARTS_DIR, f"{safe_city_name}_price_trend.png")

    buf.seek(0)
    with open(filepath, "wb") as f:
        f.write(buf.read())

    logger.info(f"Saved price trend chart for '{city}' to {filepath}")
    return filepath


def generate_all_charts():
    """Regenerates an on-disk chart for every city that has price history."""
    cities = get_all_cities()
    if not cities:
        logger.info("No price history yet — no charts to generate.")
        return

    for city in cities:
        generate_price_chart(city)