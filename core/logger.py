import logging, os
from logging.handlers import RotatingFileHandler
from config import LOG_FILE

os.makedirs("logs", exist_ok=True)

def get_logger(name: str) -> logging.Logger:
    log = logging.getLogger(name)
    if log.handlers:
        return log
    log.setLevel(logging.INFO)
    fmt = logging.Formatter("[%(asctime)s] %(levelname)s %(name)s: %(message)s", "%H:%M:%S")
    fh = RotatingFileHandler(LOG_FILE, maxBytes=2_000_000, backupCount=2, encoding="utf-8")
    fh.setFormatter(fmt); fh.setLevel(logging.INFO)
    ch = logging.StreamHandler()
    ch.setFormatter(fmt); ch.setLevel(logging.WARNING)
    log.addHandler(fh); log.addHandler(ch)
    return log
