"""
Centralized logging setup for the whole project.

Call setup_logging() once, right at the start of main.py, before
anything else runs. Every other module just does:

    import logging
    logger = logging.getLogger(__name__)

and its log messages automatically get formatted, timestamped, and
written to both the console and logs/flight_deal_finder.log — no
per-file configuration needed.

Using RotatingFileHandler instead of a plain FileHandler means the
log file won't grow forever on a long-running scheduled process —
it caps at 5MB and keeps 3 backups before old logs get discarded.
"""
import logging
import os
from logging.handlers import RotatingFileHandler

LOG_DIR = "logs"
LOG_FILE = os.path.join(LOG_DIR, "flight_deal_finder.log")


def setup_logging(level=logging.INFO):
    root_logger = logging.getLogger()
    if root_logger.handlers:
        # Already configured — e.g. dashboard.py calls this, then imports
        # main.py which calls it again. Skip re-attaching handlers, since
        # that would cause every log line to be printed/written twice.
        return

    os.makedirs(LOG_DIR, exist_ok=True)

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = RotatingFileHandler(
        LOG_FILE, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)

    root_logger.setLevel(level)
    root_logger.addHandler(file_handler)
    root_logger.addHandler(console_handler)

    # Third-party libraries are chatty at INFO/DEBUG level — keep them
    # at WARNING so our own log lines aren't drowned out.
    for noisy_logger in ("urllib3", "requests", "apscheduler", "twilio.http_client"):
        logging.getLogger(noisy_logger).setLevel(logging.WARNING)