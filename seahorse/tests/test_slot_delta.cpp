// Differential tests of change masks and sparse overflow words.
#include "slot_delta.hpp"
#include "slot_masks.hpp"
#include <cassert>
#include <random>
#include <set>
#include <tuple>

using delivery::Lane;

static void changes(std::mt19937_64 &rnd) {
  std::vector<delivery::Kernel> kernels{delivery::scalar};
  for (int k : {4, 8}) {
    try {
      kernels.push_back(delivery::kernel(k));
    } catch (const std::invalid_argument &) {
    }
  }
  for (unsigned n = 0; n <= 64; ++n) {
    for (unsigned step = 0; step < 128; ++step) {
      std::vector<Lane> input(2 * n + 2), old(n + 2);
      for (auto &x : input)
        x = rnd();
      for (auto &x : old)
        x = rnd() & delivery::signature;
      for (unsigned j = 0; j < n; ++j) {
        if (rnd() & 1)
          old[j + 1] = input[2 * j + 1] & delivery::signature;
      }
      auto next = old;
      Lane mask = 0;
      for (unsigned j = 0; j < n; ++j) {
        auto x = input[2 * j + 1];
        auto same = static_cast<std::uint32_t>(x) ==
                        static_cast<std::uint32_t>(old[j + 1]) &&
                    (x >> 63) == (old[j + 1] >> 63);
        if (!same)
          mask |= Lane(1) << j;
        next[j + 1] = x & delivery::signature;
      }
      for (auto f : kernels) {
        auto actual = old;
        assert(f(input.data() + 1, actual.data() + 1, n) == mask);
        assert(actual == next);
        assert(f(input.data() + 1, actual.data() + 1, n) == 0);
      }
    }
  }
}

static void supports(std::mt19937_64 &rnd) {
  using Item = std::pair<unsigned, int>;
  for (int count : {1, 2, 63, 64, 65, 127, 128, 129}) {
    delivery::Matrix m;
    std::set<Item> all;
    std::map<int, std::set<Item>> at;
    std::map<int, std::set<int>> anywhere;
    for (int t = -1; t < count; ++t) {
      auto &slice = m.ports[t].positions;
      for (int i = 0; i < 40; ++i) {
        unsigned slot = (i == 0) ? 1023 : unsigned(rnd() % 1024);
        int origin = int(rnd() % 23);
        all.emplace(slot, origin);
        at[t].emplace(slot, origin);
        anywhere[t].insert(origin);
        slice[origin].set(slot);
      }
    }
    std::vector<delivery::Output> records;
    m.compact(
        10, [](size_t) {}, records);
    std::map<int, std::set<int>> excluded;
    std::map<int, std::set<Item>> removed;
    for (auto r : records) {
      assert(r.target >= 0 && r.target < count);
      if (r.chunk < 0) {
        excluded[r.target].insert(r.def);
        continue;
      }
      assert(anywhere[r.target].count(r.def));
      for (unsigned i = 0; i < 64; ++i)
        if (r.denied & (Lane(1) << i))
          removed[r.target].emplace(64 * r.chunk + i, r.def);
    }
    for (int t = 0; t < count; ++t) {
      for (auto item : all) {
        bool ok = !excluded[t].count(item.second) && !removed[t].count(item);
        assert(ok == bool(at[t].count(item)));
      }
    }
  }
}
int main() {
  std::mt19937_64 rng(1527);
  changes(rng);
  supports(rng);
}
