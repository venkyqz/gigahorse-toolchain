#pragma once
#include <cassert>
#include <cstdint>
// Interior reads only. A zero mask is reserved for the full range at a tail.
extern "C" int64_t sea_demand(int64_t pop, int64_t op) {
  if (op > 0)
    return int64_t(1) << (op - 1);
  if (op < 0)
    return 1 | (int64_t(1) << (-op));
  assert(pop >= 0 && pop <= 17);
  return (int64_t(1) << pop) - 1;
}
extern "C" int64_t sea_count(int64_t mask) {
  return __builtin_popcountll(static_cast<uint64_t>(mask));
}
extern "C" int64_t sea_lane(int64_t value, int64_t ordinal) {
  uint64_t m = static_cast<uint64_t>(value);
  // Ordinary pops and a full tail read are contiguous. Otherwise there
  // are at most two bits, the two endpoints of a swap.
  if (!(m & (m + 1)))
    return ordinal;
  if (ordinal)
    m &= m - 1;
  assert(m);
  return __builtin_ctzll(m);
}
