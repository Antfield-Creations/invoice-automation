# Invoice Automation

_Automate the boring stuff_

Monthly recurring invoices for Atelier Miereveld: one PDF per active studio
member, e-mailed from the Proton account (`ateliermiereveld@proton.me`) with
the attachment named after the invoice id. Fully automated via GitHub Actions
(see `.github/workflows/invoice.yml` and `MIGRATION.md`).

**This repository is public: it never contains member data.** The members
spreadsheet and all generated invoices live in Proton Drive and are only
fetched/uploaded at runtime via rclone's `protondrive` backend.

## How it works

1. Fetch the members spreadsheet (`/Ledenadministratie.ods`, an export of the
   Proton Sheets file — Sheets itself has no API) from Proton Drive via rclone
   (`drive.members_path` in `config.yaml`)
2. Fill the `{{...}}` placeholders in the invoice template
   (`factuurtemplate.odt` from Drive, or `templates/invoice.html`) per active
   member and render to `<invoice_id>.pdf` (ODT via LibreOffice, HTML via WeasyPrint)
3. Send the PDF by SMTP (Proton Mail Bridge locally, or an SMTP submission
   token) with attachment name `<invoice_id>.pdf`
4. Archive PDFs + `invoice_log.csv` to the flat Proton Drive folder
   `drive.archive_root` (`/Ledenfacturen`)

## Requirements

