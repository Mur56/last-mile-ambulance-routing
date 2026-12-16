POWERSHELL ?= powershell
ENV_FILE ?= .env.local

.PHONY: doctor secrets first-run fetch-asr-model fetch-ollama-model test-backend test-frontend verify up up-openai up-dual up-ollama up-observability down ps logs config research-storage simulation

doctor:
	$(POWERSHELL) -NoProfile -ExecutionPolicy Bypass -File scripts/check-prerequisites.ps1

secrets:
	$(POWERSHELL) -NoProfile -ExecutionPolicy Bypass -File scripts/setup-dev-secrets.ps1

first-run: doctor secrets up-openai

fetch-asr-model:
	.venv/Scripts/python.exe scripts/setup_local_asr.py

fetch-ollama-model:
	$(POWERSHELL) -NoProfile -ExecutionPolicy Bypass -File scripts/setup-ollama-model.ps1 -EnvFile $(ENV_FILE)

test-backend:
	.venv/Scripts/python.exe -m pytest -q
	.venv/Scripts/ruff.exe check backend scripts
	.venv/Scripts/mypy.exe backend/app
	.venv/Scripts/python.exe scripts/generate_contracts.py --check

test-frontend:
	cd frontend && corepack pnpm install --frozen-lockfile --offline
	cd frontend && corepack pnpm run typecheck
	cd frontend && corepack pnpm test
	cd frontend && corepack pnpm run build

verify: config test-backend test-frontend
	.venv/Scripts/python.exe scripts/smoke_backend.py

up: up-openai

up-openai:
	$(POWERSHELL) -NoProfile -ExecutionPolicy Bypass -File scripts/run-local.ps1 -EnvFile $(ENV_FILE)

up-dual:
	$(POWERSHELL) -NoProfile -ExecutionPolicy Bypass -File scripts/run-local.ps1 -EnvFile $(ENV_FILE) -WithOllama

up-ollama:
	$(POWERSHELL) -NoProfile -ExecutionPolicy Bypass -File scripts/run-local.ps1 -EnvFile $(ENV_FILE) -OllamaOnly

up-observability:
	$(POWERSHELL) -NoProfile -ExecutionPolicy Bypass -File scripts/run-local.ps1 -EnvFile $(ENV_FILE) -WithObservability

down:
	$(POWERSHELL) -NoProfile -ExecutionPolicy Bypass -File scripts/stop-local.ps1 -EnvFile $(ENV_FILE)

ps:
	docker compose --env-file $(ENV_FILE) ps

logs:
	docker compose --env-file $(ENV_FILE) logs --tail=200 -f api frontend

config:
	docker compose --env-file $(ENV_FILE) config --quiet

research-storage:
	$(POWERSHELL) -NoProfile -ExecutionPolicy Bypass -File scripts/run-local.ps1 -EnvFile $(ENV_FILE) -WithResearchStorage

simulation:
	$(POWERSHELL) -NoProfile -ExecutionPolicy Bypass -File scripts/run-local.ps1 -EnvFile $(ENV_FILE) -WithSimulation
