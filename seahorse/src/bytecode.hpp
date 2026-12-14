#pragma once
// Literal-label flow through the top 64 stack slots. Input programs are data.
#include <algorithm>
#include <array>
#include <cassert>
#include <cstdint>
#include <ctime>
#include <deque>
#include <fcntl.h>
#include <fstream>
#include <iostream>
#include <sstream>
#include <stdexcept>
#include <string>
#include <unistd.h>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

using namespace std;
namespace flow {
using Mask = uint64_t;
using Key = uint64_t;
constexpr int H = 64;
constexpr int OTHER =
    -1; // distinguished packet key, distinct from every block id
constexpr Mask bit(int slot) { return Mask(1) << slot; }
Key key(int a, int b) { return (Key(a) << 32) | uint32_t(b); }
array<int, 256> pops, pushes;
} // namespace flow
