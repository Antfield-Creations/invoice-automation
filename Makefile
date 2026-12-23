# All commands used by the GitHub Actions workflow are wrapped here,
# so CI and local runs execute exactly the same steps.

SHELL := /bin/bash

UV ?= uv
PY := $(UV) run python
# rclone's protondrive backend is used for Proton Drive access: the official
# proton-drive CLI only supports browser login, which cannot run headless.
RCLONE ?= rclone
RCLONE_URL ?= https://downloads.rclone.org/rclone-current-linux-amd64.zip

# Scratch space lives OUTSIDE the repo: it holds the downloaded members
# spreadsheet, generated PDFs and the invoice log (all member data), and this
# repository is public.
WORK_DIR ?= $(HOME)/.cache/invoice-automation
OUT_DIR ?= $(WORK_DIR)/out
MEMBERS_REMOTE ?= /Ledenadministratie.ods
ARCHIVE_REMOTE_ROOT ?= /Ledenfacturen

# Proton Mail Bridge runs from the extracted official .deb (no Docker): the
# binary is installed by `make bridge-install`, the headless keychain (pass)
# by `make bridge-setup`. Bridge data lives under the real home.
BRIDGE_VERSION ?= 3.27.2
BRIDGE_BIN ?= $(HOME)/.local/bridge/usr/lib/protonmail/bridge/bridge
BRIDGE_DATA ?= $(HOME)

YEAR ?=
MONTH ?=
MEMBER ?=
DRY_RUN ?=

# Public calendar view (Proton Calendar share link -> repo wiki, see CALENDAR_PLAN.md).
# CALENDAR_ICS_URL is a secret (it embeds a PassphraseKey): gitignored .env locally,
# GitHub secret in CI. Never commit or log it.
CALENDAR_OUT ?= $(WORK_DIR)/calendar.md
CALENDAR_ICS_FILE ?= $(WORK_DIR)/calendar.ics
CALENDAR_WIKI_DIR ?= $(WORK_DIR)/wiki
CALENDAR_WIKI_REPO ?= $(GITHUB_REPOSITORY).wiki.git

YEAR_ARG = $(if $(YEAR),--year $(YEAR))
MONTH_ARG = $(if $(MONTH),--month $(MONTH))
MEMBER_ARG = $(if $(MEMBER),--member $(MEMBER))
DRY_RUN_ARG = $(if $(filter 1 true,$(DRY_RUN)),--dry-run)
COMMON_ENV = RECIPIENTS_FILE=$(WORK_DIR)/Ledenadministratie.ods
# Export rclone protondrive credentials (from env or local .env) for drive targets
RCLONE_ENV = source scripts/rclone-env.sh &&

# Local Proton credentials live in a gitignored .env (never commit it).
# In CI the same variables come from GitHub repository secrets instead.
-include .env
export PROTON_USERNAME PROTON_PASSWORD PROTON_TOTP PROTON_TOTP_CODE PROTON_MAILBOX_PASSWORD
export SMTP_HOST SMTP_PORT SMTP_TLS SMTP_TLS_VERIFY SMTP_USER SMTP_PASSWORD
export BRIDGE_BIN BRIDGE_DATA BRIDGE_VERSION

.PHONY: install install-system install-rclone lint test coverage integration-test drive-login fetch-recipients generate send run archive bridge-install bridge-setup bridge-login bridge-up bridge-creds bridge-down calendar-fetch calendar-render calendar-publish check-no-pii clean

install: install-system
	$(UV) sync

# System libraries required by WeasyPrint (pango/harfbuzz)
install-system:
	sudo apt-get update
	sudo apt-get install -y libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz0b libharfbuzz-subset0
	# LibreOffice renders the .odt invoice template to PDF
	sudo apt-get install -y --no-install-recommends libreoffice-writer
	# Runtime libraries linked by the Proton Mail Bridge binary (extracted .deb;
	# a bare CI runner lacks these and the binary fails to start)
	sudo apt-get install -y libsecret-1-0 libfido2-1 libcbor0.10 libudev1

# Install rclone to ~/.local/bin (no root needed). Skips if already on PATH.
install-rclone:
	@which $(RCLONE) > /dev/null 2>&1 && echo "rclone already installed: $$(which $(RCLONE))" || { \
		curl -fsSL "$(RCLONE_URL)" -o /tmp/rclone.zip && \
		unzip -o -q /tmp/rclone.zip -d /tmp/rclone-extract && \
		mkdir -p $(HOME)/.local/bin && \
		install -m 0755 /tmp/rclone-extract/rclone-*-linux-amd64/rclone $(HOME)/.local/bin/$(RCLONE) && \
		rm -rf /tmp/rclone.zip /tmp/rclone-extract && \
		echo "rclone installed to $(HOME)/.local/bin/$(RCLONE)"; \
	}

lint:
	$(PY) -m ruff check src tests

test:
	$(PY) -m pytest -q tests/unit/

coverage:
	$(PY) -m pytest -q --cov=invoice_automation --cov-report=term-missing

# End-to-end integration tests: full pipeline via subprocess (invoice) and
# pexpect against a fake Bridge CLI (bridge). No real credentials needed.
integration-test:
	$(PY) -m pytest -q tests/integration/ -v

# Verify the rclone protondrive session (username + password + TOTP secret;
# the session token is persisted in ~/.config/rclone/rclone.conf)
drive-login:
	@bash scripts/rclone-env.sh --check

fetch-recipients:
	$(RCLONE_ENV) $(RCLONE) copy "proton:$(MEMBERS_REMOTE)" $(WORK_DIR)

