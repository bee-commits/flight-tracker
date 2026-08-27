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

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(150), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class UserDestination(Base):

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
    session = SessionLocal()
    try:
        query = session.query(PriceRecord).order_by(PriceRecord.checked_at)
        if city:
            query = query.filter(PriceRecord.city == city)
        return query.all()
    finally:
        session.close()


def get_all_cities():
    session = SessionLocal()
    try:
        rows = session.query(PriceRecord.city).distinct().all()
        return [row[0] for row in rows]
    finally:
        session.close()


def get_lowest_ever(city):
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
    session = SessionLocal()
    try:
        record = session.query(PriceRecord).order_by(PriceRecord.checked_at.desc()).first()
        return record.checked_at if record else None
    finally:
        session.close()


def get_summary(city):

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
    return [get_summary(city) for city in get_all_cities()]


def get_overall_stats():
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

    session = SessionLocal()
    try:
        rows = session.query(UserDestination.city, UserDestination.iata_code).distinct().all()
        return [{"city": city, "iataCode": iata_code} for city, iata_code in rows]
    finally:
        session.close()


def get_matching_user_alerts(city, price):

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