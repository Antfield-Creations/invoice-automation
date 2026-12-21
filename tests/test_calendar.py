import datetime as dt

from invoice_automation import calendar
from invoice_automation.calendar import (
    Event,
    fetch_ics,
    format_duration,
    main,
    parse_events,
    render_markdown,
    sanitize_title,
    window_bounds,
)

UTC = dt.timezone.utc
AMS = dt.timezone(dt.timedelta(hours=1))  # winter time in Europe/Amsterdam


def ics(*vevents: str, xwr_tz: str = 'Europe/Brussels') -> bytes:
    header = (
        'BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Test//EN\r\n'
        f'X-WR-TIMEZONE:{xwr_tz}\r\n'
    )
    return (header + ''.join(vevents) + 'END:VCALENDAR\r\n').encode()


def vevent(body: str) -> str:
    return f'BEGIN:VEVENT\r\n{body}\r\nEND:VEVENT\r\n'


PHOTOSHOOT = vevent(
    'UID:1\r\nDTSTART;TZID=Europe/Amsterdam:20261222T130000\r\n'
    'DTEND;TZID=Europe/Amsterdam:20261222T181500\r\nSTATUS:CONFIRMED\r\n'
    "SUMMARY:Gereserveerd: Rein maakt foto's in atelier\r\n"
)

WINDOW_START = dt.datetime(2026, 12, 1, tzinfo=UTC)
WINDOW_END = dt.datetime(2027, 12, 1, tzinfo=UTC)


def test_fetch_ics_reads_url(monkeypatch):
    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b'BEGIN:VCALENDAR'

    seen = {}

    def fake_urlopen(url, timeout=None):
        seen['url'], seen['timeout'] = url, timeout
        return FakeResponse()

    monkeypatch.setattr(calendar.urllib.request, 'urlopen', fake_urlopen)
    assert fetch_ics('https://example.test/cal.ics') == b'BEGIN:VCALENDAR'
    assert seen == {'url': 'https://example.test/cal.ics', 'timeout': 30}


def test_parse_timed_event_with_tzid():
    events = parse_events(ics(PHOTOSHOOT), WINDOW_START, WINDOW_END)
    assert len(events) == 1
    event = events[0]
    assert event.title == "Gereserveerd: Rein maakt foto's in atelier"
    assert event.start == dt.datetime(2026, 12, 22, 13, 0, tzinfo=AMS)
    assert event.end == dt.datetime(2026, 12, 22, 18, 15, tzinfo=AMS)
    assert event.all_day is False


def test_parse_all_day_single_day_without_dtend():
    # all-day DTEND is optional; without it the event lasts one day
    event_ics = vevent('UID:2\r\nDTSTART;VALUE=DATE:20270110\r\nSUMMARY:Open dag\r\n')
    events = parse_events(ics(event_ics), WINDOW_START, WINDOW_END)
    assert len(events) == 1
    assert events[0].all_day is True
    assert events[0].start.date() == dt.date(2027, 1, 10)
    assert events[0].end == events[0].start + dt.timedelta(days=1)


def test_parse_all_day_multi_day_dtend_is_exclusive():
    event_ics = vevent(
        'UID:3\r\nDTSTART;VALUE=DATE:20270105\r\nDTEND;VALUE=DATE:20270108\r\nSUMMARY:Expositie\r\n'
    )
    events = parse_events(ics(event_ics), WINDOW_START, WINDOW_END)
    assert events[0].start.date() == dt.date(2027, 1, 5)
    assert events[0].end.date() == dt.date(2027, 1, 8)  # exclusive end, kept as-is


def test_parse_floating_time_uses_calendar_timezone():
    # no TZID: floating time anchored to X-WR-TIMEZONE
    event_ics = vevent('UID:4\r\nDTSTART:20270220T190000\r\nDTEND:20270220T210000\r\nSUMMARY:Vergadering\r\n')
    events = parse_events(ics(event_ics), WINDOW_START, WINDOW_END)
    assert events[0].start.tzinfo is not None
    assert events[0].start.hour == 19


def test_parse_unknown_calendar_timezone_falls_back_to_utc():
    event_ics = vevent('UID:5\r\nDTSTART;VALUE=DATE:20270110\r\nSUMMARY:Open dag\r\n')
    events = parse_events(ics(event_ics, xwr_tz='Mars/Olympus_Mons'), WINDOW_START, WINDOW_END)
    assert events[0].start.tzinfo == UTC


