import argparse
import logging
from datetime import datetime, timedelta
from logger_config import setup_logging


setup_logging()

import requests_cache
from apscheduler.schedulers.blocking import BlockingScheduler
from charts import generate_all_charts
from data_manager import DataManager
from database import get_all_tracked_user_cities, get_matching_user_alerts, init_db, save_price_check
from flight_data import find_cheapest_flight
from flight_search import FlightSearch
from notification_manager import NotificationManager

logger = logging.getLogger(__name__)

ORIGIN_CITY_IATA = "LHR"  # London Heathrow

SCHEDULE_INTERVAL_HOURS = 6

init_db()


requests_cache.install_cache(
    "flight_cache",
    urls_expire_after={
        "*.sheety.co*": requests_cache.DO_NOT_CACHE,
        "*": 3600,
    }
)


def get_cheapest_flight_for_destination(flight_search, destination, from_time, to_time):

    try:
        flights = flight_search.check_flights(
            ORIGIN_CITY_IATA,
            destination["iataCode"],
            from_time=from_time,
            to_time=to_time,
        )
        cheapest_flight = find_cheapest_flight(flights)

        if cheapest_flight.price == "N/A":
            logger.info(f"No direct flight to {destination['city']}. Checking indirect flights...")
            stopover_flights = flight_search.check_flights(
                ORIGIN_CITY_IATA,
                destination["iataCode"],
                from_time=from_time,
                to_time=to_time,
                is_direct=False,
            )
            cheapest_flight = find_cheapest_flight(stopover_flights)

        return cheapest_flight
    except Exception as e:
        logger.error(f"Flight check failed for '{destination['city']}': {e}")
        return None


def build_alert_message(cheapest_flight):
    if cheapest_flight.stops == 0:
        return (
            f"Low price alert! Only GBP {cheapest_flight.price} to fly direct "
            f"from {cheapest_flight.origin_airport} to {cheapest_flight.destination_airport}, "
            f"on {cheapest_flight.out_date} until {cheapest_flight.return_date}."
        )
    return (
        f"Low price alert! Only GBP {cheapest_flight.price} to fly "
        f"from {cheapest_flight.origin_airport} to {cheapest_flight.destination_airport}, "
        f"with {cheapest_flight.stops} stop(s) "
        f"departing on {cheapest_flight.out_date} and returning on {cheapest_flight.return_date}."
    )


def send_alerts(notification_manager, message, customer_email_list):

    try:
        notification_manager.send_whatsapp(message_body=message)
    except Exception as e:
        logger.error(f"Failed to send WhatsApp alert: {e}")

    try:
        notification_manager.send_emails(email_list=customer_email_list, email_body=message)
    except Exception as e:
        logger.error(f"Failed to send email alerts: {e}")


def check_user_tracked_destinations(flight_search, notification_manager, tomorrow, six_months_from_today,
                                    already_checked_iata_codes):

    user_cities = get_all_tracked_user_cities()
    checked = 0
    personal_alerts_sent = 0

    for destination in user_cities:
        if destination["iataCode"] in already_checked_iata_codes:
            continue

        logger.info(f"Getting flights for user-tracked destination {destination['city']}...")
        cheapest_flight = get_cheapest_flight_for_destination(
            flight_search, destination, tomorrow, six_months_from_today
        )

        if cheapest_flight is None or cheapest_flight.price == "N/A":
            continue

        checked += 1
        logger.info(f"{destination['city']}: cheapest found is GBP {cheapest_flight.price}")

        matches = get_matching_user_alerts(destination["city"], cheapest_flight.price)

        save_price_check(
            city=destination["city"],
            iata_code=destination["iataCode"],
            price=cheapest_flight.price,
            stops=cheapest_flight.stops,
            out_date=cheapest_flight.out_date,
            return_date=cheapest_flight.return_date,
            was_alert=bool(matches),
        )

        for match in matches:
            message = (
                f"Price alert! {destination['city']} is now GBP {cheapest_flight.price} "
                f"— below your saved threshold of GBP {match['threshold']:.0f}."
            )
            try:
                notification_manager.send_emails(email_list=[match["email"]], email_body=message)
                personal_alerts_sent += 1
            except Exception as e:
                logger.error(f"Failed to alert {match['email']} about {destination['city']}: {e}")

    logger.info(
        f"User-tracked destinations: {checked} checked, {personal_alerts_sent} personalized alert(s) sent."
    )


