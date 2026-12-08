PYTHON ?= python3

.PHONY: test check run build up down logs

test:
	$(PYTHON) -m unittest discover -s tests -v

check:
	$(PYTHON) -m py_compile app.py tests/test_app.py
	rm -rf __pycache__ tests/__pycache__

run:
	$(PYTHON) app.py

build:
	docker compose build

up:
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f --tail=100 planner
