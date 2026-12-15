.PHONY: up web up-docker down build logs test lint db-init prompts-push prompts-pull

# api + worker in Docker; run the web on the host with `make web` (much faster page compiles).
up:
	docker compose up -d --build

web:
	cd web && npm run dev:local

# Everything in Docker, the web too (slow on Windows and macOS; see compose.yaml).
up-docker:
	docker compose --profile web up --build

down:
	docker compose down

logs:
	docker compose logs -f

test:
	cd api && uv run pytest

lint:
	cd api && uv run ruff check . && uv run ruff format --check .
	cd web && npm run lint

# AI Note Taker: create or update its tables in Aurora (needs DB_HOST and AWS credentials).
db-init:
	cd api && uv run python -m app.manage init-db

prompts-push:
	cd api && uv run python -m app.prompts push

prompts-pull:
	cd api && uv run python -m app.prompts pull
