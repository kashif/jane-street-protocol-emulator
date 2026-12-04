.PHONY: architecture-test architecture-evaluate architecture-compare formal-test pio-rtl-test rtl-test test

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

test: architecture-test formal-test rtl-test pio-rtl-test
