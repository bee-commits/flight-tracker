"""
Local price history database.

This runs independently of the Google Sheet — Sheety only ever stores the
single current "lowest price" per destination, so there's no way to see how
a price moved over time. Every price check (not just the ones that trigger
an alert) gets logged here, which is what lets us draw a real trend line
and, later, power a dashboard with actual historical data instead of a
single snapshot.
"""
from datetime import datetime, timezone
import logging

from sqlalchemy import Boolean, DateTime, Float, Integer, String, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


class PriceRecord(Base):
    __tablename__ = "price_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    city: Mapped[str] = mapped_column(String(100), nullable=False)
    iata_code: Mapped[str] = mapped_column(String(10), nullable=False)
    price: Mapped[float] = mapped_column(Float, nullable=False)
    stops: Mapped[int] = mapped_column(Integer, nullable=True)
    out_date: Mapped[str] = mapped_column(String(20), nullable=True)
    return_date: Mapped[str] = mapped_column(String(20), nullable=True)
    checked_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )
    # True if this price check was low enough to trigger an alert —
    # lets the dashboard/chart highlight the moments a deal actually fired.
    was_alert: Mapped[bool] = mapped_column(Boolean, default=False)


engine = create_engine("sqlite:///price_history.db")
SessionLocal = sessionmaker(bind=engine)


def init_db():
    Base.metadata.create_all(engine)
    logger.info("Database ready (price_history.db).")


def save_price_check(
    city, iata_code, price, stops=None, out_date=None, return_date=None, was_alert=False
):
    """
    Persists one price-check result. Failures here are logged and
    swallowed rather than raised — losing one history row shouldn't
    abort an otherwise-successful price check run.
    """
    session = SessionLocal()
    try:
        record = PriceRecord(
            city=city,
            iata_code=iata_code,
            price=price,
            stops=stops,
            out_date=out_date,
            return_date=return_date,
            was_alert=was_alert,
        )
        session.add(record)
        session.commit()
        logger.debug(f"Saved price record: {city} — GBP {price}")
    except Exception as e:
        session.rollback()
        logger.error(f"Failed to save price record for '{city}': {e}")
    finally:
        session.close()


def get_price_history(city=None):
    """Returns PriceRecord rows in chronological order, optionally filtered to one city."""
    session = SessionLocal()
    try:
        query = session.query(PriceRecord).order_by(PriceRecord.checked_at)
        if city:
            query = query.filter(PriceRecord.city == city)
        records = query.all()
        session.expunge_all()  # Detaches objects safely so attributes remain accessible outside session
        return records
    finally:
        session.close()


def get_all_cities():
    """Returns every distinct city that has at least one price record."""
    session = SessionLocal()
    try:
        rows = session.query(PriceRecord.city).distinct().all()
        return [row[0] for row in rows]
    finally:
        session.close()


def get_lowest_ever(city):
    """Returns the lowest recorded price ever seen for a city, or None if no history exists."""
    session = SessionLocal()
    try:
        record = (
            session.query(PriceRecord)
            .filter(PriceRecord.city == city)
            .order_by(PriceRecord.price.asc())
            .first()
        )
        return record.price if record else None
    finally:
        session.close()


def get_latest_record(city):
    """Returns the single most recent PriceRecord for a city, or None if no history exists."""
    session = SessionLocal()
    try:
        record = (
            session.query(PriceRecord)
            .filter(PriceRecord.city == city)
            .order_by(PriceRecord.checked_at.desc())
            .first()
        )
        if record:
            session.expunge(record)
        return record
    finally:
        session.close()


def get_all_alerts(limit=50):
    """Returns past price records where an alert was sent, most recent first."""
    session = SessionLocal()
    try:
        query = (
            session.query(PriceRecord)
            .filter(PriceRecord.was_alert.is_(True))
            .order_by(PriceRecord.checked_at.desc())
        )
        if limit:
            query = query.limit(limit)
        records = query.all()
        session.expunge_all()
        return records
    finally:
        session.close()


def get_last_checked_time():
    """Returns the timestamp of the most recent price check across all destinations, or None."""
    session = SessionLocal()
    try:
        record = session.query(PriceRecord).order_by(PriceRecord.checked_at.desc()).first()
        return record.checked_at if record else None
    finally:
        session.close()


def get_summary(city):
    """
    Returns a dict of summary stats for one city — latest price, lowest
    ever seen, average, total checks, alerts, and when it was last
    checked — or None if there's no history for this city yet.
    """
    records = get_price_history(city=city)
    if not records:
        return None

    prices = [r.price for r in records]
    return {
        "city": city,
        "latest_price": records[-1].price,
        "last_checked": records[-1].checked_at,
        "lowest_ever": min(prices),
        "average_price": sum(prices) / len(prices),
        "checks_count": len(records),
        "alerts_count": sum(1 for r in records if r.was_alert),
    }


def get_all_summaries():
    """Returns a summary dict (see get_summary) for every tracked city."""
    return [get_summary(city) for city in get_all_cities() if city]


def get_overall_stats():
    """Returns project-wide totals for the dashboard header."""
    session = SessionLocal()
    try:
        total_checks = session.query(PriceRecord).count()
        total_alerts = session.query(PriceRecord).filter(PriceRecord.was_alert.is_(True)).count()
        cities_tracked = session.query(PriceRecord.city).distinct().count()
        return {
            "total_checks": total_checks,
            "total_alerts": total_alerts,
            "cities_tracked": cities_tracked,
        }
    finally:
        session.close()