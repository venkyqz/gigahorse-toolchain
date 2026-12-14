#pragma once
// Exact union of products of signed binary selectors. Each column may
// depend on a single bit. Equal anchors denote a shared choice.
#include "transfer.hpp"

namespace binary {
using du::Block;
using du::Expr;
using du::Program;
using flow::Key;
using flow::key;
using Row = std::vector<Key>;
inline int high(Key x) { return int(x >> 32); }
inline int low(Key x) { return int(uint32_t(x)); }
constexpr Key mark = Key(1) << 63;
inline bool varied(Key w) { return w >= mark; }
inline int anchor(Key w) { return int((w ^ mark) >> 32); }
inline Key bit(int p, int pair) { return mark | key(p, pair); }

inline void combine(size_t &h, size_t v) {
  h ^= v + 0x9e3779b97f4a7c15ULL + (h << 6) + (h >> 2);
}
struct RowHash {
  size_t operator()(Row const &row) const noexcept {
    size_t h = row.size();
    for (auto v : row)
      combine(h, v);
    return h;
  }
};
struct Pair {
  Key a, b;
  bool operator==(Pair const &v) const { return a == v.a && b == v.b; }
};
struct PairHash {
  size_t operator()(Pair const &p) const noexcept {
    size_t h = p.a;
    combine(h, p.b);
    return h;
  }
};

struct Choices {
  vector<Pair> pairs;
  unordered_map<Pair, int, PairHash> ids;
  // Even and odd columns are the word and its predicate. Input
  // coordinates occupy [0,2048). Temporary names above this range are
  // scoped to a single block application and disappear on normalization.
  vector<int> remap;
  vector<uint64_t> known;
  uint64_t epoch = 0;
  explicit Choices(size_t size) : remap(2049 + size), known(remap.size()) {}

  int intern(Pair v) {
    auto [it, added] = ids.emplace(v, int(pairs.size()));
    if (added)
      pairs.push_back(v);
    return it->second;
  }
  Pair get(Key x) const { return pairs[low(x)]; }
  Key conditional(int pos, Key a, Key b) {
    return a == b ? a : bit(pos, intern({a, b}));
  }
  static int rank(Row const &r) {
    int n = 0;
    for (int i = 0; i < int(r.size()); ++i)
      n += varied(r[i]) && anchor(r[i]) == i;
    return n;
  }
  // A substitution may move, remove, negate or duplicate the first occurrence.
  // Rebind each surviving bit at its first output position.
  void normalize(Row &r) {
    ++epoch;
    for (int i = 0; i < int(r.size()); ++i) {
      auto &x = r[i];
      if (!varied(x))
        continue;
      auto p = anchor(x);
      auto [a, b] = get(x);
      if (known[p] != epoch) {
        remap[p] = a < b ? i + 1 : -1 - i;
        known[p] = epoch;
      }
      int code = remap[p];
      x = code > 0 ? bit(code - 1, low(x)) : conditional(-code - 1, b, a);
    }
  }
  // Any subset must make one consistent signed assignment for each broad bit.
  bool covers(Row const &broad, Row const &small) {
    ++epoch;
    for (int i = 0; i < int(broad.size()); ++i) {
      Key x = broad[i], y = small[i];
      if (!varied(x)) {
        if (x != y)
          return false;
        continue;
      }
      int v, p = anchor(x);
      auto [a, b] = get(x);
      if (varied(y)) {
        auto [s, t] = get(y);
        if (a == s && b == t)
          v = 2 + anchor(y);
        else if (a == t && b == s)
          v = -2 - anchor(y);
        else
          return false;
      } else if (y == a)
        v = -1;
      else if (y == b)
        v = 1;
      else
        return false;
      if (known[p] == epoch && remap[p] != v)
        return false;
      remap[p] = v;
      known[p] = epoch;
    }
    return true;
  }
  // The first difference determines which complementary halves are possible.
  bool join(Row &a, Row const &b) {
    int n = int(a.size()), axis = -2, first = -1;
    bool other = false;
    for (int i = 0; i < n; ++i) {
      auto x = a[i], y = b[i];
      if (x == y)
        continue;
      int k = -1;
      if (varied(x) || varied(y)) {
        if (!varied(x) || !varied(y) || anchor(x) != anchor(y)) {
          other = true;
          break;
        }
        auto [u, v] = get(x);
        auto [s, t] = get(y);
        if (u != t || v != s) {
          other = true;
          break;
        }
        k = anchor(x);
      }
      if (axis == -2) {
        axis = k;
        first = i;
      } else if (axis != k) {
        other = true;
        break;
      }
    }
    if (other) {
      const int l = rank(a), r = rank(b);
      if (l > r)
        return covers(a, b);
      if (l < r && covers(b, a)) {
        a = b;
        return true;
      }
      return false;
    }
    if (first < 0)
      return true;
    for (int i = first; i < n; ++i) {
      if (a[i] == b[i])
        continue;
      if (axis < 0)
        a[i] = conditional(first, a[i], b[i]);
      else
        a[i] = bit(first, low(a[i]));
    }
    normalize(a);
    return true;
  }
  void bind(Row &r, int p, bool one) const {
    for (auto &x : r)
      if (varied(x) && anchor(x) == p) {
        auto [a, b] = get(x);
        x = one ? b : a;
      }
  }
};
} // namespace binary
