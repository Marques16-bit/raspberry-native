# SPDX-License-Identifier: GPL-3.0-or-later
#
# Builds the oracle (tools/oracle/oracle.cpp) against a Dynarmic that is already compiled.
#
#   make DYN_SRC=<eden>/externals/dynarmic/src DEPS=<dir with boost fmt mcl xbyak> DYN_OBJ=<dir of .o files>
#
# DYN_OBJ must hold the objects of Dynarmic's A64 frontend and x86-64 backend (everything under
# src/dynarmic except the A32 files, the other architectures, and tests), plus fmt's format.cc/os.cc and
# a tiny file that defines AssertFailSoftImpl/AssertFatalImpl/FmtLogMessageImpl. docs/ORACLE.md says
# how the objects used for the committed vectors were produced.
DYN_SRC ?= $(error set DYN_SRC to the Dynarmic source directory (the one that contains dynarmic/interface))
DEPS    ?= $(error set DEPS to the directory with boost, fmt, mcl and xbyak)
DYN_OBJ ?= $(error set DYN_OBJ to the directory with the compiled Dynarmic objects)

BOOST_I := $(foreach d,$(wildcard $(DEPS)/boost/libs/*/include) $(wildcard $(DEPS)/boost/libs/*/*/include),-I$(d))
DEFS := -DARCHITECTURE_x86_64 -DDYNARMIC_ENABLE_CPU_FEATURE_DETECTION=1 -DMCL_IGNORE_ASSERTS=1 \
        -DXBYAK_STRICT_CHECK_MEM_REG_SIZE=0 -DXBYAK_OLD_DISP_CHECK=1 -DFMT_USE_USER_DEFINED_LITERALS=1
INC  := -I$(DYN_SRC) $(BOOST_I) -I$(DEPS)/fmt/include -I$(DEPS)/mcl/include -I$(DEPS)/xbyak
CXX  ?= g++

oracle: oracle.cpp $(wildcard $(DYN_OBJ)/*.o)
	$(CXX) -std=c++20 -O1 -fno-rtti -w -pthread $(DEFS) $(INC) -c oracle.cpp -o oracle.o
	$(CXX) -O1 -pthread -o $@ oracle.o $(wildcard $(DYN_OBJ)/*.o) -lrt

clean:
	rm -f oracle oracle.o
.PHONY: clean
