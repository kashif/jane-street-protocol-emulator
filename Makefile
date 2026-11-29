.PHONY: architecture-test architecture-evaluate architecture-compare pio-rtl-test rtl-test test

PYTHON ?= python3

architecture-test:
	$(PYTHON) -m pytest -q architecture/tests software/tests

architecture-evaluate:
	$(PYTHON) -m architecture.evaluate

architecture-compare:
	$(PYTHON) -m architecture.compare

rtl-test:
	$(MAKE) -C test

pio-rtl-test:
	$(MAKE) -C test/pio

test: architecture-test rtl-test pio-rtl-test
