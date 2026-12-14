#pragma once
#include <algorithm>
#include <cstdint>
#include <map>
#include <unordered_map>
#include <vector>

namespace delivery {
using Word = std::uint64_t;
struct Bits {
  Word first = 0;
  std::vector<Word> more;
  Word get(unsigned n) const {
    if (!n)
      return first;
    return n > more.size() ? 0 : more[n - 1];
  }
  void add(unsigned n, Word bits) {
    if (!n) {
      first |= bits;
      return;
    }
    if (more.size() < n)
      more.resize(n);
    more[n - 1] |= bits;
  }
  void set(unsigned i) { add(i / 64, Word(1) << (i % 64)); }
  void merge(const Bits &b) {
    first |= b.first;
    for (unsigned i = 0; i < b.more.size(); ++i)
      if (b.more[i])
        add(i + 1, b.more[i]);
  }
  unsigned count() const {
    unsigned n = __builtin_popcountll(first);
    for (auto w : more)
      n += __builtin_popcountll(w);
    return n;
  }
};
struct Output {
  int source, target, def, chunk;
  Word denied;
};
struct Matrix {
  using Slice = std::unordered_map<int, Bits>;
  struct Port {
    Slice positions;
    std::vector<Word> prior;
  };
  std::map<int, Port> ports;
  struct Support {
    Bits targets, slots;
  };
  template <class Spend>
  void compact(int pc, Spend spend, std::vector<Output> &output) const {
    if (ports.size() < 2)
      return;
    std::unordered_map<int, Support> marginal;
    std::vector<int> dest;
    dest.reserve(ports.size());
    for (auto &[t, slice] : ports) {
      for (auto &[d, slots] : slice.positions) {
        auto &summary = marginal[d];
        summary.slots.merge(slots);
        if (t >= 0)
          summary.targets.set(dest.size());
      }
      if (t >= 0)
        dest.push_back(t);
    }
    // Wildcard exclusion. A producer occurs on a strict subset of destinations.
    for (auto &[d, present] : marginal) {
      // Match the set-based budget for a controlled comparison.
      spend(dest.size() * (1 + present.slots.count()));
      for (unsigned i = 0; i < dest.size(); i += 64) {
        size_t n = dest.size() - i;
        Word active = n >= 64 ? ~Word(0) : (Word(1) << n) - 1;
        Word miss = active & ~present.targets.get(i / 64);
        while (miss) {
          unsigned j = __builtin_ctzll(miss);
          output.push_back({pc, dest[i + j], d, -1, 0});
          miss &= miss - 1;
        }
      }
    }
    // An absent target is already covered by the wildcard. Iterate only
    // present (destination,producer) pairs, comparing 64 positions at once.
    for (auto &[t, slice] : ports) {
      if (t < 0)
        continue;
      for (auto &[d, there] : slice.positions) {
        const auto &possible = marginal.at(d).slots;
        for (unsigned k = 0; k <= possible.more.size(); ++k) {
          auto denied = possible.get(k) & ~there.get(k);
          if (denied)
            output.push_back({pc, t, d, int(k), denied});
        }
      }
    }
  }
};
} // namespace delivery
