import logging
from logging.handlers import RotatingFileHandler
from config import ROOT

log = logging.getLogger("awg")
log.setLevel(logging.INFO)
handler = RotatingFileHandler(ROOT/"awg.log",maxBytes=500000,backupCount=2,encoding="utf8")
handler.setFormatter(logging.Formatter("%(asctime)s  %(message)s"))
log.addHandler(handler)
