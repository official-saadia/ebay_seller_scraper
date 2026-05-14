import os
import logging
from logging.handlers import TimedRotatingFileHandler


def setup_rotating_logger(log_path: str, log_name: str = "app.log"):
    """
    Create and return a logger that writes to a daily rotating log file
    and also prints to the console.

    Creates the log directory if it doesn't exist.
    Log files are rotated at midnight and kept for 250 days.

    Args:
        log_path: Folder where log files will be saved.
        log_name: Name of the log file (default: 'app.log').

    Returns:
        A configured Python logger instance.
    """
    os.makedirs(log_path, exist_ok=True)
    full_path = os.path.join(log_path, log_name)

    logger = logging.getLogger(log_name)
    logger.setLevel(logging.INFO)
    logger.propagate = False

    if not logger.handlers:
        # Rotate at midnight, keep last 250 days of logs
        handler = TimedRotatingFileHandler(
            full_path,
            when="midnight",
            interval=1,
            backupCount=250,
            encoding="utf-8",
            utc=False,
        )
        handler.suffix = "%Y-%m-%d"

        formatter = logging.Formatter(
            "%(asctime)s [%(levelname)s] %(filename)s:%(lineno)d - %(message)s"
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)

        # Also print logs to the terminal
        console_handler = logging.StreamHandler()
        console_handler.setFormatter(formatter)
        logger.addHandler(console_handler)

    return logger
