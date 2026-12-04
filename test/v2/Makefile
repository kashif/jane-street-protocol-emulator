SIM ?= icarus
FST ?= -fst
TOPLEVEL_LANG ?= verilog
SRC_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST)))/../../src/v2)
ROOT_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST)))/../..)
export PYTHONPATH := $(ROOT_DIR):$(PYTHONPATH)

VERILOG_SOURCES += $(SRC_DIR)/host_spi_msb.v $(SRC_DIR)/bank_pool.v $(SRC_DIR)/tile_engine.v $(SRC_DIR)/project_v2.v
VERILOG_SOURCES += $(PWD)/tb_v2.v
TOPLEVEL = tb_v2
COCOTB_TEST_MODULES = test_v2
SIM_BUILD = sim_build/v2

include $(shell cocotb-config --makefiles)/Makefile.sim