# Render PDFs only (dry run: no mail is sent; PDFs still go to Drive for inspection)
generate: fetch-recipients
	$(RCLONE_ENV) DRY_RUN=1 $(COMMON_ENV) $(PY) src/main.py --out $(OUT_DIR) $(YEAR_ARG) $(MONTH_ARG) $(MEMBER_ARG)

# Fetch recipients, generate PDFs, send mail, archive to Drive
send: fetch-recipients
	$(RCLONE_ENV) $(COMMON_ENV) $(PY) src/main.py --out $(OUT_DIR) $(YEAR_ARG) $(MONTH_ARG) $(MEMBER_ARG)

# Full pipeline in one process (the CLI fetches recipients and archives itself)
run:
	$(RCLONE_ENV) $(PY) src/main.py --out $(OUT_DIR) $(YEAR_ARG) $(MONTH_ARG) $(MEMBER_ARG) $(DRY_RUN_ARG)

archive:
	$(RCLONE_ENV) $(RCLONE) copy $(OUT_DIR) "proton:$(ARCHIVE_REMOTE_ROOT)"

# Proton Mail Bridge lifecycle (decided mail path) — no Docker, the official
# .deb is extracted to ~/.local/bridge. NOTE: Bridge requires a PAID Proton
# plan — on the free plan login fails with error 10004.

# Download + extract the official Bridge .deb (idempotent)
bridge-install:
	@bash scripts/bridge-install.sh

# Headless keychain: local GPG key + `pass` store + Bridge keychain.json
# (required once before bridge-login/bridge-creds can unlock the mailbox)
bridge-setup:
	@bash scripts/bridge-setup.sh

# Login via Bridge's CLI; TOTP is computed from PROTON_TOTP_SECRET.
# Afterwards the session persists under the real home.
bridge-login:
	@bash scripts/bridge-login.sh

# Login (same session) and print the Bridge-generated local IMAP/SMTP
# credentials as NAME=value lines: eval them locally, or in CI append them
# to $GITHUB_ENV. The unlock is per-process, hence login+info in one session.
bridge-creds:
	@bash scripts/bridge-creds.sh

# Start the Bridge daemon detached on 127.0.0.1:1025 (SMTP) / 1143 (IMAP);
# it re-unlocks the mailbox from the keychain. Waits until SMTP accepts.
bridge-up:
	@mkdir -p $(WORK_DIR)
	@setsid nohup env LD_LIBRARY_PATH=$(dir $(BRIDGE_BIN)) HOME=$(BRIDGE_DATA) \
		$(BRIDGE_BIN) --noninteractive > $(WORK_DIR)/bridge-daemon.log 2>&1 < /dev/null &
	@for i in $$(seq 1 30); do \
		if (exec 3<>/dev/tcp/127.0.0.1/1025) 2>/dev/null; then \
			echo 'bridge up: SMTP 127.0.0.1:1025, IMAP 127.0.0.1:1143'; exit 0; \
		fi; \
		sleep 1; \
	done; echo 'bridge did not start; see $(WORK_DIR)/bridge-daemon.log' >&2; exit 1

bridge-down:
	@pkill -f 'protonmail/bridge/bridge --noninteractiv[e]' || true

# Public calendar: Proton Calendar share link -> markdown -> repo wiki.
# One-way sync (Proton -> wiki); see CALENDAR_PLAN.md for the full plan.

# Download the shared calendar ICS (URL from .env or the environment)
calendar-fetch:
	@mkdir -p $(WORK_DIR)
	@set -a; [ -f .env ] && source .env; set +a; \
		curl -fsSL "$$CALENDAR_ICS_URL" -o $(CALENDAR_ICS_FILE) && \
		echo "fetched $(CALENDAR_ICS_FILE)"

# Render the rolling 12-month markdown page from the fetched ICS
calendar-render: calendar-fetch
	$(PY) src/calendar_main.py --ics $(CALENDAR_ICS_FILE) --out $(CALENDAR_OUT)

# Push the rendered page to the repository wiki as Home.md.
# CI provides GITHUB_TOKEN and GITHUB_REPOSITORY automatically; locally set
# GITHUB_TOKEN (a PAT with repo scope) and GITHUB_REPOSITORY=owner/repo.
# NOTE: the wiki git repo only exists after the first page has been created
# once via the web UI.
calendar-publish: calendar-render
	@rm -rf $(CALENDAR_WIKI_DIR)
	git clone "https://x-access-token:$$GITHUB_TOKEN@github.com/$(CALENDAR_WIKI_REPO)" $(CALENDAR_WIKI_DIR)
	cp $(CALENDAR_OUT) $(CALENDAR_WIKI_DIR)/Home.md
	git -C $(CALENDAR_WIKI_DIR) add Home.md
	git -C $(CALENDAR_WIKI_DIR) -c user.name="github-actions[bot]" \
		-c user.email="github-actions[bot]@users.noreply.github.com" \
		commit -m "Update calendar (nightly sync from Proton Calendar)" || echo 'no changes'
	git -C $(CALENDAR_WIKI_DIR) push

# Fail the build if recipient/invoice/credential data would enter the repo.
# Two checks: (1) PII files tracked in git, (2) email addresses hardcoded in src/.
check-no-pii:
	@if git ls-files | grep -E '(^|/)(data|invoices|\.work|out|\.bridge-data)/|(^|/)leden.*\.(csv|ods)$$|credentials'; then \
		echo 'ERROR: PII or credential files are tracked in the repo'; exit 1; \
	fi
	@if grep -rE '[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}' src/ --include='*.py' | grep -v 'example\.com' | grep -v 'localhost'; then \
		echo 'ERROR: email addresses found in src/ (possible PII leak)'; exit 1; \
	fi
	@echo 'OK: no PII or credential files tracked, no emails in src/'

clean:
	rm -rf $(WORK_DIR) $(OUT_DIR) .pytest_cache .ruff_cache
