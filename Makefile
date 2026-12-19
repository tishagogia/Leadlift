# Optional shortcuts (Windows without make: run the commands directly).
.PHONY: test faults lint
test:
	python -m pytest
faults:
	python scripts/fault_demo.py
lint:
	ruff check . && ruff format --check src tests migrations scripts
