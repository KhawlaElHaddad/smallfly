PYTHON      := python3
MAP         ?= maps/easy/01_linear_path.txt

MYPY_FLAGS  := --warn-return-any --warn-unused-ignores \
	           --ignore-missing-imports --disallow-untyped-defs \
	           --check-untyped-defs

.PHONY: all install run debug clean lint lint-strict test check

all: lint

install:
	$(PYTHON) -m pip install --upgrade pip
	$(PYTHON) -m pip install -r requirements.txt

run:
	$(PYTHON) main.py $(MAP)

debug:
	$(PYTHON) -m pdb main.py $(MAP)

test:
	$(PYTHON) -m pytest -q

check:
	$(PYTHON) check_all.py


lint:
	flake8 .
	mypy . $(MYPY_FLAGS)

lint-strict:
	flake8 .
	mypy . --strict

clean:
	rm -rf .mypy_cache .pytest_cache
	find . -type d -name '__pycache__' -exec rm -rf {} +
	find . -type f -name '*.pyc' -delete
