import logging
import os
import requests
from dotenv import load_dotenv
from requests.auth import HTTPBasicAuth
from retry_utils import retry_on_failure

load_dotenv()

logger = logging.getLogger(__name__)


class DataManager:

    def __init__(self):
        try:
            self.prices_endpoint = os.environ["SHEETY_PRICES_ENDPOINT"]
            self.users_endpoint = os.environ["SHEETY_USERS_ENDPOINT"]
        except KeyError as e:
            logger.critical(f"Missing required environment variable: {e}")
            raise

        self._user = os.environ.get("SHEETY_USERNAME")
        self._password = os.environ.get("SHEETY_PASSWORD")
        self._token = os.environ.get("SHEETY_TOKEN")

        # Set up authorization: Basic Auth if user/pass present, else Bearer Token
        self._auth = None
        self._headers = {}
        if self._user and self._password:
            self._auth = HTTPBasicAuth(self._user, self._password)
        elif self._token:
            self._headers = {"Authorization": f"Bearer {self._token}"}

        self.destination_data = []
        self.customer_data = []

    @retry_on_failure(max_attempts=3, delay_seconds=2, backoff=2)
    def get_destination_data(self):
        response = requests.get(
            url=self.prices_endpoint,
            auth=self._auth,
            headers=self._headers,
            timeout=10
        )
        response.raise_for_status()
        data = response.json()
        print("sheety data:", data)
        self.destination_data = data.get("prices", [])
        logger.info(f"Fetched {len(self.destination_data)} destinations from Sheety.")
        return self.destination_data

    @retry_on_failure(max_attempts=3, delay_seconds=2, backoff=2)
    def update_lowest_price(self, row_id, new_price):
        new_data = {
            "price": {
                "lowestPrice": new_price
            }
        }
        response = requests.put(
            url=f"{self.prices_endpoint}/{row_id}",
            json=new_data,
            auth=self._auth,
            headers=self._headers,
            timeout=10
        )
        response.raise_for_status()
        logger.info(f"Updated stored lowest price for row {row_id} to GBP {new_price}.")

    @retry_on_failure(max_attempts=3, delay_seconds=2, backoff=2)
    def get_customer_emails(self):
        response = requests.get(
            url=self.users_endpoint,
            auth=self._auth,
            headers=self._headers,
            timeout=10
        )
        response.raise_for_status()
        data = response.json()
        self.customer_data = data.get("users", [])
        logger.info(f"Fetched {len(self.customer_data)} customer email(s) from Sheety.")
        return self.customer_data