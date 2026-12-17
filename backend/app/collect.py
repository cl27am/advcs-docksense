"""Run the collectors on their own: `python -m app.collect` from backend/.

Start this as early as possible and keep it running. The model can only learn from
history that was saved, and Citi Bike does not publish past dock counts."""
import datetime as dt
import logging
import threading

from . import db
from .collectors import calendar, gbfs, weather


def start_threads(stop: threading.Event) -> list[threading.Thread]:
    conn = db.connect()
    calendar.fill_calendar(conn, dt.date.today() - dt.timedelta(days=30))
    threads = [
        threading.Thread(target=gbfs.run_forever, args=(db.connect(), stop), daemon=True, name="gbfs"),
        threading.Thread(target=weather.run_forever, args=(db.connect(), stop), daemon=True, name="weather"),
    ]
    for t in threads:
        t.start()
    return threads


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    stop = threading.Event()
    start_threads(stop)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        stop.set()