def test_parse_timed_event_without_dtend_ends_at_start():
    event_ics = vevent('UID:10\r\nDTSTART;TZID=Europe/Amsterdam:20270310T200000\r\nSUMMARY:Korte meeting\r\n')
    events = parse_events(ics(event_ics), WINDOW_START, WINDOW_END)
    assert events[0].all_day is False
    assert events[0].end == events[0].start


def test_parse_missing_summary_gets_placeholder():
    event_ics = vevent('UID:6\r\nDTSTART;TZID=Europe/Amsterdam:20270301T100000\r\n'
                       'DTEND;TZID=Europe/Amsterdam:20270301T110000\r\n')
    events = parse_events(ics(event_ics), WINDOW_START, WINDOW_END)
    assert events[0].title == '(zonder titel)'


def test_parse_tentative_invitation_is_a_normal_booked_event():
    # pending invitations must render as fully booked: STATUS is ignored
    tentative = vevent(
        'UID:7\r\nDTSTART;TZID=Europe/Amsterdam:20270115T140000\r\n'
        'DTEND;TZID=Europe/Amsterdam:20270115T160000\r\nSTATUS:TENTATIVE\r\nSUMMARY:Fotoshoot (uitnodiging)\r\n'
    )
    events = parse_events(ics(tentative), WINDOW_START, WINDOW_END)
    assert len(events) == 1
    assert events[0].title == 'Fotoshoot (uitnodiging)'


def test_parse_recurring_weekly_event_expands_across_months():
    recurring = vevent(
        'UID:8\r\nDTSTART;TZID=Europe/Amsterdam:20270105T193000\r\n'
        'DTEND;TZID=Europe/Amsterdam:20270105T213000\r\n'
        'RRULE:FREQ=WEEKLY;BYDAY=TU\r\nSUMMARY:Open atelier\r\n'
    )
    events = parse_events(ics(recurring), WINDOW_START, WINDOW_END)
    tuesdays = [e for e in events if e.title == 'Open atelier']
    assert len(tuesdays) > 40  # roughly weekly for a year
    assert {e.start.month for e in tuesdays} >= {1, 6, 11}  # spans the window
    assert all(e.start.weekday() == 1 for e in tuesdays)


def test_parse_excludes_events_outside_window():
    far_away = vevent(
        'UID:9\r\nDTSTART;TZID=Europe/Amsterdam:20300101T100000\r\n'
        'DTEND;TZID=Europe/Amsterdam:20300101T110000\r\nSUMMARY:Ver weg\r\n'
    )
    assert parse_events(ics(far_away), WINDOW_START, WINDOW_END) == []


def test_parse_events_are_sorted():
    late = vevent('UID:b\r\nDTSTART;TZID=Europe/Amsterdam:20270101T200000\r\n'
                  'DTEND;TZID=Europe/Amsterdam:20270101T210000\r\nSUMMARY:LaAT\r\n')
    early = vevent('UID:a\r\nDTSTART;TZID=Europe/Amsterdam:20270101T080000\r\n'
                   'DTEND;TZID=Europe/Amsterdam:20270101T090000\r\nSUMMARY:Vroeg\r\n')
    events = parse_events(ics(late, early), WINDOW_START, WINDOW_END)
    assert [e.title for e in events] == ['Vroeg', 'LaAT']


def test_format_duration():
    start = dt.datetime(2026, 12, 22, 13, 0, tzinfo=UTC)
    assert format_duration(start, start + dt.timedelta(minutes=45)) == '45m'
    assert format_duration(start, start + dt.timedelta(hours=3)) == '3h'
    assert format_duration(start, start + dt.timedelta(hours=5, minutes=15)) == '5h15m'


def test_sanitize_title_escapes_table_breakers():
    assert sanitize_title('a|b\rc\nd') == 'a\\|b c d'


def _event(title, start, end, all_day=False):
    return Event(title=title, start=start, end=end, all_day=all_day)


def test_render_timed_event_line():
    event = _event('Fotoshoot', dt.datetime(2026, 12, 22, 13, 0, tzinfo=AMS),
                   dt.datetime(2026, 12, 22, 18, 15, tzinfo=AMS))
    page = render_markdown([event], dt.datetime(2026, 12, 21, tzinfo=UTC))
    assert "**22**<br>Fotoshoot — 13:00–18:15 (5h15m)" in page


