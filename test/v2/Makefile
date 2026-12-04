SIM ?= icarus
FST ?= -fst
TOPLEVEL_LANG ?= verilog
SRC_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST)))/../../src/v2)
ROOT_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST)))/../..)
export PYTHONPATH := $(ROOT_DIR):$(PYTHONPATH)

ifneq ($(GATES),yes)
SIM_BUILD = sim_build/v2
VERILOG_SOURCES += $(SRC_DIR)/host_spi_msb.v $(SRC_DIR)/bank_pool.v $(SRC_DIR)/tile_engine.v $(SRC_DIR)/project_v2.v
else
export GL_TEST = 1
SIM_BUILD = sim_build/v2-gl
COMPILE_ARGS += -DGL_TEST -DFUNCTIONAL -DSIM
PDK ?= ihp-sg13cmos5l
PDK_CELL_PREFIX = $(patsubst ihp-%,%,$(PDK))
PDK_LIBS_REF = $(PDK_ROOT)/$(PDK)/libs.ref
VERILOG_SOURCES += $(PDK_LIBS_REF)/$(PDK_CELL_PREFIX)_io/verilog/$(PDK_CELL_PREFIX)_io.v
VERILOG_SOURCES += $(wildcard $(PDK_LIBS_REF)/$(PDK_CELL_PREFIX)_stdcell/verilog/$(PDK_CELL_PREFIX)_udp.v)
VERILOG_SOURCES += $(PDK_LIBS_REF)/$(PDK_CELL_PREFIX)_stdcell/verilog/$(PDK_CELL_PREFIX)_stdcell.v
NETLIST ?= $(ROOT_DIR)/runs/v2-quad/runs/v2-gds-signoff/final/nl/tt_um_kashif_protocol_emulator_v2.nl.v
VERILOG_SOURCES += $(NETLIST)
endif

VERILOG_SOURCES += $(PWD)/tb_v2.v
TOPLEVEL = tb_v2
COCOTB_TEST_MODULES = test_v2

include $(shell cocotb-config --makefiles)/Makefile.sim
