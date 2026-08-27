import logging
import time
from functools import wraps
import requests

logger = logging.getLogger(__name__)


def retry_on_failure(
    max_attempts=3,
    delay_seconds=2,
    backoff=2,
    exceptions=(requests.exceptions.RequestException,)
):

    max_attempts = max(1, max_attempts)

    if not isinstance(exceptions, tuple):
        exceptions = (exceptions,)

    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            current_delay = delay_seconds
            for attempt in range(1, max_attempts + 1):
                try:
                    return func(*args, **kwargs)
                except exceptions as e:
                    if attempt == max_attempts:
                        logger.error(
                            f"{func.__name__} failed after {max_attempts} attempts. Giving up. Last error: {e}"
                        )
                        raise
                    logger.warning(
                        f"{func.__name__} failed on attempt {attempt}/{max_attempts} "
                        f"({e}). Retrying in {current_delay}s..."
                    )
                    time.sleep(current_delay)
                    current_delay *= backoff
        return wrapper
    return decorator