CXX ?= c++
CXXFLAGS ?= -O3
CXXFLAGS += -std=c++17 -Wall -Wextra -Werror -fPIC -pthread
.PHONY: all check
all: build/origin.so build/reentry.so build/stack_summary.so build/stack_bits.so build/stack_fused.so build/choice_stack.so build/slot_delivery.so

CHOICE_HEADERS = src/choice_solver.hpp src/choice_row.hpp src/transfer.hpp src/bytecode.hpp
build/choice_stack.so: src/choice_stack.cpp $(CHOICE_HEADERS)
	mkdir -p build
	$(CXX) $(CXXFLAGS) -shared $< -o $@

build/slot_delivery.so: src/slot_delivery.cpp $(CHOICE_HEADERS) src/slot_delta.hpp src/slot_masks.hpp
	mkdir -p build
	$(CXX) $(CXXFLAGS) -shared $< -o $@

build/stack_summary.so: src/stack_summary.cpp src/stack_prefix.hpp
	mkdir -p build
	$(CXX) $(CXXFLAGS) -shared $< -o $@

build/stack_fused.so: src/stack_summary.cpp src/stack_prefix.hpp src/stack_bits.hpp src/stack_frame.hpp src/stack_reads.hpp
	mkdir -p build
	$(CXX) $(CXXFLAGS) -DSEAHORSE_PACKED -DSEAHORSE_FRAME -DSEAHORSE_READS -shared $< -o $@

build/stack_bits.so: src/stack_summary.cpp src/stack_prefix.hpp src/stack_bits.hpp
	mkdir -p build
	$(CXX) $(CXXFLAGS) -DSEAHORSE_PACKED -shared $< -o $@

build/%.so: src/%.cpp src/bytecode.hpp src/transfer.hpp src/region.hpp
	mkdir -p build
	$(CXX) $(CXXFLAGS) -shared $< -o $@

build/check_masks: tests/test_slot_delta.cpp src/slot_delta.hpp src/slot_masks.hpp
	mkdir -p build
	$(CXX) $(CXXFLAGS) -Isrc $< -o $@

check: all build/check_masks
	./build/check_masks
	python3 -BI -m unittest discover -s tests

build/simd_demo: src/simd_demo.cpp $(CHOICE_HEADERS) src/slot_delta.hpp
	mkdir -p build
	$(CXX) $(CXXFLAGS) $< -o $@

.PHONY: simd-demo
simd-demo: build/simd_demo
	./build/simd_demo $(if $(INPUT),arity.txt "$(INPUT)",--width 64)
