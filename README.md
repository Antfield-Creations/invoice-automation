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
  for Proton Drive downloads (the official proton-drive CLI only supports browser
  login, which cannot be automated headless). NOTE: rclone uploads to Proton
  Drive currently fail server-side (error 200501, known since Sept 2025) — for
  uploads use the official CLI with a cached session (see MIGRATION.md).
- LibreOffice (`make install-system` installs `libreoffice-writer`) to render
  the `.odt` invoice template to PDF
- Docker, only for sending mail through Proton Mail Bridge (`make bridge-up`).
  **Bridge requires a paid Proton plan** — on the free plan login fails with
  error 10004. An SMTP submission token also needs a paid plan + custom domain.
- `config.yaml` (see the file for all options; SMTP credentials come from
  `SMTP_HOST`/`SMTP_PORT`/`SMTP_TLS`/`SMTP_USER`/`SMTP_PASSWORD` env vars —
  never commit them)

## Installation

```shell
make install          # system libs + uv sync
make install-rclone   # rclone binary
```

## Running

```shell
make run                          # full pipeline (fetch -> generate -> send -> archive)
make generate                     # dry run: PDFs only, archived to Drive, no mail
make run YEAR=2026 MONTH=5        # override invoice period (default: current year/month)
make run MEMBER=piet@example.com  # invoice a single member, by name or email (default: all)
make run DRY_RUN=1                # dry run via env
```

Or directly:

```shell
uv run python src/main.py --help
```

## Authentication (Proton)

CI reads credentials from **GitHub repository secrets** (masked in logs, never
committed) — the workflow references them via `${{ secrets.* }}`:

| Secret | Purpose |
|---|---|
| `PROTON_USERNAME` / `PROTON_PASSWORD` | Proton account login (Drive CLI, Bridge) |
| `PROTON_TOTP_SECRET` | TOTP 2FA seed — fully automatable: CI computes the current code with `oathtool` at runtime. Paste only the base32 `secret=` value from the otpauth:// URI (no spaces, uppercase); `oathtool --totp -b` assumes the RFC 6238 defaults SHA-1 / 6 digits / 30 s, which Proton uses — only override with `--digits`/`--time-step-size` if your URI says otherwise |
| `PROTON_MAILBOX_PASSWORD` | only if the account uses two-password mode |

Proton Drive access uses rclone (`proton` remote, configured from
`PROTON_USERNAME`/`PROTON_PASSWORD`/`PROTON_TOTP_SECRET` by
`scripts/rclone-env.sh`); the session token is cached in
`~/.config/rclone/rclone.conf`.

Locally, put the same variables in a gitignored `.env` — the Makefile includes
it automatically. GitHub Actions does **not** read `.env`; keep the two in sync.

2FA works with full automation if you use **TOTP**: store the base32 seed shown
during 2FA setup as `PROTON_TOTP_SECRET`, and the workflow computes the current
code with `oathtool` on every run (hardware security keys cannot be automated).
With TOTP on, a leaked password secret alone is no longer enough to log in.
If a custom domain is ever added to the account, an SMTP submission token
(`SMTP_USER`/`SMTP_PASSWORD`) can additionally replace the account password
for sending — revocable and scoped to mail only.

## Testing

```shell
make test        # pytest
make coverage    # pytest with coverage report
make lint        # ruff
```

## Layout

```
src/
  main.py           # entry point: uv run python src/main.py
  invoice_automation/
    cli.py          # orchestration: fetch -> generate -> send -> archive
    config.py       # config.yaml loading
    recipients.py   # members spreadsheet parsing, .ods/.csv (never stored in the repo)
    render.py       # ODT (LibreOffice) / HTML (WeasyPrint) -> PDF
    mail.py         # MIME message + SMTP send (attachment named <invoice_id>.pdf)
    drive.py        # rclone protondrive wrapper (download/upload)
templates/invoice.html
tests/
Makefile          # all commands used by the workflow
.github/workflows/invoice.yml
```
