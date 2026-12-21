"""Public calendar view: Proton Calendar share link -> 12-month markdown page.

Proton Calendar has no public API/CalDAV, but offers an official read-only
share link per calendar that serves plaintext iCalendar. This module fetches
that ICS, expands recurring events, and renders a rolling 12-month overview as
GitHub-flavored markdown for the repository wiki (see CALENDAR_PLAN.md).

Only title + start/end + duration are rendered; attendees, descriptions and
locations never leave the parser. Pending invitations (STATUS:TENTATIVE or
attendee PARTSTAT=NEEDS-ACTION) are rendered as fully booked events.
"""
import argparse
import datetime as dt
import os
import sys
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Sequence

import icalendar
import recurring_ical_events

MAANDEN = ['januari', 'februari', 'maart', 'april', 'mei', 'juni', 'juli',
           'augustus', 'september', 'oktober', 'november', 'december']
DAGEN = ['ma', 'di', 'wo', 'do', 'vr', 'za', 'zo']
UTC = dt.timezone.utc


@dataclass
class Event:
    title: str
    start: dt.datetime  # aware
    end: dt.datetime    # aware
    all_day: bool


def fetch_ics(url: str, timeout: int = 30) -> bytes:
    """Download the shared calendar ICS (the URL is a secret: never log it)."""
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return response.read()


def _as_aware(value: dt.date | dt.datetime, default_tz: dt.tzinfo) -> dt.datetime:
    """Normalize an ICS DTSTART/DTEND to an aware datetime.

    All-day (VALUE=DATE) values decode to a plain date; anchor them at midnight
    in the calendar's default timezone.
    """
    if isinstance(value, dt.datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=default_tz)
    return dt.datetime.combine(value, dt.time.min, tzinfo=default_tz)


def parse_events(ics: bytes, window_start: dt.datetime, window_end: dt.datetime) -> list[Event]:
    """Parse VEVENTs (recurrences expanded) overlapping [window_start, window_end)."""
    from zoneinfo import ZoneInfo

    calendar = icalendar.Calendar.from_ical(ics)
    # Anchor all-day (VALUE=DATE) events at midnight in the calendar's timezone.
    default_tz: dt.tzinfo = UTC
    xwr = calendar.get('X-WR-TIMEZONE')
    if xwr:
        try:
            default_tz = ZoneInfo(str(xwr))
        except Exception:  # unknown tz names fall back to UTC
            default_tz = UTC

    events: list[Event] = []
    for component in recurring_ical_events.of(calendar).between(window_start, window_end):
        raw_start = component.decoded('DTSTART')
        # recurring_ical_events synthesizes a missing DTEND per RFC 5545
        # (all-day: +1 day, timed: same as DTSTART), so raw_end is None only
        # if that library behavior ever changes; keep a defensive fallback.
        raw_end = component.decoded('DTEND', None)
        all_day = not isinstance(raw_start, dt.datetime)
        start = _as_aware(raw_start, default_tz)
        if raw_end is None:  # pragma: no cover - defensive, see comment above
            end = start + dt.timedelta(days=1) if all_day else start
        else:
            end = _as_aware(raw_end, default_tz)
        title = str(component.get('SUMMARY', '') or '').strip() or '(zonder titel)'
        events.append(Event(title=title, start=start, end=end, all_day=all_day))
    events.sort(key=lambda e: (e.start, e.title))
    return events


