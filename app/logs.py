import logging
import time
from collections import deque
from datetime import datetime, timedelta, timezone

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("schedule_bot")

START_TIME = time.time()

ERR_LOG: deque = deque(maxlen=30)


class ErrBuf(logging.Handler):
    def emit(self, record: logging.LogRecord):
        if record.levelno >= logging.ERROR:
            msg = record.getMessage()
            if record.exc_info and record.exc_info[1]:
                msg += f" — {type(record.exc_info[1]).__name__}: {record.exc_info[1]}"
            ERR_LOG.append((datetime.now(timezone(timedelta(hours=3))), msg))

logging.getLogger().addHandler(ErrBuf())
