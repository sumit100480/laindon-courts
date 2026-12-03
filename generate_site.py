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

DAYS = int(os.getenv("LOOKAHEAD_DAYS", "56"))   # 8 weeks
OUT = Path(__file__).with_name("site")


def fetch_day(day):
    try:
        return cw.get_json(f"/api/public/bookings?date={day.isoformat()}")  # retries inside
    except Exception as exc:
        print(f"  ! failed {day} ({exc})", file=sys.stderr)
        return None


def collect():
    cw.LOOKAHEAD_DAYS = DAYS
    rooms = cw.court_rooms()
    slots, failed, checked, in_a_row = [], [], 0, 0
    for day in cw.target_days():
        bookings = fetch_day(day)
        if bookings is None:
            failed.append(day.isoformat())
            in_a_row += 1
            if in_a_row >= 3:
                sys.exit("laindon.club stopped responding - giving up this run; the next run will try again.")
            continue
        in_a_row = 0
        checked += 1
        by_time = {}
        for key in cw.free_slots_for_day(day, rooms, bookings):
            d, times, court = key.split("|")
            by_time.setdefault(times, []).append(court)
        for times, courts in sorted(by_time.items()):
            slots.append({"date": day.isoformat(), "time": times, "courts": sorted(courts)})
        time.sleep(0.4)
    return slots, failed, checked


ALERT_DAYS = int(os.getenv("ALERT_DAYS", "7"))
ALERT_STATE = Path(__file__).with_name("alert_state.json")
SITE_URL = os.getenv("SITE_URL", "https://sumit100480.github.io/laindon-courts/")


def slot_keys(slots):
    return {f"{s['date']}|{s['time']}|{c}" for s in slots for c in s["courts"]}


def send_email(subject, text, html):
    import smtplib
    from email.message import EmailMessage

    user, password = os.getenv("SMTP_USER"), os.getenv("SMTP_PASS")
    to = [a.strip() for a in os.getenv("ALERT_TO", user or "").split(",") if a.strip()]
    if not (user and password and to):
        print("Email not configured (SMTP_USER / SMTP_PASS / ALERT_TO) - skipping email.")
        return False
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, user, ", ".join(to)
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    host = os.getenv("SMTP_HOST", "smtp.gmail.com")
    port = int(os.getenv("SMTP_PORT", "465"))
    if port == 465:
        with smtplib.SMTP_SSL(host, port, timeout=30) as s:
            s.login(user, password)
            s.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=30) as s:
            s.starttls()
            s.login(user, password)
            s.send_message(msg)
    return True


def email_alerts(slots, failed):
    """Email any slot in the next ALERT_DAYS days that we haven't already emailed about."""
    from datetime import timedelta

    today = datetime.now(cw.LONDON).date()
    cutoff = (today + timedelta(days=ALERT_DAYS)).isoformat()
    soon = [s for s in slots if s["date"] <= cutoff]
    free_soon = slot_keys(soon)

    try:
        already = set(json.loads(ALERT_STATE.read_text()))
    except (FileNotFoundError, ValueError):
        already = set()

    # Days that failed to load: keep their old "already emailed" entries so we don't re-send.
    kept = {k for k in already if k[:10] in failed}
    new = free_soon - already

    if new:
        rows = sorted(new)
        lines = []
        for key in rows:
            d, times, court = key.split("|")
            nice = datetime.fromisoformat(d).strftime("%a %d %b")
            lines.append((nice, times.replace("-", "–"), court))
        first = lines[0]
        more = f" (+{len(lines) - 1} more)" if len(lines) > 1 else ""
        subject = f"🏸 Court free: {first[0]} {first[1]}, {first[2]}{more}"
        text = "Badminton court(s) now free at Laindon in the next {} days:\n\n{}\n\nBook: {}\nAll free slots: {}\n".format(
            ALERT_DAYS, "\n".join(f"• {a}, {b}: {c}" for a, b, c in lines), cw.BOOKING_PAGE, SITE_URL)
        html = (
            "<p>Badminton court(s) now free at Laindon in the next {} days:</p><ul>{}</ul>"
            '<p><a href="{}"><b>Book on laindon.club →</b></a><br><a href="{}">See all free slots</a></p>'
        ).format(ALERT_DAYS, "".join(f"<li><b>{a}</b>, {b}: {c}</li>" for a, b, c in lines),
                 cw.BOOKING_PAGE, SITE_URL)
        print(text)
        try:
            if not send_email(subject, text, html):
                new = set()  # not configured: don't mark as sent
        except Exception as exc:
            print(f"Email failed: {exc}", file=sys.stderr)
            new = set()  # try again next run
    else:
        print(f"No new free slots in the next {ALERT_DAYS} days.")

    # Remember what's been emailed and is still free (so a slot that gets booked and freed again re-alerts).
    ALERT_STATE.write_text(json.dumps(sorted((already & free_soon) | new | kept), indent=1))


def main():
    slots, failed, checked = collect()
    if checked:
        email_alerts(slots, failed)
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
