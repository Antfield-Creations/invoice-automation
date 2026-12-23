# Migration plan: Google Workspace → Proton (ateliermiereveld@proton.me)

Goal: make the monthly invoicing fully automatic in GitHub Actions — one PDF
invoice per active studio member, e-mailed to the member, attachment named
after the invoice id — with no manual sign-in anywhere.

**Hard constraint: this repo is public.** No member data may be tracked *or*
left untracked-and-committable in the repo. All personal data (recipient list,
generated invoice PDFs, invoice log) lives in **Proton Drive** and is only
pulled into the CI runner at runtime, into a temp dir outside the checkout.

## 1. Current state

| Concern          | Today (Google)                                                                       | Pain point                                                        |
|------------------|--------------------------------------------------------------------------------------|-------------------------------------------------------------------|
| Recipients       | Google Sheet (`config.yaml → recipients.sheet_id`)                                   | Needs Sheets API + OAuth; public repo can't hold the sheet export |
| Invoice template | Google Doc, copied per recipient, text replaced via Docs API                         | Needs Docs + Drive API                                            |
| PDF              | Drive export of the copied doc                                                       | Needs Drive API                                                   |
| Sending          | Gmail API (`gmail.send`), attachment hardcoded `invoice.pdf` (see TODO in `main.py`) | Needs OAuth + manual re-auth                                      |
| Auth             | `auth.py`: interactive `run_local_server` OAuth flow, token cached on disk           | Not automatable in CI                                             |
| Archive          | Copies kept in a Google Drive folder per year                                        | Tied to Google; also PII                                          |
| Runtime          | pipenv + `main.py`, one-off `buffer-invoice.py`, `termux.sh`                         | Android hack, no CI                                               |

## 2. Research findings: what Proton offers programmatically (as of 2026)

**Proton Mail (sending)** — no public REST send API. Options:

- **A. SMTP submission token** — send via `smtp.protonmail.ch:587` (STARTTLS)
  with address + token from Proton → Settings → IMAP/SMTP. Easiest in CI,
  but tokens only pair with a **custom-domain** address, not @proton.me.
- **B. Proton Mail Bridge (extracted .deb, no Docker)** — Bridge exposes local
  SMTP on `127.0.0.1:1025`; run it headless (`bridge --noninteractive`), login
  via its CLI with TOTP computed from a secret, and unlock headless through a
  `pass`-based keychain (`make bridge-setup`). Works with @proton.me as-is.
- **C. Unofficial API clients** (e.g. PyPI `proton-mail-api`) — not
  recommended: unofficial, breaks with 2FA, ToS risk.

**Proton Drive (files, incl. the members spreadsheet)** — verified findings:

- **Official Proton Drive CLI** (`proton-drive`, v0.9.0, binary from
  `proton.me/download/drive/cli/<ver>/linux-x64/proton-drive`) is **browser
  login only** (`auth login` opens a browser/device flow) — verified locally:
  it cannot be automated headless. Not usable for CI.
- **rclone's official `protondrive` backend works headless** — verified locally:
  file-based remote (username + obscured password + TOTP seed; rclone computes
  2FA codes itself). Session token persists in `~/.config/rclone/rclone.conf`
  and is reused by all rclone calls within a run. (Env-var-only config cannot
  save tokens — every call re-authenticates and Proton rejects the repeated
  2FA logins with error 8002; verified in CI.) Decision: **use rclone for
  Drive access** (`drive.py`, `scripts/rclone-env.sh`).
- **Proton Sheets has no API** — a native Sheets file downloads as a 0-byte
  placeholder via API/rclone (verified). CSV/TSV/XLSX export exists only in
  the web UI (File → Download). Decision: members edit the **Proton Sheets**
  file; an **ODS export of it lives in Drive** (`/Ledenadministratie.ods`) as the
  machine-readable copy the pipeline downloads. Re-export after member changes.
  copy the workflow reads.

## 3. Target architecture

```
templates/invoice.html     # Jinja2 template (was: Google Doc), same placeholders
config.yaml                # sender, invoice id prefix, Drive paths, defaults
pyproject.toml + uv.lock   # dependencies via uv (replaces Pipfile/pipenv)
src/invoice_automation/
  config.py                # load config + env overrides
  drive.py                 # rclone protondrive wrapper: download, upload
  recipients.py            # parse members CSV from a temp path (never the repo)
  render.py                # Jinja2 -> HTML -> PDF (WeasyPrint)
  mail.py                  # MIME message, attachment "<invoice_id>.pdf", send via SMTP
  cli.py                   # orchestrates fetch -> generate -> send (or --dry-run) -> archive
Makefile                   # every command the workflow runs
.github/workflows/invoice.yml
```

Data flow (nothing personal ever enters the repo):

