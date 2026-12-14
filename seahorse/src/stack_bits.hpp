#pragma once
#include "stack_prefix.hpp"
#include <array>

// Compose a short selector vector over an immutable basis. Lane i names
// a position in that basis, never a producer, PC or EVM value.
namespace seahorse {
class Packed {
  using Word = __uint128_t;
  static constexpr unsigned stride = 6;
  static constexpr unsigned capacity = 128 / stride;
  static constexpr unsigned max_index = (1u << stride) - 1;
  static constexpr unsigned max_swap = 16;
  static constexpr D tag = D(1) << 62;
  static_assert(capacity >= max_swap + 1);

  // [select(B,lane_0), ..., select(B,lane_(n-1))] ++ B[k:]
  struct Window {
    Word lanes = 0;
    D base = 0;
    unsigned n = 0, k = 0;
    bool operator==(const Window &b) const {
      return base == b.base && lanes == b.lanes && n == b.n && k == b.k;
    }
    D index(D i) const {
      return i < n ? D((lanes >> (stride * i)) & max_index) : k + i - n;
    }
  };
  struct Fingerprint {
    size_t operator()(const Window &w) const noexcept {
      auto a = Hash{}({static_cast<D>(w.lanes), static_cast<D>(w.lanes >> 64)});
      return Hash{}({static_cast<D>(a), w.base}) ^ (w.n + 64 * w.k);
    }
  };
  Pool basis;
  std::vector<Window> saved;
  std::unordered_map<Window, D, Fingerprint> ids;
  std::array<Word, capacity + 1> ones{}, ramp{};

  Window get(D id) const {
    return id < tag ? Window{0, id, 0, 0} : saved[id - tag];
  }

  D intern(Window w) {
    while (w.n && w.k && w.index(w.n - 1) == w.k - 1) {
      --w.n;
      --w.k;
      w.lanes &= (Word(1) << (stride * w.n)) - 1;
    }
    if (!w.n)
      return basis.drop(w.base, w.k);
    auto [it, fresh] = ids.emplace(w, tag + static_cast<D>(saved.size()));
    if (fresh)
      saved.push_back(w);
    return it->second;
  }

  D materialize(const Window &w) {
    auto result = basis.drop(w.base, w.k);
    for (unsigned i = w.n; i > 0; --i)
      result = basis.cons(basis.read(w.base, w.index(i - 1)), result);
    return result;
  }

  void extend(Window &w, unsigned n) const {
    if (n <= w.n)
      return;
    auto extra = n - w.n;
    // Append the arithmetic sequence k, k+1, ..., k+extra-1.
    assert(w.k + extra <= max_index);
    w.lanes |= (ramp[extra] + w.k * ones[extra]) << (stride * w.n);
    w.n = n;
    w.k += extra;
  }

public:
  Packed() {
    for (unsigned n = 1; n <= capacity; ++n) {
      ones[n] = (ones[n - 1] << stride) | 1;
      ramp[n] = ramp[n - 1] | (Word(n - 1) << (stride * (n - 1)));
    }
  }
  D read(D id, D i) const {
    if (id < tag)
      return basis.read(id, i);
    const Window &w = saved[id - tag];
    return basis.read(w.base, w.index(i));
  }
  D size(D id) const {
    if (id < tag)
      return basis.size(id);
    const Window &w = saved[id - tag];
    D prefix = basis.size(w.base);
    if (prefix > w.k)
      return w.n + prefix - w.k;
    D n = w.n, first = basis.read(w.base, w.k);
    while (n && first > 0 && read(id, n - 1) == first - 1) {
      --n;
      --first;
    }
    return n;
  }
  D step(D id, D pop, D perm, D def, D extra) {
    auto w = get(id);
    // At entry every selector is at most k+16. Leave one free code for
    // the next pointwise increment. A rebase is lossless, including holes.
    if (w.n == capacity || w.k > max_index - max_swap - 1)
      w = Window{0, materialize(w), 0, 0};
    if (perm < 0) {
      if (def)
        return basis.step(materialize(w), pop, perm, def, extra);
      auto depth = static_cast<unsigned>(-perm);
      assert(depth >= 1 && depth <= max_swap);
      extend(w, depth + 1);
      const unsigned s = depth * stride;
      const Word diff = (w.lanes ^ (w.lanes >> s)) & max_index;
      w.lanes ^= diff | (diff << s);
      return intern(w);
    }
    if (perm > 0 && !def) {
      const Word src = w.index(perm - 1);
      assert(src <= max_index);
      w.lanes = (w.lanes << stride) | src;
      ++w.n;
      return intern(w);
    }
    // A retained DUP is a fresh push with no consumption of the old prefix.
    const unsigned consumed = perm > 0 ? 0 : static_cast<unsigned>(pop);
    if (consumed >= w.n) {
      auto base = basis.drop(w.base, w.k + consumed - w.n);
      return def ? basis.cons(def, base) : base;
    }
    w.lanes >>= stride * consumed;
    w.n -= consumed;
    if (def) {
      // No lane overflows. Increment every old reference in parallel,
      // move them down one position and insert the new basis word at zero.
      w.base = basis.cons(def, w.base);
      w.lanes = (w.lanes + ones[w.n]) << stride;
      ++w.n;
      ++w.k;
    }
    return intern(w);
  }
};
} // namespace seahorse
