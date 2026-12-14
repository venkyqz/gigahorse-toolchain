#pragma once
// Local EVM stack transducers for one Souffle process. An ID <= 0 is an
// affine tail X[-id], X[-id+1], ... . A positive ID names an immutable
// cons cell above such a tail. Input positions and negative variable IDs
// stay in the original Gigahorse namespace.
#include <cassert>
#include <cstdint>
#include <limits>
#include <mutex>
#include <unordered_map>
#include <vector>

namespace seahorse {
using D = std::int64_t;
constexpr D hole = std::numeric_limits<D>::max();
struct Pair {
  D value, tail;
  bool operator==(const Pair &other) const {
    return value == other.value && tail == other.tail;
  }
};
struct Hash {
  std::size_t operator()(Pair k) const noexcept {
    auto h = static_cast<std::uint64_t>(k.value) * 0x9e3779b97f4a7c15ULL;
    return h ^ (static_cast<std::uint64_t>(k.tail) + (h << 6) + (h >> 2));
  }
};
struct Cell {
  D value, tail, size;
};
class Pool {
  std::vector<Cell> nodes{{0, 0, 0}};
  std::unordered_map<Pair, D, Hash> ids;

public:
  D size(D x) const { return x <= 0 ? 0 : nodes[x].size; }
  D drop(D x, D n) const {
    assert(n >= 0);
    while (x > 0 && n > 0) {
      x = nodes[x].tail;
      --n;
    }
    return x - n;
  }
  D read(D x, D i) const {
    x = drop(x, i);
    return x > 0 ? nodes[x].value : -x;
  }
  D cons(D v, D x) {
    // Restore an unchanged suffix even after swaps have materialized it.
    if (x < 0 && v == -x - 1)
      return x + 1;
    auto [it, fresh] = ids.emplace(Pair{v, x}, static_cast<D>(nodes.size()));
    if (fresh)
      nodes.push_back({v, x, 1 + size(x)});
    return it->second;
  }
  D step(D x, D pop, D perm, D def, D extra) {
    // A nonzero def denotes a DUP/SWAP which the host retained in the IR.
    if (perm > 0)
      return cons(def ? def : read(x, perm - 1), x);
    if (perm < 0) {
      D n = -perm;
      assert(n >= 1 && n <= 16);
      D prefix[17];
      for (D i = 0; i <= n; ++i) {
        prefix[i] = read(x, 0);
        x = drop(x, 1);
      }
      D result = cons(def ? (extra ? extra : hole) : prefix[0], x);
      for (D i = n - 1; i > 0; --i)
        result = cons(prefix[i], result);
      return cons(def ? def : prefix[n], result);
    }
    x = drop(x, pop);
    return def ? cons(def, x) : x;
  }
};
} // namespace seahorse
