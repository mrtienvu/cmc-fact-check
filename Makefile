# Receipts — make targets (CLAUDE.md §7). Stubs print which task implements them.
SHELL := /bin/bash
.DEFAULT_GOAL := help
UV ?= uv
RUN := $(UV) run --quiet

# Modules that must keep 100% branch coverage (CLAUDE.md §4.14). Checked only once they exist.
GATED := src/receipts/auth.py src/receipts/captcha.py src/receipts/formatting.py src/receipts/resolve/timing.py src/receipts/extract/validate.py
GATED_DIRS := src/receipts/check
COV_MIN := 85

define live_guard
	@if [ "$$CONFIRM_LIVE" != "yes" ]; then \
	  echo "$@ makes LIVE calls. Ask Tien first, then run: CONFIRM_LIVE=yes make $@"; exit 1; fi
endef

.PHONY: help install lint format test golden eval eval-report smoke verify-fast verify \
        run bot mcp mcp-http api-key snapshot probe harvest harvest-plan eval-live secrets-check install-hooks fixtures-freeze fixtures-freeze-real fixtures-freeze-real-daily fixtures-freeze-real-global \
        coverage-gates

help: ## List targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-16s %s\n", $$1, $$2}'

install: ## Install deps (incl. dev) into .venv + git hooks
	$(UV) sync
	@$(MAKE) -s install-hooks

# ------------------------------------------------------------------ L1–L5
lint: ## L1: ruff (lint + format check) + mypy --strict
	$(RUN) ruff check src tests eval
	$(RUN) ruff format --check src tests eval
	$(RUN) mypy src

format: ## Auto-format and fix
	$(RUN) ruff format src tests eval
	$(RUN) ruff check --fix src tests eval

test: ## L2: pytest with coverage gates
	$(RUN) pytest -q -m "not golden" --cov --cov-report=term --cov-fail-under=$(COV_MIN)
	@$(MAKE) -s coverage-gates

coverage-gates: ## 100% branch coverage on gated modules (those that exist)
	@files="$$(for f in $(GATED); do [ -f $$f ] && echo $$f; done; \
	  for d in $(GATED_DIRS); do [ -d $$d ] && find $$d -name '*.py' ! -name '__init__.py'; done)"; \
	if [ -z "$$files" ]; then echo "coverage-gates: no gated modules yet"; exit 0; fi; \
	inc="$$(echo $$files | tr ' ' ',')"; \
	$(RUN) coverage report --include="$$inc" --fail-under=100 && echo "coverage-gates: 100% OK"

golden: ## L3: prototype samples on frozen fixtures
	@$(RUN) pytest -q -m golden tests/golden; rc=$$?; \
	if [ $$rc -eq 5 ]; then echo "golden: no golden tests yet (T1.9)"; exit 0; fi; exit $$rc

eval: ## L4: offline eval vs eval/baseline.json
	@if [ -f eval/run_eval.py ]; then $(RUN) python eval/run_eval.py --offline; \
	else echo "eval: runner not built yet (T1.10)"; fi

eval-report: eval ## Write docs/EVAL_RESULTS.md (runs the offline eval first)
	@$(RUN) python eval/report.py

smoke: ## L5: app in MOCK_MODE — API, /r/{id}, status, MCP, bot
	@if [ -f tests/smoke/run_smoke.py ]; then MOCK_MODE=true $(RUN) python tests/smoke/run_smoke.py; \
	else echo "smoke: nothing to smoke-test yet (T2.5+)"; fi

test-web: ## L2: web UI helpers (node's built-in test runner; skipped without node)
	@if command -v node >/dev/null; then node --test tests/web/*.test.mjs; \
	else echo "test-web: node not installed, skipped"; fi

verify-fast: lint test test-web golden eval ## L1–L4
	@echo "verify-fast: GREEN"

verify: verify-fast smoke ## L1–L5
	@echo "verify: GREEN"

# ------------------------------------------------------------------ apps
run: ## Web + API (respects MOCK_MODE)
	$(RUN) uvicorn receipts.api.app:create_app --factory --host $(or $(HOST),127.0.0.1) --port $(or $(PORT),8000)

bot: ## Telegram bot, long polling (needs TELEGRAM_BOT_TOKEN; respects MOCK_MODE)
	$(RUN) receipts-bot

mcp: ## MCP server, stdio
	$(RUN) receipts-mcp

docker-smoke: ## Build the image, run it in MOCK_MODE, check health/API/UI/MCP (needs Docker)
	@bash tests/smoke/docker_smoke.sh

mcp-http: ## MCP server, streamable HTTP (served by the web app at /mcp)
	@$(MAKE) --no-print-directory run

fixtures-freeze: ## Rebuild frozen demo-day fixtures from probe data
	$(RUN) python -m receipts.cmc.freeze

# ------------------------------------------------------------------ live (ask Tien first)
probe: ## LIVE: one call per CMC endpoint (ONLY=a,b SUFFIX=_x: a subset, saved as <name><suffix>)
	$(live_guard)
	$(RUN) python -m receipts.cmc.probe $(if $(ONLY),--only $(ONLY),) $(if $(SUFFIX),--suffix $(SUFFIX),)

snapshot: ## LIVE: snapshot job (runs until stopped; ONCE=1 for one run, ~4 credits/run)
	$(live_guard)
	$(RUN) python -m receipts.snapshot --live $(if $(ONCE),--once,)

fixtures-freeze-real: ## LIVE: freeze real CMC data for real eval samples (~60 credits)
	$(live_guard)
	$(RUN) python -m receipts.cmc.freeze_real

fixtures-freeze-real-global: ## LIVE: freeze only today's global metrics (~2 credits)
	$(live_guard)
	$(RUN) python -m receipts.cmc.freeze_real --global-only

fixtures-freeze-real-daily: ## LIVE: refetch only the daily series of today's real freeze (~7 credits)
	$(live_guard)
	$(RUN) python -m receipts.cmc.freeze_real --daily-only

harvest-plan: ## The credit plan until the Startup plan ends (no calls)
	@$(RUN) python -m receipts.harvest plan $(ARGS)

harvest: ## LIVE: save Startup-only data before 10 Dec 03:22 UTC (ARGS="ath" or "history ...")
	$(live_guard)
	$(RUN) python -m receipts.harvest $(ARGS)

eval-live: ## LIVE: eval with the real LLM (SPLIT=dev, MAX_CALLS=70; CMC stays frozen)
	$(live_guard)
	$(RUN) python eval/run_eval.py --live --split $(or $(SPLIT),dev) --max-calls $(or $(MAX_CALLS),70)

# ------------------------------------------------------------------ safety
api-key: ## Create an API key for REST/MCP callers: make api-key LABEL=judges (prints it once)
	@test -n "$(LABEL)" || { echo 'usage: make api-key LABEL=<name>'; exit 2; }
	@$(RUN) python -m receipts.auth new "$(LABEL)"

secrets-check: ## Scan tracked + untracked (non-ignored) files for secrets (values never printed)
	@$(RUN) python -m receipts.secrets_scan .

install-hooks: ## Use the versioned git hooks in .githooks/ (pre-commit runs secrets-check)
	@git config core.hooksPath .githooks && echo "git hooks: .githooks/ installed"