def run_price_check():

    logger.info("=== Starting price check run ===")

    try:
        data_manager = DataManager()
        sheet_data = data_manager.get_destination_data()
        flight_search = FlightSearch()
        notification_manager = NotificationManager()
        customer_data = data_manager.get_customer_emails()

        customer_email_list = [
            row.get("whatIsYourEmailAddress")
            or row.get("whatIsYourEmail")
            or row.get("email")
            or row.get("emailAddress")
            for row in customer_data
            if isinstance(row, dict)
        ]
        customer_email_list = [email for email in customer_email_list if email]

        print("customer emails:", customer_email_list)
    except Exception as e:
        logger.critical(f"Startup failed — could not initialize services: {e}")
        return

    tomorrow = datetime.now() + timedelta(days=1)
    six_months_from_today = datetime.now() + timedelta(days=6 * 30)

    destinations_checked = 0
    destinations_failed = 0
    alerts_sent = 0

    for destination in sheet_data:
        logger.info(f"Getting flights for {destination['city']}...")
        cheapest_flight = get_cheapest_flight_for_destination(
            flight_search, destination, tomorrow, six_months_from_today
        )

        if cheapest_flight is None:
            destinations_failed += 1
            continue

        destinations_checked += 1

        if cheapest_flight.price == "N/A":
            logger.info(f"{destination['city']}: no flights found (direct or indirect).")
            continue

        logger.info(f"{destination['city']}: cheapest found is GBP {cheapest_flight.price}")

        is_new_low = cheapest_flight.price < destination["lowestPrice"]


        save_price_check(
            city=destination["city"],
            iata_code=destination["iataCode"],
            price=cheapest_flight.price,
            stops=cheapest_flight.stops,
            out_date=cheapest_flight.out_date,
            return_date=cheapest_flight.return_date,
            was_alert=is_new_low,
        )

        if is_new_low:
            try:
                data_manager.update_lowest_price(destination["id"], cheapest_flight.price)
            except Exception as e:
                logger.error(f"Failed to update stored lowest price for '{destination['city']}': {e}")

            message = build_alert_message(cheapest_flight)
            logger.info(f"Price drop found for {destination['city']}! Sending alerts.")
            send_alerts(notification_manager, message, customer_email_list)
            alerts_sent += 1

    sheety_iata_codes = {d["iataCode"] for d in sheet_data}
    check_user_tracked_destinations(
        flight_search, notification_manager, tomorrow, six_months_from_today, sheety_iata_codes
    )

    generate_all_charts()

    logger.info(
        f"=== Run complete: {destinations_checked} checked, "
        f"{destinations_failed} failed, {alerts_sent} alert(s) sent ==="
    )


def main():
    parser = argparse.ArgumentParser(description="Flight Deal Finder")
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run a single price check immediately and exit, instead of starting the scheduler."
    )
    parser.add_argument(
        "--charts-only",
        action="store_true",
        help="Regenerate charts from existing price history and exit, without calling any APIs."
    )
    args = parser.parse_args()

    if args.charts_only:
        logger.info("Regenerating charts from existing price history...")
        generate_all_charts()
        return

    if args.once:
        run_price_check()
        return

    scheduler = BlockingScheduler()
    scheduler.add_job(
        run_price_check,
        trigger="interval",
        hours=SCHEDULE_INTERVAL_HOURS,
        next_run_time=datetime.now(),  # also run immediately on startup
    )
    logger.info(
        f"Scheduler started. Checking prices every {SCHEDULE_INTERVAL_HOURS} hour(s). Press Ctrl+C to stop."
    )

    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        logger.info("Scheduler stopped by user.")


if __name__ == "__main__":
    main()