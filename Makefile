.PHONY: architecture-test architecture-evaluate architecture-compare formal-test pio-rtl-test rtl-test test v2-scorecard v2-formal-test v2-rtl-test v2-test

PYTHON ?= python3

architecture-test:
	$(PYTHON) -m pytest -q architecture/tests software/tests

architecture-evaluate:
	$(PYTHON) -m architecture.evaluate

architecture-compare:
	$(PYTHON) -m architecture.compare

formal-test:
	$(PYTHON) formal/verify_invariants.py

rtl-test:
	$(MAKE) -C test

pio-rtl-test:
	$(MAKE) -C test/pio

v2-scorecard:
	$(PYTHON) -m architecture.v2_scorecard

v2-formal-test:
	$(PYTHON) formal/verify_v2.py

v2-rtl-test:
	$(MAKE) -C test/v2

v2-test: architecture-test v2-formal-test v2-rtl-test

test: architecture-test formal-test rtl-test pio-rtl-test v2-formal-test v2-rtl-test
