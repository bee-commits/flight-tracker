"""
Shared retry decorator used across the project.

Wraps a function so that if it raises one of the given exceptions
(network errors, timeouts, etc.), it's automatically retried with
exponential backoff before finally giving up and re-raising.
"""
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
    """
    Decorator factory.

    max_attempts: total number of attempts before giving up (minimum 1)
    delay_seconds: how long to wait before the *first* retry
    backoff: multiplier applied to the delay after each failed attempt
    exceptions: tuple or single class of exception types that trigger a retry.
    """
    # Fix 1: Guard against invalid max_attempts
    max_attempts = max(1, max_attempts)

    # Fix 2: Ensure exceptions is always a tuple for 'except' clause compatibility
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