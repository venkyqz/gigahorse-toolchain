// Replay the producer-change detector independently of the native lift.
// The input contains the interleaved word and truth columns of reachable
// transfers, in their original order. No expected results enter the solver.
#include "choice_solver.hpp"
#include "slot_delta.hpp"
#include <iomanip>
#include <numeric>
#include <random>

namespace {
using namespace binary;
using delivery::Lane;
struct Event {
  size_t start, prior;
  unsigned length;
};
struct Trace {
  vector<Lane> words;
  vector<Event> events;
  size_t storage = 0;
  void append(const Row &row, size_t prior) {
    if (row.empty())
      return;
    unsigned n = unsigned(row.size() / 2);
    for (unsigned i = 0; i < n; i += 64)
      events.push_back({words.size() + 2 * i, prior + i, min(64u, n - i)});
    words.insert(words.end(), row.begin(), row.end());
  }
  void join(const Trace &other) {
    for (auto e : other.events)
      events.push_back({words.size() + e.start, storage + e.prior, e.length});
    words.insert(words.end(), other.words.begin(), other.words.end());
    storage += other.storage;
  }
};
struct Recorder {
  Trace trace;
  unordered_map<Key, size_t> offsets;
  template <class Visit>
  void add(int source, int target, const Row &row, Projection, Visit) {
    auto [it, fresh] =
        offsets.emplace(flow::key(source, target), offsets.size());
    if (fresh)
      trace.storage += 1024;
    trace.append(row, it->second * 1024);
  }
  template <class Spend> void finish(Spend, set<Output> &) {
    // Pack each cache to its actual maximum footprint before timing.
    vector<size_t> width(offsets.size());
    for (auto e : trace.events) {
      auto j = e.prior / 1024;
      width[j] = max(width[j], e.prior % 1024 + e.length);
    }
    trace.storage = 0;
    for (auto &w : width) {
      size_t n = w;
      w = trace.storage;
      trace.storage += n;
    }
    for (auto &e : trace.events)
      e.prior = width[e.prior / 1024] + e.prior % 1024;
  }
};
bool read_program(const string &text, Trace &trace) {
  size_t begin = text.rfind("0x", 0) == 0 || text.rfind("0X", 0) == 0 ? 2 : 0;
  if (text.size() <= begin || text.size() > 2000002 ||
      (text.size() - begin) % 2 ||
      text.find_first_not_of("0123456789abcdefABCDEF", begin) != string::npos)
    throw invalid_argument("expected one runtime hex string per line");
  vector<unsigned char> raw;
  for (size_t i = begin; i < text.size(); i += 2)
    raw.push_back(stoi(text.substr(i, 2), nullptr, 16));
  Program p(raw);
  Tests tests(p, raw);
  Solver<Recorder> solve(p, tests, signed_copy, slots, 2, false, 120000,
                         32000000);
  if (solve.solve() != closed)
    return false;
  trace.join(solve.delivery.trace);
  return true;
}
void synthetic(Trace &trace, unsigned n) {
  if (!n || n > 1024)
    throw invalid_argument("width must be 1..1024");
  Row r;
  for (unsigned i = 0; i < n; ++i) {
    r.push_back(flow::key(0, i + 1));
    r.push_back(i % 2);
  }
  trace.storage = n;
  for (unsigned i = 0; i < 4096; ++i) {
    auto j = (i % min(n, 17u));
    swap(r[0], r[2 * j]);
    swap(r[1], r[2 * j + 1]);
    trace.append(r, 0);
  }
}
uint64_t cpu_ns() {
  timespec t{};
  if (clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &t) != 0)
    throw runtime_error("CPU clock");
  return uint64_t(t.tv_sec) * 1000000000 + t.tv_nsec;
}
struct Mode {
  string name;
  delivery::Kernel run;
  vector<double> times;
};
volatile uint64_t sink = 0;
void measure(const Trace &trace) {
  if (trace.events.empty())
    throw invalid_argument("no nonempty transfer rows");
  vector<Mode> modes{{"scalar", delivery::scalar, {}}};
  for (auto k : {4, 8}) {
    try {
      modes.push_back({k == 4 ? "avx2" : "avx512", delivery::kernel(k), {}});
    } catch (const invalid_argument &) {
    }
  }
  vector<Lane> prev(trace.storage), expected;
  uint64_t changed = 0;
  for (auto &m : modes) {
    fill(prev.begin(), prev.end(), ~Lane(0));
    size_t j = 0;
    for (auto e : trace.events) {
      Lane word =
          m.run(trace.words.data() + e.start, prev.data() + e.prior, e.length);
      if (m.name == "scalar") {
        expected.push_back(word);
        changed += __builtin_popcountll(word);
      } else if (expected[j] != word)
        throw runtime_error("change mask mismatch");
      ++j;
    }
  }
  const size_t lanes = trace.words.size() / 2;
  const size_t loops = max<size_t>(1, 4000000 / lanes);
  mt19937 rng(27);
  vector<size_t> order(modes.size());
  iota(order.begin(), order.end(), 0);
  for (int round = 0; round <= 15; round++) {
    shuffle(order.begin(), order.end(), rng);
    for (auto j : order) {
      auto &m = modes[j];
      uint64_t checksum = 0;
      auto start = cpu_ns();
      for (size_t rep = 0; rep < loops; ++rep) {
        fill(prev.begin(), prev.end(), ~Lane(0));
        for (auto e : trace.events)
          checksum += m.run(trace.words.data() + e.start, prev.data() + e.prior,
                            e.length);
      }
      auto elapsed = cpu_ns() - start;
      sink = checksum;
      if (round)
        m.times.push_back(double(elapsed) / loops);
    }
  }
  cout << "slots " << lanes << "  masks " << trace.events.size() << "  changed "
       << changed << "  equal yes  rounds 15  repeats " << loops << "\n";
  cout << "kernel\tms/replay\tns/slot\tspeedup\n";
  for (auto &m : modes) {
    sort(m.times.begin(), m.times.end());
    auto med = m.times[7];
    cout << m.name << '\t' << fixed << setprecision(4) << med / 1e6 << '\t'
         << med / lanes << '\t' << modes[0].times[7] / med << '\n';
  }
}
} // namespace
int main(int argc, char **argv) {
  try {
    if (argc != 3)
      throw invalid_argument(
          "use simd_demo arity.txt input.hex or simd_demo --width 64");
    Trace trace;
    if (string(argv[1]) == "--width")
      synthetic(trace, stoul(argv[2]));
    else {
      ifstream table(argv[1]);
      int arity[512];
      for (auto &n : arity)
        if (!(table >> n))
          throw invalid_argument("invalid arity table");
      binary::initialize(arity);
      ifstream file(argv[2]);
      istream &input = string(argv[2]) == "-" ? cin : file;
      string text;
      int total = 0, complete = 0;
      while (input >> text) {
        ++total;
        complete += read_program(text, trace);
      }
      cout << "programs " << total << "  closed " << complete << '\n';
    }
    measure(trace);
    return 0;
  } catch (const exception &e) {
    cerr << e.what() << '\n';
    return 1;
  }
}