```
Proton Drive /Ledenadministratie.ods  --(rclone copy)-->  $RUNNER_TEMP/
$RUNNER_TEMP/Ledenadministratie.ods + template --> PDFs in $RUNNER_TEMP/invoices/<id>.pdf
PDFs --(SMTP, attachment "<invoice_id>.pdf")--> member
PDFs + invoice_log.csv --(rclone copy)--> Proton Drive /Ledenfacturen/ (flat folder)
```

Kept from the old script: invoices are issued for *next* month, `year`/`month`
overridable (workflow inputs / CLI flags), inactive members skipped, invoice id
`AM<year><month>-<n>`. Attachment is written to `<invoice_id>.pdf` and attached
under exactly that name (fixes the old hardcoded `invoice.pdf` / TODO).

Repo hygiene: `.gitignore` gains `data/`, `*.csv`, `invoices/`,
`credentials*`; a CI guard step fails the build if `git ls-files` (or the
working tree) contains recipient/invoice data files. Downloads go to
`$RUNNER_TEMP`, outside the checkout, via `RECIPIENTS_FILE` env var.

## 4. Repo refactor

- Replace the Google Sheet with an **ODS export in Proton Drive**, fetched at runtime
  by `drive.py` (rclone protondrive). Columns: Naam,
  E-mailadres, Adres, Postcode, Woonplaats, Actief.
- Replace the Google Doc template with `templates/invoice.html` (Jinja2,
  placeholders `{{recipient_name}}`, `{{address}}`, `{{postcode}}`, `{{city}}`,
  `{{date}}`, `{{year}}`, `{{month}}`, `{{invoice_id}}`) rendered to PDF with
  WeasyPrint (HTML/CSS keeps the invoice easy to restyle; system libs via
  Makefile).
- Archive: generated PDFs and `invoice_log.csv` are **uploaded to Proton Drive**
  (`/Ledenfacturen/`), not committed; workflow artifacts are used only
  as a non-PII debug aid (logs without addresses, or PDFs only on private
  forks). The old `invoice_log` sheet maps to the CSV log in Drive.
- Dependencies: move from pipenv to **uv** — `pyproject.toml` + `uv.lock`,
  installed in CI via `astral-sh/setup-uv`, synced with `uv sync` and run with
  `uv run` (Python 3.12 on ubuntu-latest).
- Remove: `Pipfile`/`Pipfile.lock`, `auth.py`, `docs_api.py`,
  `buffer-invoice.py` (one-off buffer invoice is no longer needed — dropped
  entirely), `credentials/` (untracked, but
  delete `credentials.zip` locally and revoke the Google OAuth client),
  `.idea/`, `termux.sh` (superseded by CI).
- Add `tests/` (CSV parsing, id generation, MIME attachment filename, dry-run
  render with a **fake** recipient fixture) run by `make test` in CI.

## 5. Makefile (all commands the workflow uses)

| Target                                                       | Purpose                                                                                      |
|--------------------------------------------------------------|----------------------------------------------------------------------------------------------|
| `make install`                                               | system libs (WeasyPrint/pango) + `uv sync` + install rclone (`make install-rclone`)                      |
| `make lint` / `make test`                                    | ruff + pytest + pytest-cov (`make coverage`)                                                                                |
| `make drive-login`                                           | verify rclone protondrive session from secrets (`scripts/rclone-env.sh --check`)        |
| `make fetch-recipients`                                      | download `/Ledenadministratie.ods` to `$RUNNER_TEMP`                                                |
| `make generate`                                              | render all PDFs named `<invoice_id>.pdf` into `$RUNNER_TEMP/invoices/`                       |
| `make send`                                                  | send each PDF by SMTP, attachment named `<invoice_id>.pdf`                                   |
| `make archive`                                               | upload PDFs + `invoice_log.csv` to Proton Drive `/Ledenfacturen/`                  |
| `make run`                                                   | fetch + generate + send + archive (honors `YEAR=`, `MONTH=`, `DRY_RUN=1`)                    |
| `make bridge-install` / `bridge-setup` / `bridge-creds` / `bridge-up` / `bridge-down` | Proton Mail Bridge lifecycle from the extracted official .deb (decided mail path, no Docker) — wrapped so it runs locally too |
| `make check-no-pii`                                          | fail if repo tracks/contains recipient or invoice data files                                 |
| `make clean`                                                 | remove build artifacts                                                                       |

All Makefile targets run identically locally and in CI — the Bridge details
(extracted .deb, pass keychain, daemon) are hidden inside the `make bridge-*`
targets, so a successor only ever runs `make bridge-setup && make bridge-creds
&& make bridge-up && make run`.

## 6. GitHub Actions workflows

Two workflows, deliberately separated:

- `.github/workflows/ci.yml` — code changes only: runs on `push` and
  `pull_request`, executes `make install-system`, `uv sync`, `make lint`,
  `make coverage` (unit + integration tests), `make check-no-pii`.
