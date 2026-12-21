# Public calendar view on the repo wiki — plan

Proton Calendar has no public web view, CalDAV or public API (E2E encryption).
Proton **does** offer an official read-only *share link* per calendar that
serves plaintext iCalendar (`text/calendar`, `METHOD:PUBLISH`) — verified
2026-12-21. This plan builds a public 12-month calendar view on the repository
wiki, synced one-way (Proton → wiki) by a nightly GitHub Actions workflow.

## Decisions (locked in)

| Topic | Decision |
|---|---|
| Source | Proton Calendar share link (ICS), stored as secret `CALENDAR_ICS_URL` (gitignored `.env` + GitHub secret; the URL embeds a `PassphraseKey` — treat as a secret, never commit or log it) |
| Destination | GitHub wiki only (`Home.md`), pushed via git (`<repo>.wiki.git`) |
| Sync direction | One-way: Proton → wiki, nightly cron + manual dispatch |
| Published per event | Title + start/end time + duration only; location, description, attendees stripped |
| Pending invitations | Rendered as **fully booked** (no marker, no manual accepting in Proton). Proton auto-adds email invites to the calendar and they appear in the share ICS (verified with a real invitation) |
| Recurring events | RRULE-expanded across the whole 12-month window (`recurring-ical-events`) |
| Rendering | GitHub-flavored markdown tables (no custom HTML beyond `<br>` inside cells, which GFM renders) |

## Components

1. `src/invoice_automation/calendar.py` — fetch ICS → parse (`icalendar`) →
   expand recurrences (`recurring-ical-events`) → render markdown. Entry shim
   `src/calendar_main.py` (same pattern as `src/main.py`).
2. `Makefile` targets, same pattern as the invoicing targets:
   - `calendar-fetch` — download the ICS to `$WORK_DIR/calendar.ics`
   - `calendar-render` — render `$WORK_DIR/calendar.md`
   - `calendar-publish` — clone `<repo>.wiki.git`, copy the rendered page in
     as `Home.md`, commit and push (uses `GITHUB_TOKEN` in CI)
3. `.github/workflows/calendar.yml` — nightly cron (`15 4 * * *`) +
   `workflow_dispatch`; `contents: write` for the wiki push; secret
   `CALENDAR_ICS_URL`.
4. Tests in `tests/test_calendar.py` (parsing, recurrence expansion,
   tentative-as-booked, sanitizing, rendering, month rollover), 100% coverage
   like the rest of the repo.
5. Docs: this plan + a README section.

## Rendering spec

- Rolling 12 months starting the current month (December → November next year).
- Page title `# Kalender Atelier Miereveld`, generated-at timestamp, source note.
- One `## <month> <year>` section per month (Dutch month names), containing a
  Mon–Sun table (`ma di wo do vr za zo`); one row per week.
- Day cell: bold day number, then one line per event:
  - timed: `Title — 13:00–18:15 (5h15m)`
  - all-day: `Title (all day)`; multi-day all-day events appear on every day
    they cover
- Lines inside a cell are separated with `<br>` (GFM renders this in tables).
- Titles are sanitized: `|` escaped, newlines flattened (table safety).
- Timezone: per-event `TZID` honored (Europe/Amsterdam / Europe/Brussels).

## Verification items

- [x] Share link returns plaintext ICS (2026-12-21)
- [x] A real invitation appears in the share ICS (`STATUS:CONFIRMED` event with
      a `PARTSTAT=NEEDS-ACTION` attendee) — renders as a booked event
- [ ] Wiki push with `GITHUB_TOKEN` on the first workflow run (fallback: PAT
      secret). NOTE: the wiki git repo only exists after the first wiki page
      has been created once via the web UI.
- [ ] The share link currently points at "My calendar"; confirm it is the
      calendar that holds the studio events.

## Security notes

- The share URL contains a `PassphraseKey`; it has been pasted in chat during
  planning — **regenerate the link in Proton after setup** (Settings →
  Calendars → revoke/recreate) and update the `CALENDAR_ICS_URL` secret so the
  transcript copy becomes useless.
- The wiki is public by design: only title/time/duration are rendered;
  attendees, descriptions and locations never leave the parser.
- Member data (invoicing) and calendar publishing are separate concerns; the
  calendar workflow never touches the members spreadsheet.
