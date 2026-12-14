#pragma once
#include <cstdint>
#include <stdexcept>
#if defined(__x86_64__) && (defined(__GNUC__) || defined(__clang__))
#include <immintrin.h>
#endif

namespace delivery {
// A constant word is identified by its producer. For an interned choice
// the identical pair ID suffices, regardless of its current anchor.
// This is an equality test for one delivery column only, never for a
// control state or a joint query over several words.
using Lane = std::uint64_t;
using Kernel = Lane (*)(const Lane *, Lane *, unsigned);
constexpr Lane signature = (Lane(1) << 63) | 0xffffffffULL;
inline Lane scalar(const Lane *src, Lane *prev, unsigned n) {
  Lane changed = 0;
  for (unsigned j = 0; j < n; ++j) {
    auto x = src[2 * j] & signature;
    changed |= Lane(x != prev[j]) << j;
    prev[j] = x;
  }
  return changed;
}
#if defined(__x86_64__) && (defined(__GNUC__) || defined(__clang__))
__attribute__((target("avx2"))) inline Lane avx2(const Lane *src, Lane *prev,
                                                 unsigned n) {
  Lane changed = 0;
  unsigned j = 0;
  const auto bits = _mm256_set1_epi64x(static_cast<long long>(signature));
  for (; j + 4 <= n; j += 4) {
    auto a = _mm256_loadu_si256(reinterpret_cast<const __m256i *>(src + 2 * j));
    auto b =
        _mm256_loadu_si256(reinterpret_cast<const __m256i *>(src + 2 * j + 4));
    auto x = _mm256_permute4x64_epi64(_mm256_unpacklo_epi64(a, b),
                                      _MM_SHUFFLE(3, 1, 2, 0));
    x = _mm256_and_si256(x, bits);
    auto dest = reinterpret_cast<__m256i *>(prev + j);
    auto eq = _mm256_cmpeq_epi64(x, _mm256_loadu_si256(dest));
    unsigned same = _mm256_movemask_pd(_mm256_castsi256_pd(eq));
    changed |= Lane(15 ^ same) << j;
    _mm256_storeu_si256(dest, x);
  }
  if (j != n)
    changed |= scalar(src + 2 * j, prev + j, n - j) << j;
  return changed;
}
__attribute__((target("avx512f"))) inline Lane avx512(const Lane *src,
                                                      Lane *prev, unsigned n) {
  Lane changed = 0;
  unsigned j = 0;
  const auto bits = _mm512_set1_epi64(static_cast<long long>(signature));
  const auto positions = _mm512_setr_epi64(0, 2, 4, 6, 8, 10, 12, 14);
  for (; j + 8 <= n; j += 8) {
    auto a = _mm512_loadu_si512(src + 2 * j);
    auto b = _mm512_loadu_si512(src + 2 * j + 8);
    auto x = _mm512_and_si512(
        _mm512_maskz_permutex2var_epi64(255, a, positions, b), bits);
    auto delta = _mm512_cmpneq_epi64_mask(x, _mm512_loadu_si512(prev + j));
    changed |= Lane(delta) << j;
    _mm512_storeu_si512(prev + j, x);
  }
  if (j != n)
    changed |= scalar(src + 2 * j, prev + j, n - j) << j;
  return changed;
}
#endif
inline Kernel kernel(int id) {
  if (id == 0)
    return nullptr;
  if (id == 1)
    return scalar;
#if defined(__x86_64__) && (defined(__GNUC__) || defined(__clang__))
  if ((id == 8 || id == -1) && __builtin_cpu_supports("avx512f"))
    return avx512;
  if ((id == 4 || id == -1) && __builtin_cpu_supports("avx2"))
    return avx2;
#endif
  if (id == -1)
    return scalar;
  throw std::invalid_argument("SIMD kernel unavailable on this CPU");
}
} // namespace delivery
