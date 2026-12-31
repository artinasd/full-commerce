.PHONY: install test lint build up down logs seed admin

install:
	cd backend && python -m venv .venv && .venv/bin/pip install -c constraints.txt -e ".[dev]"
	cd frontend && npm ci
	cd bot && python -m venv .venv && .venv/bin/pip install -c constraints.txt -e .

test:
	cd backend && .venv/bin/python -m pytest -q

lint:
	cd backend && .venv/bin/python -m ruff check app tests
	cd frontend && npx tsc --noEmit

build:
	cd frontend && npm run build

up:
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f --tail=100

seed:
	cd backend && .venv/bin/python -m app.cli seed

admin:
	@read -p "New administrator email: " email && docker compose exec api python -m app.cli create-admin --email "$$email"
