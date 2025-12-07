import logging
from logging.handlers import RotatingFileHandler
from .config import settings

def setup_logging():
    root = logging.getLogger()
    root.setLevel(logging.INFO if settings.ENV == "production" else logging.DEBUG)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    root.addHandler(sh)
    fh = RotatingFileHandler("app.log", maxBytes=10_000_000, backupCount=5)
    fh.setFormatter(fmt)
    root.addHandler(fh)

setup_logging()
logger = logging.getLogger(__name__)
