.PHONY: architecture-test architecture-evaluate architecture-compare formal-test rtl-test v2-scorecard v1-formal-test v1-rtl-test v1-pio-test v1-test test

PYTHON ?= python3

architecture-test:
	$(PYTHON) -m pytest -q architecture/tests software/tests

architecture-evaluate:
	$(PYTHON) -m architecture.evaluate

architecture-compare:
	$(PYTHON) -m architecture.compare

v2-scorecard:
	$(PYTHON) -m architecture.v2_scorecard

formal-test:
	$(PYTHON) formal/verify_v2.py

rtl-test:
	$(MAKE) -C test

v1-formal-test:
	$(PYTHON) formal/verify_invariants.py

v1-rtl-test:
	$(MAKE) -C archive/v1/test

v1-pio-test:
	$(MAKE) -C archive/v1/pio

v1-test: v1-formal-test v1-rtl-test v1-pio-test

test: architecture-test formal-test rtl-test
