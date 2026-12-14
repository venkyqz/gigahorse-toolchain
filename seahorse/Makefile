CXX ?= c++
CXXFLAGS ?= -O3
CXXFLAGS += -std=c++17 -Wall -Wextra -Werror -fPIC -pthread
.PHONY: all check
all: build/origin.so build/reentry.so

build/%.so: src/%.cpp src/bytecode.hpp src/transfer.hpp src/region.hpp
	mkdir -p build
	$(CXX) $(CXXFLAGS) -shared $< -o $@

check: all
	python3 -BI -m unittest discover -s tests
