.PHONY: help infra-up infra-down up down logs migrate revision test-all test-go test-py smoke-test verify-ui build-full

PYTHON ?= .venv/bin/python
ALEMBIC ?= .venv/bin/alembic
PYTEST ?= .venv/bin/pytest

help:
	@echo "Cross-Border B2B Outbound Workbench — Common Commands"
	@echo "  make infra-up      Start Postgres & Redis containers"
	@echo "  make infra-down    Stop Postgres & Redis containers"
	@echo "  make migrate       Run Alembic database migrations (head)"
	@echo "  make test-go       Run Go email-verifier unit tests"
	@echo "  make test-py       Run all Python tests (Phase 1 + Phase 2 + Phase 3)"
	@echo "  make test-all      Run Go + Python + Next.js build checks"
	@echo "  make verify-ui     Run real-browser Playwright E2E verification across all 5 modules"
	@echo "  make smoke-test    Run end-to-end smoke test (CSV -> Enrich -> Dry-run -> Typebot)"
	@echo "  make build-full    Build all Docker Compose microservice images (--profile full)"
	@echo "  make up            Start full microservice stack via Docker Compose"
	@echo "  make down          Stop all Docker Compose services"

infra-up:
	docker compose up -d postgres redis

infra-down:
	docker compose stop postgres redis

migrate:
	$(ALEMBIC) -c packages/core/alembic.ini upgrade head

revision:
	@test -n "$(MSG)" || (echo "Usage: make revision MSG='describe change'" && exit 1)
	$(ALEMBIC) -c packages/core/alembic.ini revision --autogenerate -m "$(MSG)"

test-go:
	cd services/email-verifier && go test -v ./...

test-py:
	$(PYTEST) packages/core/tests services/enricher/tests services/api/tests -v

test-all: test-go test-py
	cd apps/web && npm run lint && npm run build

verify-ui: infra-up migrate
	$(PYTHON) scripts/e2e_verify_workbench.py

smoke-test: infra-up migrate
	MOCK_SMTP_CHECK=true MOCK_LLM=true MAILER_DRY_RUN=true IGNORE_TIMEZONE_WINDOW=true $(PYTHON) scripts/smoke_test.py

smoke-test-v2: infra-up migrate
	MOCK_SMTP_CHECK=true MOCK_LLM=true SKIP_VERIFY_ON_LOW_FIT=true MAILER_DRY_RUN=true IGNORE_TIMEZONE_WINDOW=true ENABLE_DEV_ENDPOINTS=true $(PYTHON) scripts/smoke_test_v2.py

smoke-test-v2-1: infra-up migrate
	MOCK_WA=true WA_DRY_RUN=true MOCK_LLM=true MAILER_DRY_RUN=true IGNORE_TIMEZONE_WINDOW=true ENABLE_DEV_ENDPOINTS=true $(PYTHON) scripts/smoke_test_v21.py

smoke-test-v2-2: infra-up migrate
	MOCK_INTENT_FEED=true MOCK_LLM=true MAILER_DRY_RUN=true WA_DRY_RUN=true IGNORE_TIMEZONE_WINDOW=true ENABLE_DEV_ENDPOINTS=true $(PYTHON) scripts/smoke_test_v22.py

smoke-test-v3: infra-up migrate
	MOCK_EMBEDDING=true MOCK_LLM=true DOCLING_PARSER_MODE=auto MAILER_DRY_RUN=true ENABLE_DEV_ENDPOINTS=true $(PYTHON) scripts/smoke_test_v3.py

smoke-test-v3-1: infra-up migrate
	MOCK_ENRICH_PROVIDERS=true MOCK_SMTP_CHECK=true MAILER_DRY_RUN=true IGNORE_TIMEZONE_WINDOW=true $(PYTHON) scripts/smoke_test_v31.py

smoke-test--v3-1: smoke-test-v3-1

smoke-test-v3-2: infra-up migrate
	MOCK_ESIGN=true DOCUSEAL_WEBHOOK_SECRET=change_me_docuseal_secret ENABLE_DEV_ENDPOINTS=true $(PYTHON) scripts/smoke_test_v32.py

build-full:
	docker compose --profile full build

up:
	docker compose --profile full up -d --build

down:
	docker compose --profile full down

logs:
	docker compose --profile full logs -f