- [uv](https://docs.astral.sh/uv/) (package manager)
- [rclone](https://rclone.org/) with the `protondrive` backend (`make install-rclone`)
  for Proton Drive up/downloads (the official proton-drive CLI only supports
  browser login, which cannot be automated headless)
- LibreOffice (`make install-system` installs `libreoffice-writer`) to render
  the `.odt` invoice template to PDF
- Proton Mail Bridge for sending mail, run from the extracted official .deb —
  **no Docker** (`make bridge-install`, `make bridge-setup`, `make bridge-creds`,
  `make bridge-up`). **Bridge requires a paid Proton plan** — on the free plan
  login fails with error 10004. An SMTP submission token also needs a paid
  plan + custom domain.
- `pass` + `gnupg` for Bridge's headless keychain (`make bridge-setup`)
- `config.yaml` (see the file for all options; SMTP credentials come from
  `SMTP_HOST`/`SMTP_PORT`/`SMTP_TLS`/`SMTP_TLS_VERIFY`/`SMTP_USER`/`SMTP_PASSWORD`
  env vars — never commit them)

## Installation

```shell
make install          # system libs + uv sync
make install-rclone   # rclone binary
```

## Running

```shell
make run                          # full pipeline (fetch -> generate -> send -> archive)
make generate                     # dry run: PDFs only, archived to Drive, no mail
make run YEAR=2026 MONTH=5        # override invoice period (default: next month — the
                                  # scheduled run on the 23rd invoices the following month)
make run MEMBER=piet@example.com  # invoice a single member, by name or email (default: all)
make run DRY_RUN=1                # dry run via env
```

Or directly:

```shell
uv run python src/main.py --help
```

## Sending mail locally (Proton Mail Bridge)

```shell
make bridge-install                 # download + extract the official Bridge .deb
make bridge-setup                   # headless keychain (gpg key + pass store)
make bridge-creds                   # login (TOTP from PROTON_TOTP_SECRET) + print local SMTP creds
# -> eval "$(make bridge-creds)"   # or append to $GITHUB_ENV in CI
make bridge-up                      # start the daemon on 127.0.0.1:1025 (SMTP) / :1143 (IMAP)

SMTP_TLS=1 SMTP_TLS_VERIFY=0 \
SMTP_USER="$BRIDGE_SMTP_USER" SMTP_PASSWORD="$BRIDGE_SMTP_PASS" \
  make run                          # Bridge uses STARTTLS + its own self-signed cert

make bridge-down                    # stop the daemon
```

Run `make bridge-creds` before `make bridge-up` (Bridge allows a single
instance; the CLI needs the lock for login+info). The daemon re-unlocks the
mailbox from the keychain, so the printed credentials stay valid.

## Public calendar (wiki sync)

Proton Calendar has no public web view, but offers a read-only **share link**
that serves plaintext iCalendar. A nightly workflow (`.github/workflows/calendar.yml`)
fetches that ICS, renders a rolling 12-month overview as markdown and pushes it
to the repository wiki (`Home.md`). One-way only: Proton → wiki. See
`CALENDAR_PLAN.md` for the full plan and decisions.

```shell
make calendar-render    # fetch ICS + render ~/.cache/invoice-automation/calendar.md
make calendar-publish  # push the page to the repo wiki as Home.md (needs GITHUB_TOKEN)
```

- The share URL is a **secret** (`CALENDAR_ICS_URL` in `.env` / GitHub secrets)
  — it embeds a `PassphraseKey`. Never commit or log it.
- Only event title + time + duration are published; attendees, descriptions and
  locations are stripped. Pending invitations render as fully booked.
- Recurring events are expanded across the whole 12-month window.
- The wiki git repo only exists after the first wiki page is created once via
  the web UI; create `Home.md` manually once before the first workflow run.

## Authentication (Proton)

CI reads credentials from **GitHub repository secrets** (masked in logs, never
committed) — the workflow references them via `${{ secrets.* }}`:

| Secret | Purpose |
|---|---|
| `PROTON_USERNAME` / `PROTON_PASSWORD` | Proton account login (rclone Drive, Bridge) |
| `PROTON_TOTP_SECRET` | TOTP 2FA seed — fully automatable: the scripts compute the current code at runtime (RFC 6238 defaults SHA-1 / 6 digits / 30 s, which Proton uses). Paste only the base32 `secret=` value from the otpauth:// URI (no spaces, uppercase); interval/digits only differ if your URI says so |
| `PROTON_MAILBOX_PASSWORD` | only if the account uses two-password mode |

Proton Drive access uses rclone (`proton` remote, created from
`PROTON_USERNAME`/`PROTON_PASSWORD`/`PROTON_TOTP_SECRET` by
`scripts/rclone-env.sh`); the session token persists in
`~/.config/rclone/rclone.conf` so all rclone calls within a run share one
2FA auth. The file also holds the reversibly-obscured password + TOTP secret,
so CI deliberately does not cache it — each monthly run does one fresh auth.

Locally, put the same variables in a gitignored `.env` — the Makefile includes
it automatically. GitHub Actions does **not** read `.env`; keep the two in sync.

2FA works with full automation if you use **TOTP**: store the base32 seed shown
during 2FA setup as `PROTON_TOTP_SECRET`, and `scripts/bridge-creds.sh` /
`scripts/bridge-login.sh` compute the current code in Python on every run
(hardware security keys cannot be automated).
With TOTP on, a leaked password secret alone is no longer enough to log in.
If a custom domain is ever added to the account, an SMTP submission token
(`SMTP_USER`/`SMTP_PASSWORD`) can additionally replace the account password
for sending — revocable and scoped to mail only.

## Testing

```shell
make test              # pytest (unit tests)
make integration-test  # end-to-end dry-run pipeline (subprocess, real files)
make coverage          # pytest with coverage report
make lint              # ruff
```

## Layout

```
src/
  main.py           # entry point: uv run python src/main.py
  bridge_main.py    # entry point: Bridge login + print SMTP/IMAP credentials
  bridge_login_main.py  # entry point: one-time Bridge CLI login
  drive_main.py     # entry point: rclone remote ensure + session check
  invoice_automation/
    cli.py          # orchestration: fetch -> generate -> send -> archive
    config.py       # config.yaml loading
    recipients.py   # members spreadsheet parsing, .ods/.csv (never stored in the repo)
    render.py       # ODT (LibreOffice) / HTML (WeasyPrint) -> PDF
    mail.py         # MIME message + SMTP send (attachment named <invoice_id>.pdf)
    drive.py        # rclone protondrive wrapper (download/upload, session check)
    bridge.py       # Bridge CLI login via pexpect, credential parsing, retries
    totp.py         # RFC 6238 TOTP computation from base32 secret
    calendar.py     # ICS parsing + markdown rendering for wiki sync
templates/invoice.html
tests/
  test_integration.py  # end-to-end dry-run pipeline (subprocess)
Makefile          # all commands used by the workflow
.github/workflows/invoice.yml
```