def test_render_all_day_event_on_every_covered_day():
    event = _event('Expositie', dt.datetime(2027, 1, 5, tzinfo=UTC),
                   dt.datetime(2027, 1, 8, tzinfo=UTC), all_day=True)
    page = render_markdown([event], dt.datetime(2026, 12, 21, tzinfo=UTC))
    # DTEND is exclusive: covered days are 5, 6 and 7 January
    assert page.count('Expositie (hele dag)') == 3
    assert '**5**<br>Expositie (hele dag)' in page
    assert '**7**<br>Expositie (hele dag)' in page
    assert '**8**<br>Expositie' not in page


def test_render_all_day_zero_length_covers_start_day():
    event = _event('Kort', dt.datetime(2027, 2, 1, tzinfo=UTC),
                   dt.datetime(2027, 2, 1, tzinfo=UTC), all_day=True)
    page = render_markdown([event], dt.datetime(2026, 12, 21, tzinfo=UTC))
    assert page.count('Kort (hele dag)') == 1


def test_render_rolling_twelve_months_with_december_rollover():
    page = render_markdown([], dt.datetime(2026, 12, 21, tzinfo=UTC))
    sections = [line for line in page.splitlines() if line.startswith('## ')]
    assert len(sections) == 12
    assert sections[0] == '## december 2026'
    assert sections[1] == '## januari 2027'
    assert sections[-1] == '## november 2027'
    assert page.startswith('# Kalender Atelier Miereveld')
    assert 'Laatst bijgewerkt: 2026-12-21' in page


def test_render_accepts_naive_now_and_custom_month_count():
    page = render_markdown([], dt.datetime(2027, 3, 15), months=3)
    sections = [line for line in page.splitlines() if line.startswith('## ')]
    assert sections == ['## maart 2027', '## april 2027', '## mei 2027']


def test_render_month_grid_pads_weeks_with_empty_cells():
    # 1 Feb 2027 is a Monday: no leading empty cells; 28 days = exactly 4 rows
    page = render_markdown([], dt.datetime(2027, 2, 1, tzinfo=UTC), months=1)
    rows = [line for line in page.splitlines() if line.startswith('| **')]
    assert len(rows) == 4
    assert rows[0].startswith('| **1** | **2** |')


def test_window_bounds_december_rollover():
    start, end = window_bounds(dt.datetime(2026, 12, 23, 10, 0, tzinfo=UTC), 12)
    assert start == dt.datetime(2026, 12, 1, tzinfo=UTC)
    assert end == dt.datetime(2027, 12, 1, tzinfo=UTC)


def test_window_bounds_rolls_over_inside_the_loop():
    # November start: the loop itself crosses December -> January
    start, end = window_bounds(dt.datetime(2026, 11, 5, tzinfo=UTC), 12)
    assert (start, end) == (dt.datetime(2026, 11, 1, tzinfo=UTC), dt.datetime(2027, 11, 1, tzinfo=UTC))


def test_window_bounds_single_month_and_naive_now():
    start, end = window_bounds(dt.datetime(2027, 6, 15, 12, 0), 1)
    assert (start, end) == (dt.datetime(2027, 6, 1, tzinfo=UTC), dt.datetime(2027, 7, 1, tzinfo=UTC))


def test_main_renders_from_local_ics_file(tmp_path, capsys):
    ics_file = tmp_path / 'calendar.ics'
    ics_file.write_bytes(ics(PHOTOSHOOT))
    out = tmp_path / 'page.md'
    assert main(['--ics', str(ics_file), '--out', str(out)]) == 0
    page = out.read_text(encoding='utf-8')
    assert "Rein maakt foto's in atelier" in page
    assert 'Wrote' in capsys.readouterr().out


def test_main_prints_to_stdout_without_out(tmp_path, capsys):
    ics_file = tmp_path / 'calendar.ics'
    ics_file.write_bytes(ics(PHOTOSHOOT))
    assert main(['--ics', str(ics_file), '--months', '2']) == 0
    assert capsys.readouterr().out.startswith('# Kalender Atelier Miereveld')


def test_main_without_ics_url_fails(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv('CALENDAR_ICS_URL', raising=False)
    monkeypatch.chdir(tmp_path)
    assert main([]) == 1
    assert 'CALENDAR_ICS_URL is not set' in capsys.readouterr().err


def test_main_fetches_from_env_url(monkeypatch, tmp_path):
    monkeypatch.setenv('CALENDAR_ICS_URL', 'https://example.test/cal.ics')
    monkeypatch.setattr(calendar, 'fetch_ics', lambda url: ics(PHOTOSHOOT))
    out = tmp_path / 'page.md'
    assert main(['--out', str(out)]) == 0
    assert "Rein maakt foto's in atelier" in out.read_text(encoding='utf-8')
