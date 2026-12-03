#!/usr/bin/env python3
"""
Laindon Community Centre - badminton court availability watcher.

Polls the public calendar feed behind https://laindon.club/bookings and sends a
WhatsApp message when Court 1, 2 or 3 is free for one of your target slots.
It only CHECKS availability - it never books anything.

Run once (for cron / GitHub Actions):   python court_watch.py
Run forever, every 5 minutes:           python court_watch.py --loop 300
Test without sending WhatsApp:          python court_watch.py --dry-run
"""
import argparse
import json
import os
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

import requests

# --------------------------------------------------------------------------
# Settings - edit these to change what you are watching for
# --------------------------------------------------------------------------
BASE_URL = "https://laindon.club"
BOOKING_PAGE = f"{BASE_URL}/bookings"
LONDON = ZoneInfo("Europe/London")

COURTS = ["Court 1", "Court 2", "Court 3"]   # matched against the start of the room name

# Weekday (Mon=0 ... Sun=6) -> list of (start, end) in UK local time
TARGET_SLOTS = {
    0: [("19:00", "20:00")],   # Monday
    2: [("19:00", "20:00")],   # Wednesday
    3: [("19:00", "20:00")],   # Thursday
    4: [("19:00", "20:00")],   # Friday
    5: [("10:00", "11:00")],   # Saturday
}

LOOKAHEAD_DAYS = int(os.getenv("LOOKAHEAD_DAYS", "90"))
STATE_FILE = Path(os.getenv("STATE_FILE", Path(__file__).with_name("state.json")))
HEADERS = {"User-Agent": "Mozilla/5.0 (personal court-availability checker)"}

# --------------------------------------------------------------------------
# Fetching
# --------------------------------------------------------------------------
session = requests.Session()
session.headers.update(HEADERS)


def get_json(path):
    # Retry connection problems a few times, waiting longer each time
    for attempt, wait in enumerate([15, 45, 90, None]):
        try:
            r = session.get(f"{BASE_URL}{path}", timeout=20)
            break
        except (requests.ConnectionError, requests.Timeout) as exc:
            if wait is None:
                raise
            print(f"  ! can't reach laindon.club ({type(exc).__name__}); retrying in {wait}s", file=sys.stderr)
            time.sleep(wait)
    r.raise_for_status()
    data = r.json()
    if isinstance(data, dict):  # tolerate a wrapped response
        data = data.get("data") or data.get("rooms") or data.get("bookings") or []
    return data


def court_rooms():
    """Return {room_id: 'Court 1'} for the courts we care about."""
    rooms = {}
    for room in get_json("/api/public/rooms"):
        name = (room.get("name") or "").strip()
        for court in COURTS:
            if name.lower().startswith(court.lower()):
                rooms[room["id"]] = court
    if not rooms:
        raise RuntimeError("Could not find Court 1/2/3 in the rooms list - site may have changed.")
    return rooms