- `.github/workflows/invoice.yml` — invoicing: **never on push**, only
  `schedule` cron `0 8 23 * *` (23rd of the month, 08:00 UTC) and
  `workflow_dispatch` with inputs `year` (empty = default: year of next month),
  `month` (empty = next month), `member` (empty = all members; otherwise a single
  member by name or email) and
  `dry_run` (default **true** for manual runs — recipients fetched, PDFs
  generated and uploaded to Drive, nothing e-mailed).
- Steps: checkout → `astral-sh/setup-uv` → `make install` → `make drive-login` →
  `make bridge-setup` → `make bridge-creds >> $GITHUB_ENV` → `make bridge-up`
  (Bridge is the decided mail path; STARTTLS with its self-signed cert, so
  `SMTP_TLS=1 SMTP_TLS_VERIFY=0` and the printed `BRIDGE_SMTP_*` credentials) →
  `make run` with secrets as env → summary output (no artifact upload —
  the repo is public and PDFs/log contain member data; inspect them in
  Proton Drive instead). On dry-run no mail is sent, but PDFs are still
  archived to Drive for inspection.
- Secrets (GitHub Actions secrets only, never in the repo):
  `PROTON_USERNAME`, `PROTON_PASSWORD`, `PROTON_MAILBOX_PASSWORD`,
  `PROTON_TOTP_SECRET`, `PROTON_DRIVE_CREDENTIALS_STORE` setup (cached pass
  store / GPG key as secrets), and — if a custom domain is added —
  `SMTP_HOST/PORT/USER/TOKEN`.

## 7. Migration steps

1. **Export data**: export the Google Sheet (CSV/XLSX) for import into Proton
   Sheets; recreate the invoice layout as `templates/invoice.html`.
2. **Proton setup**: confirm `ateliermiereveld@proton.me`; optionally enable
   TOTP 2FA — it stays fully automated because the bridge scripts compute the
   code from `PROTON_TOTP_SECRET` in Python (only hardware keys cannot be
   automated); upload the members spreadsheet to a Drive folder (e.g. `/Leden/`); create
   the `/Ledenfacturen/` archive folder; set up headless Proton Mail Bridge
   (the decided mail path — requires a PAID plan, verified: free plan fails
   with auth error 10004); verify rclone Drive login works headless; store
   everything as GitHub secrets.
3. **Refactor the repo** on this `proton` branch: new package, template,
   Makefile, tests; delete Google-specific modules; harden `.gitignore`.
4. **Add the workflow in dry-run** and test via `workflow_dispatch` with
   `year`/`month` set to a past month; inspect PDFs in Drive/artifacts.
5. **First real send** (scheduled, or manual dispatch with `dry_run=false`);
   verify members received mail with attachment e.g. `AM2026-5-3.pdf`, and that
   PDFs + log landed in `/Ledenfacturen/` in Drive.
6. **Decommission Google**: revoke OAuth client + tokens, delete local
   `credentials.zip`, remove Drive/Sheets API access, archive the old sheet.
7. **Cleanup**: remove legacy files listed in section 4, update README.

## 8. Decisions

1. **Mail: Proton Mail Bridge from the extracted official .deb** (option B,
   no Docker), the straightforward path for @proton.me — but **verified:
   Bridge requires a paid Proton plan** (free plan fails with auth error 10004
   "upgrade to a paid plan"; SMTP tokens also need paid + custom domain). The
   account must be upgraded before automated sending works. Headless unlock
   uses a `pass` keychain (`make bridge-setup`); login + credential extraction
   happen in one CLI session (`make bridge-creds`, TOTP computed from
   `PROTON_TOTP_SECRET`), then the daemon runs via `make bridge-up`. All of it
   is wrapped in `make bridge-*` targets that run identically locally and in
   CI — nobody after us has to touch Bridge directly, they just run `make run`.
   If a custom domain is ever added, switching to an SMTP submission token
   (option A) removes Bridge entirely; `mail.py` already speaks plain SMTP
   from env vars, so that is a config change, not a code change.
2. **Drive: rclone `protondrive` backend** (verified headless with TOTP). The
   official `proton-drive` CLI is browser-login-only in v0.9.0 and cannot be
   automated in CI.
3. **Members spreadsheet stays in Proton Sheets** (`/Ledenadministratie`), with
   an **ODS export in Drive** (`/Ledenadministratie.ods`) as the machine-readable
   copy the pipeline downloads — verified that a native Sheets file downloads
   as a 0-byte placeholder via API/rclone, and export exists only in the web
   UI. Re-export the CSV after member changes. No member data in the repo, ever.
4. **One-off buffer invoice: dropped.** `buffer-invoice.py` is deleted with no
   replacement.
