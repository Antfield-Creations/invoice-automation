# All commands used by the GitHub Actions workflow are wrapped here,
# so CI and local runs execute exactly the same steps.

UV ?= uv
PY := $(UV) run python
# rclone's protondrive backend is used for Proton Drive access: the official
# proton-drive CLI only supports browser login, which cannot run headless.
RCLONE ?= rclone
RCLONE_URL ?= https://downloads.rclone.org/rclone-current-linux-amd64.zip

WORK_DIR ?= .work
OUT_DIR ?= out
MEMBERS_REMOTE ?= /Ledenadministratie.ods
ARCHIVE_REMOTE_ROOT ?= /Ledenfacturen

BRIDGE_IMAGE ?= ghcr.io/aarnaud/docker-protonmail-bridge:v3.27.1
BRIDGE_CONTAINER ?= proton-bridge
BRIDGE_DATA ?= $(CURDIR)/.bridge-data

YEAR ?=
MONTH ?=
MEMBER ?=
DRY_RUN ?=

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
export SMTP_HOST SMTP_PORT SMTP_TLS SMTP_USER SMTP_PASSWORD

.PHONY: install install-system install-rclone lint test coverage drive-login fetch-recipients generate send run archive bridge-login bridge-up bridge-creds check-no-pii clean

install: install-system
	$(UV) sync

# System libraries required by WeasyPrint (pango/harfbuzz)
install-system:
	sudo apt-get update
	sudo apt-get install -y libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz0b libharfbuzz-subset0
	# LibreOffice renders the .odt invoice template to PDF
	sudo apt-get install -y --no-install-recommends libreoffice-writer

install-rclone:
	curl -fsSL "$(RCLONE_URL)" -o /tmp/rclone.zip
	unzip -o -q /tmp/rclone.zip -d /tmp/rclone-extract
	if sudo -n true 2>/dev/null; then \
		sudo install -m 0755 /tmp/rclone-extract/rclone-*-linux-amd64/rclone /usr/local/bin/$(RCLONE); \
	else \
		mkdir -p $(HOME)/.local/bin && install -m 0755 /tmp/rclone-extract/rclone-*-linux-amd64/rclone $(HOME)/.local/bin/$(RCLONE); \
	fi

lint:
	$(PY) -m ruff check src tests

test:
	$(PY) -m pytest -q

coverage:
	$(PY) -m pytest -q --cov=invoice_automation --cov-report=term-missing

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

# Proton Mail Bridge lifecycle (decided mail path). NOTE: Bridge requires a
# PAID Proton plan — on the free plan login fails with error 10004.
# Login once via stdin
# (CI feeds credentials from secrets); afterwards the session persists
# in the mounted volume and bridge-up just starts the container.
# Prompts are fed in order: login, username, password, TOTP code (only when
# PROTON_TOTP_CODE is set, i.e. 2FA enabled). Adjust if Bridge changes prompts.
bridge-login:
	@{ echo login; echo "$$PROTON_USERNAME"; echo "$$PROTON_PASSWORD"; \
	   [ -n "$$PROTON_TOTP_CODE" ] && echo "$$PROTON_TOTP_CODE"; true; } \
	  | docker run -i --rm -v $(BRIDGE_DATA):/home/bridge $(BRIDGE_IMAGE) init

bridge-up:
	docker run -d --name $(BRIDGE_CONTAINER) \
		-p 127.0.0.1:1025:1025 -p 127.0.0.1:1143:1143 \
		-v $(BRIDGE_DATA):/home/bridge $(BRIDGE_IMAGE)

# Print the Bridge-generated SMTP credentials (IMAP/SMTP user + app password)
bridge-creds:
	docker exec $(BRIDGE_CONTAINER) bridge --cli info

# Fail the build if recipient/invoice/credential data would enter the repo
check-no-pii:
	@if git ls-files | grep -E '(^|/)(data|invoices|\.work|out|\.bridge-data)/|(^|/)leden.*\.(csv|ods)$$|credentials'; then \
		echo 'ERROR: PII or credential files are tracked in the repo'; exit 1; \
	else echo 'OK: no PII or credential files tracked'; fi

clean:
	rm -rf $(WORK_DIR) $(OUT_DIR) .pytest_cache .ruff_cache
