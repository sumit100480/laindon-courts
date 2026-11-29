#!/usr/bin/env python3
"""
Builds site/index.html - a web page listing every free badminton slot
(Court 1/2/3, Mon/Wed/Thu/Fri 19:00-20:00 and Sat 10:00-11:00) for the next 365 days
at Laindon Community Centre. Run by GitHub Actions; the page is published with GitHub Pages.
"""
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import court_watch as cw

DAYS = int(os.getenv("LOOKAHEAD_DAYS", "365"))
OUT = Path(__file__).with_name("site")


def fetch_day(day):
    for attempt in range(3):
        try:
            return cw.get_json(f"/api/public/bookings?date={day.isoformat()}")
        except Exception as exc:
            print(f"  retry {day} ({exc})", file=sys.stderr)
            time.sleep(2 * (attempt + 1))
    return None


def collect():
    cw.LOOKAHEAD_DAYS = DAYS
    rooms = cw.court_rooms()
    slots, failed, checked = [], [], 0
    for day in cw.target_days():
        bookings = fetch_day(day)
        if bookings is None:
            failed.append(day.isoformat())
            continue
        checked += 1
        by_time = {}
        for key in cw.free_slots_for_day(day, rooms, bookings):
            d, times, court = key.split("|")
            by_time.setdefault(times, []).append(court)
        for times, courts in sorted(by_time.items()):
            slots.append({"date": day.isoformat(), "time": times, "courts": sorted(courts)})
        time.sleep(0.4)
    return slots, failed, checked


def main():
    slots, failed, checked = collect()
    data = {
        "updated": datetime.now(cw.LONDON).strftime("%a %d %b %Y, %H:%M"),
        "days": DAYS,
        "checked": checked,
        "failed": failed,
        "slots": slots,
        "bookingUrl": cw.BOOKING_PAGE,
    }
    OUT.mkdir(exist_ok=True)
    template = Path(__file__).with_name("template.html").read_text(encoding="utf-8")
    html = template.replace("/*__DATA__*/null", json.dumps(data).replace("</", "<\\/"))
    (OUT / "index.html").write_text(html, encoding="utf-8")
    print(f"{len(slots)} free slot times across {checked} days; failed days: {failed or 'none'}")
    if checked == 0:
        sys.exit("No days could be loaded - not publishing an empty page.")


if __name__ == "__main__":
    main()
