TOP ?= ..

CXXSTD := -std=c++17
include $(TOP)/mk/common_flags.mk

BUILD = build
EXE   = bin/xcov

OPT ?= -O2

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
           $(COVERAGE_CXXFLAGS)

LDFLAGS = -pthread -ldl -lcrypto -lstdc++fs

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

clean:
	rm -rf $(BUILD) bin
	rm -f libexec/xcov-npi-worker libexec/xcov-npi-worker.d libexec/.sdk-build

.PHONY: all clean

# Only the explicit URG exclusion path needs the vendor NPI SDK.
# Keep the default UCAPI binary buildable on machines without those headers.
ifneq ($(filter npi-worker libexec/xcov-npi-worker,$(MAKECMDGOALS)),)
include $(TOP)/mk/npi.mk

.PHONY: npi-worker FORCE
npi-worker: libexec/xcov-npi-worker

SDK_HOME := $(realpath $(VERDI_HOME))
SDK_LIBRARY := $(NPI_LIB)/libNPI.so
SDK_SIZE := $(shell stat -Lc %s '$(SDK_LIBRARY)')
SDK_MTIME := $(shell stat -Lc %Y '$(SDK_LIBRARY)')

libexec/xcov-npi-worker: src/npi_worker.cpp Makefile $(TOP)/mk/npi.mk \
        $(TOP)/xdebug/third_party/nlohmann/json.hpp libexec/.sdk-build \
        $(NPI_INC)/npi.h $(NPI_INC)/npi_cov.h $(SDK_LIBRARY)
	$(CXX) -std=c++11 $(OPT) -Wall -Wextra -MMD -MP -MF $@.d $(NPI_CXXFLAGS) -I$(TOP)/xdebug/third_party \
		-DXCOV_SDK_HOME='"$(SDK_HOME)"' -DXCOV_NPI_SIZE=$(SDK_SIZE) -DXCOV_NPI_MTIME=$(SDK_MTIME) \
		$< -o $@ $(NPI_LDFLAGS) -pthread

libexec/.sdk-build: FORCE
	@mkdir -p libexec
	@printf '%s\n' '$(SDK_HOME)' '$(SDK_SIZE):$(SDK_MTIME)' '$(CXX) $(OPT) $(NPI_CXXFLAGS) $(NPI_LDFLAGS)' > $@.tmp
	@cmp -s $@.tmp $@ || mv $@.tmp $@
	@rm -f $@.tmp

FORCE:
-include libexec/xcov-npi-worker.d
endif
