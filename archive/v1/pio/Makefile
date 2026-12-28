SIM ?= icarus
FST ?= -fst
TOPLEVEL_LANG ?= verilog
ROOT_DIR := $(abspath ../../..)

SIM_BUILD = sim_build
VERILOG_SOURCES = $(ROOT_DIR)/archive/v1/src/pio_engine.v $(CURDIR)/pio_tb.v
TOPLEVEL = pio_tb
COCOTB_TEST_MODULES = test_pio
export PYTHONPATH := $(ROOT_DIR):$(PYTHONPATH)

include $(shell cocotb-config --makefiles)/Makefile.sim
