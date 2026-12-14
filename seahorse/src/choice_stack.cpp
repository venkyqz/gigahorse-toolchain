#include "choice_solver.hpp"
namespace binary {
// The input limit is one million bytes. Code zero in the high field
// records the existence of a producer anywhere on this edge. Positive
// codes additionally retain one output index. Both fit in a signed int.
constexpr int slot_shift = 20;
constexpr int origin_mask = (1 << slot_shift) - 1;
static_assert((1024 << slot_shift) + origin_mask < INT32_MAX);

struct SetDelivery {
  map<int, map<int, unordered_set<int>>> sent;
  template <class Read>
  void add(int source, int target, const Row &out, Projection projection,
           Read each) {
    auto &defs = sent[source][target];
    for (size_t i = 0; i < out.size(); i += 2)
      each(out[i], [&](Key k) {
        int d = low(k) - 1;
        defs.insert(d);
        if (projection == slots)
          defs.insert(((int(i / 2) + 1) << slot_shift) | d);
      });
  }
  template <class Charge> void finish(Charge charge, set<Output> &answers) {
    for (auto &[s, ports] : sent) {
      if (ports.size() < 2)
        continue;
      unordered_set<int> all;
      for (auto &port : ports)
        all.insert(port.second.begin(), port.second.end());
      for (auto &[t, defs] : ports) {
        if (t < 0)
          continue;
        charge(all.size());
        for (auto item : all) {
          if (defs.count(item))
            continue;
          int slot = item >> slot_shift, d = item & origin_mask;
          // An edge-wide exclusion already covers every index at that edge.
          if (!slot)
            answers.insert({0, s, t, d});
          else if (defs.count(d))
            answers.insert({2 + slot, s, t, d});
        }
      }
    }
  }
};
} // namespace binary
// A nonzero status never supplies exclusions. Debug observations are
// generated only on explicit request, independently of the host decompiler.
extern "C" int solve_choices(const unsigned char *data, int size,
                             const int *arity, int mode, int projection,
                             int fold, int observe, uint64_t bound,
                             uint64_t fuel, uint64_t *stats, int *output,
                             uint64_t slots) {
  using namespace binary;
  try {
    if (size <= 0 || size > 1000000 || !data || mode < 0 || mode > 2 ||
        projection < 0 || projection > 2)
      return failed;
    initialize(arity);
    vector<unsigned char> raw(data, data + size);
    Program prog(raw);
    Tests t(prog, raw);
    Solver<SetDelivery> s(prog, t, Mode(mode), Projection(projection), fold,
                          observe, bound, fuel);
    auto rc = s.solve();
    stats[0] = s.visited;
    stats[1] = s.cost;
    stats[2] = s.joins;
    stats[3] = s.attempts;
    stats[4] = s.widest;
    stats[5] = s.answers.size();
    if (rc != closed)
      return rc;
    if (s.answers.size() > slots)
      return capacity;
    for (auto &row : s.answers)
      output = copy(row.begin(), row.end(), output);
    return closed;
  } catch (...) {
    return failed;
  }
}
