# Order 1904 - contract preprocessing. Run `make help` for targets.
.PHONY: help install check test evidence all

PYTHON ?= python

help:
	@echo "install   pip install -r requirements.txt"
	@echo "check     report interpreter, LibreOffice and missing imports"
	@echo "test      full pytest suite"
	@echo "evidence  regenerate docs/checks/* from real runs"
	@echo "all       install check test"

install:
	$(PYTHON) -m pip install -r requirements.txt

check:
	$(PYTHON) tools/check_env.py

test:
	$(PYTHON) -m pytest -q

evidence:
	$(PYTHON) tools/make_evidence.py

all: install check test