def parse_dt(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(LONDON)


# --------------------------------------------------------------------------
# Availability logic
# --------------------------------------------------------------------------
def free_slots_for_day(day, rooms, bookings):
    """Return set of keys 'YYYY-MM-DD|HH:MM-HH:MM|Court N' that are free."""
    free = set()
    for start_s, end_s in TARGET_SLOTS.get(day.weekday(), []):
        slot_start = datetime.combine(day, datetime.strptime(start_s, "%H:%M").time(), LONDON)
        slot_end = datetime.combine(day, datetime.strptime(end_s, "%H:%M").time(), LONDON)
        if slot_start <= datetime.now(LONDON):
            continue  # already started / in the past
        for room_id, court in rooms.items():
            clash = any(
                b.get("roomId") == room_id
                and parse_dt(b["startDatetime"]) < slot_end
                and parse_dt(b["endDatetime"]) > slot_start
                for b in bookings
            )
            if not clash:
                free.add(f"{day.isoformat()}|{start_s}-{end_s}|{court}")
    return free


# --------------------------------------------------------------------------
# Days to skip: England & Wales bank holidays (+ any extra dates you add)
# --------------------------------------------------------------------------
SKIP_BANK_HOLIDAYS = True
EXTRA_SKIP_DATES = []        # e.g. ["2026-12-24", "2026-12-31"] for other closures

# Backup list, used only if gov.uk can't be reached
FALLBACK_BANK_HOLIDAYS = {
    "2026-01-01", "2026-04-03", "2026-04-06", "2026-05-04", "2026-05-25", "2026-08-31",
    "2026-12-25", "2026-12-28",
    "2027-01-01", "2027-03-26", "2027-03-29", "2027-05-03", "2027-05-31", "2027-08-30",
    "2027-12-27", "2027-12-28",
    "2028-01-03",
}
_skip_cache = None


def skip_dates():
    global _skip_cache
    if _skip_cache is None:
        days = set(EXTRA_SKIP_DATES)
        if SKIP_BANK_HOLIDAYS:
            try:
                r = requests.get("https://www.gov.uk/bank-holidays.json", headers=HEADERS, timeout=20)
                r.raise_for_status()
                days |= {e["date"] for e in r.json()["england-and-wales"]["events"]}
            except Exception as exc:
                print(f"  ! couldn't load gov.uk bank holidays ({exc}); using backup list", file=sys.stderr)
                days |= FALLBACK_BANK_HOLIDAYS
        _skip_cache = days
    return _skip_cache


def target_days():
    today = datetime.now(LONDON).date()
    skip = skip_dates()
    for i in range(LOOKAHEAD_DAYS + 1):
        d = today + timedelta(days=i)
        if d.weekday() in TARGET_SLOTS and d.isoformat() not in skip:
            yield d


def check_availability(previous):
    """Return (free_now, failed_days). Days that failed to load keep their previous state."""
    rooms = court_rooms()
    free_now, failed = set(), []
    for day in target_days():
        try:
            bookings = get_json(f"/api/public/bookings?date={day.isoformat()}")
            free_now |= free_slots_for_day(day, rooms, bookings)
        except Exception as exc:  # network blip - don't treat as "free"
            failed.append(day.isoformat())
            free_now |= {k for k in previous if k.startswith(day.isoformat())}
            print(f"  ! could not load {day}: {exc}", file=sys.stderr)
        time.sleep(0.5)  # be gentle with the site
    return free_now, failed


# --------------------------------------------------------------------------
# State (so you're only alerted about NEW openings, not the same one every run)
# --------------------------------------------------------------------------
def load_state():
    try:
        return set(json.loads(STATE_FILE.read_text()))
    except (FileNotFoundError, ValueError):
        return set()


def save_state(keys):
    today = datetime.now(LONDON).date().isoformat()
    STATE_FILE.write_text(json.dumps(sorted(k for k in keys if k[:10] >= today), indent=1))


# --------------------------------------------------------------------------
# WhatsApp
# --------------------------------------------------------------------------
def format_message(new_keys):
    by_slot = {}
    for key in sorted(new_keys):
        d, times, court = key.split("|")
        by_slot.setdefault((d, times), []).append(court)
    lines = ["🏸 *Badminton court available - Laindon*", ""]
    for (d, times), courts in sorted(by_slot.items()):
        nice = date.fromisoformat(d).strftime("%a %d %b")
        lines.append(f"• {nice}, {times}: {', '.join(courts)}")
    lines += ["", f"Book: {BOOKING_PAGE}"]
    return "\n".join(lines)


def send_whatsapp(text):
    provider = os.getenv("WHATSAPP_PROVIDER", "callmebot").lower()
    if provider == "callmebot":
        phone, apikey = os.environ["WHATSAPP_PHONE"], os.environ["CALLMEBOT_APIKEY"]
        url = (f"https://api.callmebot.com/whatsapp.php?phone={quote(phone)}"
               f"&text={quote(text)}&apikey={quote(apikey)}")
        r = requests.get(url, timeout=30)
    elif provider == "twilio":
        sid, token = os.environ["TWILIO_ACCOUNT_SID"], os.environ["TWILIO_AUTH_TOKEN"]
        r = requests.post(
            f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
            auth=(sid, token),
            data={"From": f"whatsapp:{os.environ['TWILIO_WHATSAPP_FROM']}",
                  "To": f"whatsapp:{os.environ['WHATSAPP_PHONE']}",
                  "Body": text},
            timeout=30,
        )
    else:
        raise ValueError(f"Unknown WHATSAPP_PROVIDER: {provider}")
    r.raise_for_status()


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------
def whatsapp_configured():
    return bool(os.getenv("WHATSAPP_PHONE"))


def run_once(dry_run=False, show_all=False):
    previous = load_state()
    print(f"Checking {LOOKAHEAD_DAYS} days ahead...", flush=True)
    free_now, failed = check_availability(previous)
    new = free_now - previous
    stamp = datetime.now(LONDON).strftime("%Y-%m-%d %H:%M")
    print(f"[{stamp}] free slots: {len(free_now)}, new: {len(new)}, failed days: {failed or 'none'}")
    if show_all and free_now:
        print("\nALL FREE SLOTS:\n" + format_message(free_now) + "\n")
    elif new:
        print("\nNEW FREE SLOTS:\n" + format_message(new) + "\n")
    if new and not dry_run and whatsapp_configured():
        send_whatsapp(format_message(new))
    save_state(free_now)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--loop", type=int, metavar="SECONDS", help="keep running, checking every N seconds")
    ap.add_argument("--dry-run", action="store_true", help="print alerts instead of sending WhatsApp")
    ap.add_argument("--all", action="store_true", help="list every free slot each check, not just new ones")
    ap.add_argument("--days", type=int, help="how many days ahead to check (default 90)")
    args = ap.parse_args()
    global LOOKAHEAD_DAYS
    if args.days:
        LOOKAHEAD_DAYS = args.days
    if not whatsapp_configured():
        print("WhatsApp not set up - results will be shown on screen only.")
    if not args.loop:
        run_once(args.dry_run, args.all)
        return
    while True:
        try:
            run_once(args.dry_run, args.all)
        except Exception as exc:
            print(f"error: {exc}", file=sys.stderr)
        time.sleep(args.loop)


if __name__ == "__main__":
    main()
