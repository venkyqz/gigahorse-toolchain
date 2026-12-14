#include "choice_solver.hpp"
#include "slot_delta.hpp"
#include "slot_masks.hpp"

namespace binary {
struct MaskDelivery {
  map<int, delivery::Matrix> sent;
  vector<delivery::Output> projected;
  delivery::Kernel compare = nullptr;
  uint64_t candidates = 0, inspected = 0;

  template <class Read>
  void add(int source, int target, const Row &out, Projection, Read each) {
    auto &port = sent[source].ports[target];
    const unsigned n = out.size() / 2;
    candidates += n;
    auto put = [&](unsigned i) {
      each(out[2 * i], [&](Key k) { port.positions[low(k) - 1].set(i); });
    };
    if (!compare) {
      for (unsigned i = 0; i < n; ++i)
        put(i);
      inspected += n;
      return;
    }
    // The projection is monotone. A repeat at the same slot, on the
    // same transfer, cannot add a new direct definition. A shorter
    // arrival does not invalidate earlier witnesses at deeper positions.
    auto &prior = port.prior;
    if (prior.size() < n)
      prior.resize(n, ~delivery::Lane(0));
    for (unsigned i = 0; i < n; i += 64) {
      auto changed =
          compare(out.data() + 2 * i, prior.data() + i, min(64u, n - i));
      inspected += __builtin_popcountll(changed);
      while (changed) {
        put(i + __builtin_ctzll(changed));
        changed &= changed - 1;
      }
    }
  }
  template <class Charge> void finish(Charge charge, set<Output> &) {
    for (auto &[pc, m] : sent)
      m.compact(pc, charge, projected);
  }
};
} // namespace binary

// 0 disables the change mask, 1 computes it sequentially, 4 and 8
// select AVX2 and AVX-512 respectively. -1 uses runtime CPU dispatch.
extern "C" int sea_mask_kernel(int selection) {
  try {
    auto f = delivery::kernel(selection);
    if (!f)
      return 0;
    if (f == delivery::scalar)
      return 1;
    return f == delivery::kernel(4) ? 4 : 8;
  } catch (...) {
    return -1;
  }
}

extern "C" int deliver_masks(const unsigned char *data, int size,
                             const int *arity, int mode, int fold,
                             int selection, int protect, uint64_t bound,
                             uint64_t fuel, const char *folder,
                             uint64_t *stats) {
  using namespace binary;
  try {
    if (!data || !folder || size <= 0 || size > 1000000 || mode < 0 || mode > 2)
      return failed;
    initialize(arity);
    ofstream wild(string(folder) + "/SHExcluded.facts"),
        mask(string(folder) + "/SHSlotProof.facts"),
        uses(string(folder) + "/SHMayUse.facts");
    for (auto f : {&wild, &mask, &uses})
      f->exceptions(ios::failbit | ios::badbit);
    vector<unsigned char> raw(data, data + size);
    Program prog(raw);
    Tests tests(prog, raw);
    Solver<MaskDelivery> s(prog, tests, Mode(mode), slots, fold, protect, bound,
                           fuel);
    auto &rows = s.delivery;
    rows.compare = delivery::kernel(selection);
    auto status = s.solve();
    stats[0] = s.visited;
    stats[1] = s.cost;
    stats[2] = s.joins;
    stats[3] = s.attempts;
    stats[4] = s.widest;
    stats[8] = rows.candidates;
    stats[9] = rows.inspected;
    if (status != closed)
      return status;
    unordered_set<int> origins;
    for (auto &r : rows.projected) {
      if (protect)
        origins.insert(r.def);
      if (r.chunk < 0)
        ++stats[5];
      else {
        ++stats[6];
        stats[7] += __builtin_popcountll(r.denied);
      }
    }
    if (stats[5] + stats[7] + s.answers.size() > 2000000)
      return capacity;
    for (auto &row : rows.projected) {
      ostream &out = row.chunk < 0 ? wild : mask;
      out << "0x" << hex << row.source << "\t0x" << row.target << "\t0x"
          << row.def << dec;
      if (row.chunk >= 0)
        out << '\t' << row.chunk << '\t' << row.denied;
      out << '\n';
    }
    for (const auto &v : s.answers) {
      if (v[0] != 2 || !origins.count(v[3]))
        continue;
      uses << "0x" << hex << v[1] << '\t' << dec << v[2] << "\t0x" << hex
           << v[3] << '\n';
      ++stats[10];
    }
    for (auto f : {&wild, &mask, &uses})
      f->close();
    return closed;
  } catch (...) {
    return failed;
  }
}
