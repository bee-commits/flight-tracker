import logging
import os
import requests
from dotenv import load_dotenv
from retry_utils import retry_on_failure

load_dotenv()

logger = logging.getLogger(__name__)

SERPAPI_ENDPOINT = "https://serpapi.com/search"


class FlightSearch:

    def __init__(self):
        try:
            self._api_key = os.environ["SERPAPI_API_KEY"]
        except KeyError:
            logger.critical("Missing SERPAPI_API_KEY environment variable in .env file.")
            raise

    @retry_on_failure(max_attempts=3, delay_seconds=2, backoff=2)
    def check_flights(self, origin_city_code, destination_city_code, from_time, to_time, is_direct=True):

        query = {
            "engine": "google_flights",
            "departure_id": origin_city_code,
            "arrival_id": destination_city_code,
            "outbound_date": from_time.strftime("%Y-%m-%d"),
            "return_date": to_time.strftime("%Y-%m-%d"),
            "type": "1",  # Round trip
            "adults": "1",
            "currency": "GBP",
            "api_key": self._api_key,
        }

        if is_direct:
            query["stops"] = "0"

        try:
            response = requests.get(url=SERPAPI_ENDPOINT, params=query, timeout=30)

            response.raise_for_status()
        except requests.exceptions.RequestException as e:
            logger.error(
                f"check_flights() request failed for {origin_city_code} -> {destination_city_code}: {e}"
            )
            raise

        data = response.json()
        if "error" in data:
            logger.error(
                f"SerpAPI error for {origin_city_code} -> {destination_city_code}: {data['error']}"
            )
            return None

        return data