def format_duration(start: dt.datetime, end: dt.datetime) -> str:
    """Human duration: '3h', '5h15m', '45m'."""
    minutes = int((end - start).total_seconds() // 60)
    if minutes < 60:
        return f'{minutes}m'
    hours, rest = divmod(minutes, 60)
    return f'{hours}h' if rest == 0 else f'{hours}h{rest:02d}m'


def sanitize_title(title: str) -> str:
    """Make a title safe for a markdown table cell."""
    return title.replace('|', '\\|').replace('\r', ' ').replace('\n', ' ').strip()


def _event_line(event: Event) -> str:
    title = sanitize_title(event.title)
    if event.all_day:
        return f'{title} (hele dag)'
    return f'{title} — {event.start:%H:%M}\u2013{event.end:%H:%M} ({format_duration(event.start, event.end)})'


def _month_grid(year: int, month: int, lines_by_day: dict[dt.date, list[str]]) -> list[str]:
    """One markdown table (Mon-Sun weeks) for a month."""
    first = dt.date(year, month, 1)
    if month == 12:
        next_month = dt.date(year + 1, 1, 1)
    else:
        next_month = dt.date(year, month + 1, 1)
    last = next_month - dt.timedelta(days=1)

    rows = [f'| {" | ".join(DAGEN)} |', f'| {" | ".join(["---"] * 7)} |']
    week_start = first - dt.timedelta(days=first.weekday())  # Monday on/before the 1st
    while week_start <= last:
        cells = []
        for offset in range(7):
            day = week_start + dt.timedelta(days=offset)
            if day.month != month:
                cells.append('')
                continue
            cell = f'**{day.day}**'
            if lines_by_day.get(day):
                cell += '<br>' + '<br>'.join(lines_by_day[day])
            cells.append(cell)
        rows.append(f'| {" | ".join(cells)} |')
        week_start += dt.timedelta(days=7)
    return rows


def render_markdown(events: list[Event], now: dt.datetime, months: int = 12) -> str:
    """Render the rolling 12-month calendar page (Dutch labels)."""
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    now = now.astimezone(UTC)

    # Bucket event lines per day. Timed events render on their start day;
    # all-day events on every day they cover (ICS all-day DTEND is exclusive).
    lines_by_day: dict[dt.date, list[str]] = {}
    for event in events:
        line = _event_line(event)
        if event.all_day:
            day = event.start.date()
            last_day = (event.end - dt.timedelta(microseconds=1)).date() if event.end > event.start else day
            while day <= last_day:
                lines_by_day.setdefault(day, []).append(line)
                day += dt.timedelta(days=1)
        else:
            lines_by_day.setdefault(event.start.date(), []).append(line)

    out = [
        '# Kalender Atelier Miereveld',
        '',
        f'_Laatst bijgewerkt: {now:%Y-%m-%d %H:%M} UTC — bron: Proton Calendar '
        '(alleen-lezen share-link; reserveringen staan er volledig in)_',
        '',
    ]
    year, month = now.year, now.month
    for _ in range(months):
        out.append(f'## {MAANDEN[month - 1]} {year}')
        out.append('')
        out.extend(_month_grid(year, month, lines_by_day))
        out.append('')
        if month == 12:
            year, month = year + 1, 1
        else:
            month += 1
    return '\n'.join(out).rstrip() + '\n'


def window_bounds(now: dt.datetime, months: int) -> tuple[dt.datetime, dt.datetime]:
    """[first day of the current month, first day after `months` months), in UTC."""
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    start = now.astimezone(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    year, month = (start.year + 1, 1) if start.month == 12 else (start.year, start.month + 1)
    for _ in range(months - 1):
        if month == 12:
            year, month = year + 1, 1
        else:
            month += 1
    return start, dt.datetime(year, month, 1, tzinfo=UTC)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog='calendar',
        description='Render the public calendar page from a Proton Calendar share ICS.',
    )
    parser.add_argument('--ics', help='Local ICS file (default: fetch from $CALENDAR_ICS_URL)')
    parser.add_argument('--out', help='Output markdown file (default: stdout)')
    parser.add_argument('--months', type=int, default=12, help='Number of months to render (default: 12)')
    args = parser.parse_args(argv)

    if args.ics:
        ics = Path(args.ics).read_bytes()
    else:
        url = os.environ.get('CALENDAR_ICS_URL', '').strip()
        if not url:
            print('CALENDAR_ICS_URL is not set (put the Proton share link in .env or the environment)',
                  file=sys.stderr)
            return 1
        ics = fetch_ics(url)

    now = dt.datetime.now(UTC)
    window_start, window_end = window_bounds(now, args.months)
    events = parse_events(ics, window_start, window_end)
    page = render_markdown(events, now, months=args.months)
    if args.out:
        Path(args.out).write_text(page, encoding='utf-8')
        print(f'Wrote {args.out} ({len(events)} events, {args.months} months)')
    else:
        sys.stdout.write(page)
    return 0
