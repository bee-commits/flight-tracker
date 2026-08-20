"""
Local price history database.

This runs independently of the Google Sheet — Sheety only ever stores the
single current "lowest price" per destination, so there's no way to see how
a price moved over time. Every price check (not just the ones that trigger
an alert) gets logged here, which is what lets us draw a real trend line
and, later, power a dashboard with actual historical data instead of a
single snapshot.
"""
import logging
from datetime import datetime

from flask_login import UserMixin
from sqlalchemy import create_engine, ForeignKey, Integer, String, Float, DateTime, Boolean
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
    checked_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    # True if this price check was low enough to trigger an alert —
    # lets the dashboard/chart highlight the moments a deal actually fired.
    was_alert: Mapped[bool] = mapped_column(Boolean, default=False)


class User(Base, UserMixin):
    """
    A registered dashboard user. UserMixin (from flask-login) supplies
    is_authenticated / is_active / is_anonymous / get_id() for free, using
    this model's `id` column.
    """
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(150), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class UserDestination(Base):
    """
    One row = one user's personal interest in one route: "alert me about
    <city> when the price drops below <price_threshold>". Deliberately
    separate from the Sheety-driven destination list — this is a parallel,
    per-user system that doesn't touch the existing shared/scheduled checks.
    """
    __tablename__ = "user_destinations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    city: Mapped[str] = mapped_column(String(100), nullable=False)
    iata_code: Mapped[str] = mapped_column(String(10), nullable=False)
    price_threshold: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


engine = create_engine("sqlite:///price_history.db")
SessionLocal = sessionmaker(bind=engine)


def init_db():
    Base.metadata.create_all(engine)
    logger.info("Database ready (price_history.db).")


def save_price_check(city, iata_code, price, stops=None, out_date=None, return_date=None, was_alert=False):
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
        return query.all()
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
        return (
            session.query(PriceRecord)
            .filter(PriceRecord.city == city)
            .order_by(PriceRecord.checked_at.desc())
            .first()
        )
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
        return query.all()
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
    return [get_summary(city) for city in get_all_cities()]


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


# ==================== User accounts ====================

def create_user(email, name, password_hash):
    session = SessionLocal()
    try:
        user = User(email=email.lower().strip(), name=name.strip(), password_hash=password_hash)
        session.add(user)
        session.commit()
        session.refresh(user)
        logger.info(f"New user registered: {user.email}")
        return user
    except Exception as e:
        session.rollback()
        logger.error(f"Failed to create user '{email}': {e}")
        raise
    finally:
        session.close()


def get_user_by_id(user_id):
    session = SessionLocal()
    try:
        return session.get(User, int(user_id))
    finally:
        session.close()


def get_user_by_email(email):
    session = SessionLocal()
    try:
        return session.query(User).filter(User.email == email.lower().strip()).first()
    finally:
        session.close()


# ==================== User-tracked destinations ====================

def add_user_destination(user_id, city, iata_code, price_threshold):
    session = SessionLocal()
    try:
        dest = UserDestination(
            user_id=user_id,
            city=city.strip(),
            iata_code=iata_code.strip().upper(),
            price_threshold=price_threshold,
        )
        session.add(dest)
        session.commit()
        logger.info(f"User {user_id} is now tracking '{city}' under GBP {price_threshold}.")
    except Exception as e:
        session.rollback()
        logger.error(f"Failed to add destination for user {user_id}: {e}")
        raise
    finally:
        session.close()


def get_user_destinations(user_id):
    session = SessionLocal()
    try:
        return (
            session.query(UserDestination)
            .filter(UserDestination.user_id == user_id)
            .order_by(UserDestination.created_at.desc())
            .all()
        )
    finally:
        session.close()


def delete_user_destination(destination_id, user_id):
    """
    Deletes a tracked destination, but only if it belongs to the given
    user — prevents one user from deleting another's row by guessing IDs.
    Returns True if something was deleted, False otherwise.
    """
    session = SessionLocal()
    try:
        dest = (
            session.query(UserDestination)
            .filter(UserDestination.id == destination_id, UserDestination.user_id == user_id)
            .first()
        )
        if dest is None:
            return False
        session.delete(dest)
        session.commit()
        return True
    except Exception as e:
        session.rollback()
        logger.error(f"Failed to delete destination {destination_id} for user {user_id}: {e}")
        return False
    finally:
        session.close()


def get_all_tracked_user_cities():
    """
    Returns the distinct set of (city, iataCode) pairs that at least one
    user has personally added — used by the scheduler to know which extra
    routes to check beyond the Sheety list.
    """
    session = SessionLocal()
    try:
        rows = session.query(UserDestination.city, UserDestination.iata_code).distinct().all()
        return [{"city": city, "iataCode": iata_code} for city, iata_code in rows]
    finally:
        session.close()


def get_matching_user_alerts(city, price):
    """
    Returns a list of {email, name, threshold} for every user whose saved
    threshold for this city is above the given price — i.e. everyone who
    should get a personal alert about this specific deal.
    """
    session = SessionLocal()
    try:
        results = (
            session.query(UserDestination, User)
            .join(User, UserDestination.user_id == User.id)
            .filter(UserDestination.city == city, UserDestination.price_threshold > price)
            .all()
        )
        return [
            {"email": user.email, "name": user.name, "threshold": dest.price_threshold}
            for dest, user in results
        ]
    finally:
        session.close()