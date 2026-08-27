import logging

logger = logging.getLogger(__name__)


class FlightData:

    def __init__(self, price, origin_airport, destination_airport, out_date, return_date, stops):
        self.price = price
        self.origin_airport = origin_airport
        self.destination_airport = destination_airport
        self.out_date = out_date
        self.return_date = return_date
        self.stops = stops


def find_cheapest_flight(data):

    if data is None or (not data.get("best_flights") and not data.get("other_flights")):
        logger.info("No flight data returned.")
        return FlightData("N/A", "N/A", "N/A", "N/A", "N/A", stops="N/A")

    all_flights = data.get("best_flights", []) + data.get("other_flights", [])

    cheapest_flight = None
    lowest_price = float("inf")

    for flight in all_flights:
        try:
            price = flight.get("price")
            if price is None:
                continue

            legs = flight.get("flights", [])
            if not legs:
                continue

            first_leg = legs[0]
            origin = first_leg.get("departure_airport", {}).get("id", "N/A")
            out_date_raw = first_leg.get("departure_airport", {}).get("time", "")
            out_date = out_date_raw.split(" ")[0] if out_date_raw else "N/A"

            last_leg = legs[-1]
            destination = last_leg.get("arrival_airport", {}).get("id", "N/A")
            return_date_raw = last_leg.get("arrival_airport", {}).get("time", "")
            return_date = return_date_raw.split(" ")[0] if return_date_raw else "N/A"

            nr_stops = len(legs) - 1

            if price < lowest_price:
                lowest_price = price
                cheapest_flight = FlightData(
                    price=lowest_price,
                    origin_airport=origin,
                    destination_airport=destination,
                    out_date=out_date,
                    return_date=return_date,
                    stops=nr_stops
                )
                logger.debug(f"New lowest price found: GBP {lowest_price} to {destination}")

        except (KeyError, IndexError, TypeError) as e:
            logger.warning(f"Error parsing a flight entry: {e}. Skipping it.")
            continue

    if cheapest_flight is None:
        logger.info("No valid flight entries could be parsed.")
        return FlightData("N/A", "N/A", "N/A", "N/A", "N/A", stops="N/A")

    return cheapest_flight