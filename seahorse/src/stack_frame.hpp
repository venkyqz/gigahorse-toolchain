#pragma once
#include <cstdint>
#include <limits>
#include <stdexcept>

// One word for a partial transfer's minimum input height m (high field)
// and its output height p when entered at that minimum (low field).
// Negative numbers denote a block with missing stack metadata.
extern "C" std::int64_t sea_effect(std::int64_t shape, std::int64_t pop,
                                   std::int64_t delta) {
  if (shape < 0)
    return -1;
  auto w = static_cast<std::uint64_t>(shape);
  std::int64_t p = static_cast<std::uint32_t>(w);
  auto add = pop > p ? pop - p : 0;
  // A valid EVM opcode consumes at most 17 words and pushes at most 17.
  // Refuse an unrepresentable shape rather than wrapping into the other field.
  if ((w >> 32) + add > std::numeric_limits<std::int32_t>::max() ||
      p + add + delta < 0 ||
      p + add + delta > std::numeric_limits<std::uint32_t>::max())
    throw std::overflow_error("local stack effect out of range");
  return static_cast<std::int64_t>(w + (static_cast<std::uint64_t>(add) << 32) +
                                   add + delta);
}
extern "C" std::int64_t sea_need(std::int64_t shape) {
  return static_cast<std::uint64_t>(shape) >> 32;
}
extern "C" std::int64_t sea_height(std::int64_t shape) {
  return static_cast<std::uint32_t>(shape);
}
extern "C" std::int64_t sea_limit(std::int64_t shape) {
  return shape < 0 ? 0 : std::numeric_limits<std::int64_t>::max();
}
