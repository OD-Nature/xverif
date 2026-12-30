TOP ?= ..

CXXSTD := -std=c++17
include $(TOP)/mk/common_flags.mk

TOOLCHAIN_ID ?=
OUT_DIR ?=
ifneq ($(strip $(TOOLCHAIN_ID)),)
BUILD ?= build/toolchains/$(TOOLCHAIN_ID)
else
BUILD ?= build
endif
ifneq ($(strip $(OUT_DIR)),)
EXE   ?= $(OUT_DIR)/xcov
else
EXE   ?= bin/xcov
endif

OPT ?= -O2
EXTRA_CXXFLAGS ?=
EXTRA_LDFLAGS  ?=
CONDA_PYTHON = $(abspath $(TOP)/.conda-xverif/bin/python)
PYTHON ?= $(if $(wildcard $(CONDA_PYTHON)),$(CONDA_PYTHON),python3)

# Code coverage instrumentation is opt-in; ordinary builds must not change.
COVERAGE ?= 0
ifeq ($(COVERAGE),1)
COVERAGE_CXXFLAGS = --coverage -O0 -g
else
COVERAGE_CXXFLAGS =
endif

CXXFLAGS = $(COMMON_CXXFLAGS) $(OPT) -g -pthread \
           -I$(BUILD) -Isrc \
           -isystem $(TOP)/xdebug/third_party \
           $(COVERAGE_CXXFLAGS) $(EXTRA_CXXFLAGS)

LDFLAGS = -pthread -ldl -lcrypto -lstdc++fs $(EXTRA_LDFLAGS)

CORE_SRCS = \
	src/core/errors.cpp \
	src/core/fs.cpp \
	src/core/logging.cpp \
	src/core/sha256.cpp \
	src/core/run_manifest.cpp

API_SRCS = \
	src/api/schema.cpp \
	src/api/protocol.cpp

COVERAGE_SRCS = \
	src/coverage/ucapi_loader.cpp \
	src/coverage/ucapi_backend.cpp \
	src/coverage/coverage_ref.cpp

EXCLUSION_SRCS = \
	src/exclusion/el_parser.cpp \
	src/exclusion/csv_parser.cpp

SESSION_SRCS = \
	src/session/session.cpp

ACTION_SRCS = \
	src/actions/catalog.cpp \
	src/actions/dispatch.cpp

MAIN_SRCS = src/main.cpp

SRCS = $(CORE_SRCS) $(API_SRCS) $(COVERAGE_SRCS) $(EXCLUSION_SRCS) \
       $(SESSION_SRCS) $(ACTION_SRCS) $(MAIN_SRCS)

OBJS = $(SRCS:%.cpp=$(BUILD)/%.o)
DEPS = $(OBJS:.o=.d)

.DEFAULT_GOAL := all

all: $(EXE)

$(EXE): $(OBJS)
	mkdir -p $(dir $@)
	$(CXX) $(CXXFLAGS) -o $@ $^ $(LDFLAGS)

$(BUILD)/%.o: %.cpp
	mkdir -p $(dir $@)
	$(CXX) $(CXXFLAGS) -MMD -MP -c -o $@ $<

-include $(DEPS)

ucapi-abi-check:
	$(PYTHON) tools/check_ucapi_abi.py --cxx="$(CXX)" --vcs-home="$(VCS_HOME)" $(if $(strip $(EXTRA_CXXFLAGS)),--cxxflags="$(EXTRA_CXXFLAGS)",)

NPI_WORKER_DIR = $(if $(strip $(OUT_DIR)),$(OUT_DIR)/libexec,libexec)
NPI_WORKER = $(NPI_WORKER_DIR)/xcov-npi-worker
NPI_WORKER_SDK = $(NPI_WORKER_DIR)/.xcov-sdk-build

# Per-profile rebuilds own only the requested product. In particular,
# libexec is shared with xdebug and EXE can be a custom UCAPI path.
clean: clean-ucapi clean-npi-worker

clean-ucapi:
	rm -rf "$(BUILD)"
	rm -f "$(EXE)"

clean-npi-worker:
	rm -f "$(NPI_WORKER)" "$(NPI_WORKER).d" "$(NPI_WORKER_SDK)" "$(NPI_WORKER_SDK).tmp"

.PHONY: all clean clean-ucapi clean-npi-worker ucapi-abi-check

# Only the explicit URG exclusion path needs the vendor NPI SDK.
# Keep the default UCAPI binary buildable on machines without those headers.
ifneq ($(filter npi-worker $(NPI_WORKER),$(MAKECMDGOALS)),)
# Match xcov.eda.resolve_verdi_home for the exclusion worker only.
ifneq ($(strip $(XVERIF_XCOV_VERDI_HOME)),)
override VERDI_HOME := $(XVERIF_XCOV_VERDI_HOME)
endif
include $(TOP)/mk/npi.mk

.PHONY: npi-worker FORCE
npi-worker: $(NPI_WORKER)

SDK_HOME := $(realpath $(VERDI_HOME))
SDK_LIBRARY := $(NPI_LIB)/libNPI.so
SDK_SIZE := $(shell stat -Lc %s '$(SDK_LIBRARY)')
SDK_MTIME := $(shell stat -Lc %Y '$(SDK_LIBRARY)')

$(NPI_WORKER): src/npi_worker.cpp Makefile $(TOP)/mk/npi.mk \
        $(TOP)/xdebug/third_party/nlohmann/json.hpp $(NPI_WORKER_SDK) \
        $(NPI_INC)/npi.h $(NPI_INC)/npi_cov.h $(SDK_LIBRARY)
	$(CXX) -std=c++11 $(OPT) -Wall -Wextra -MMD -MP -MF $@.d $(NPI_CXXFLAGS) -I$(TOP)/xdebug/third_party \
		-DXCOV_SDK_HOME='"$(SDK_HOME)"' -DXCOV_NPI_SIZE=$(SDK_SIZE) -DXCOV_NPI_MTIME=$(SDK_MTIME) \
		$(EXTRA_CXXFLAGS) $< -o $@ $(NPI_LDFLAGS) -pthread $(EXTRA_LDFLAGS)

$(NPI_WORKER_SDK): FORCE
	@mkdir -p $(NPI_WORKER_DIR)
	@printf '%s\n' '$(SDK_HOME)' '$(SDK_SIZE):$(SDK_MTIME)' '$(XCOV_WORKER_PATCH_SHA256)' \
		'$(CXX) $(OPT) $(NPI_CXXFLAGS) $(NPI_LDFLAGS) $(EXTRA_CXXFLAGS) $(EXTRA_LDFLAGS)' > $@.tmp
	@cmp -s $@.tmp $@ || mv $@.tmp $@
	@rm -f $@.tmp

FORCE:
-include $(NPI_WORKER).d
endif
