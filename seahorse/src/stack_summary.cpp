#include "stack_prefix.hpp"
#ifdef SEAHORSE_PACKED
#include "stack_bits.hpp"
#endif
#ifdef SEAHORSE_FRAME
#include "stack_frame.hpp"
#endif
#ifdef SEAHORSE_READS
#include "stack_reads.hpp"
#endif
namespace {
using seahorse::D;
#ifdef SEAHORSE_PACKED
seahorse::Packed pool;
#else
seahorse::Pool pool;
#endif
std::mutex guard;
} // namespace

extern "C" std::int64_t sea_step(D src, D pop, D kind, D def, D other) {
  const std::lock_guard<std::mutex> lock(guard);
  return pool.step(src, pop, kind, def, other);
}
extern "C" std::int64_t sea_read(D src, D slot) {
  const std::lock_guard<std::mutex> lock(guard);
  return pool.read(src, slot);
}
extern "C" std::int64_t sea_prefix(D src) {
  const std::lock_guard<std::mutex> lock(guard);
  return pool.size(src);
}
