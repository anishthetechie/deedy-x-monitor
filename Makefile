# Deedy Watcher developer & operator commands.
# Override the interpreter with `make PYTHON=python3.12 test` if needed.
PYTHON ?= python

.PHONY: help test lint check dry-run test-notification audit install

help:  ## Show available commands
	@echo "Available targets:"
	@echo "  make install           Install runtime + dev dependencies"
	@echo "  make test              Run the pytest suite"
	@echo "  make lint              Run ruff"
	@echo "  make check             Run one live monitoring cycle"
	@echo "  make dry-run           Run one cycle with console output (no real email)"
	@echo "  make test-notification Send a sample notification"
	@echo "  make audit             Show the latest audit run"

install:  ## Install dependencies (runtime + dev)
	$(PYTHON) -m pip install -e ".[dev]"

test:  ## Run the test suite
	$(PYTHON) -m pytest

lint:  ## Lint with ruff
	$(PYTHON) -m ruff check .

check:  ## Run one live monitoring cycle
	$(PYTHON) -m deedy_monitor check --once

dry-run:  ## Run one cycle in dry-run mode (console, never sends real email)
	$(PYTHON) -m deedy_monitor check --once --dry-run

test-notification:  ## Send a sample notification through the active channel
	$(PYTHON) -m deedy_monitor test-notification

audit:  ## Show the most recent audit run
	$(PYTHON) -m deedy_monitor audit latest
