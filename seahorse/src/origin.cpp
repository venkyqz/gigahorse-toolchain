// Entry-relative symbolic execution at a candidate fragment, independent of IR.
// Numeric control labels and definition identity have separate coordinates.
#include "transfer.hpp"
#include <mutex>
using namespace du;
namespace {
using Word = pair<int, int>; // (label, producer). Negative producers are formals.
using Stack = vector<Word>;
using Node = pair<int, Stack>;
using Tuple = vector<int>; // destination producer followed by result producers
using Exits = map<int, set<Tuple>>;
// Store a finite upper bound on which inputs can be read by each operand.
// A single local alternative represents all definitions created inside.
struct ReadSupport {
  map<int,set<int>> targets;
  map<int,map<int,set<int>>> ports;
  void record(const du::Block &b, const Stack &s, int destination) {
    targets[b.tail].insert(destination);
    for (auto use : b.uses) {
      int origin = s.at(use.slot).second;
      ports[b.tail][use.site].insert(origin < 0 ? -origin-1 : -1);
    }
  }
  void emit(ostream &out, int entry) const {
    for(const auto &[tail, labels] : targets) {
      if(labels.size()<2 || !ports.count(tail)) continue;
      for(const auto &[site, choices] : ports.at(tail))
        for(int arg : choices)
          out << "0x" << hex << entry << "\t0x" << site/8 << dec << '\t'
              << site%8 << '\t' << arg << '\n';
    }
  }
};
struct Frame {
  int m = 0, r = 0;
  set<int> tails;
};

int label(const du::Block &b, const Stack &s) {
  if (b.target >= 0) return b.target;
  auto word = s.at(-b.target - 1);
  if (word.first >= 0) return word.first;
  // An AND can preserve the numeric label, never its definition.
  for (auto op : b.uses)
    if (op.site == site(b.tail, 0) && op.slot == -b.target - 1)
      return word.second == word.first ? word.first : 0;
  return 0;
}

bool prove(const du::Program &p, int entry, const Frame &f, int &budget, Exits &exits, ReadSupport *reads) {
  if (f.m <= 0 || f.m > 32 || f.r < 0 || f.r >= 50) return false;
  Stack seed;
  for (int i = 1; i <= f.m; ++i) seed.emplace_back(-i, -i);
  set<Node> seen;
  vector<Node> todo{{entry, seed}};
  while (!todo.empty()) {
    Node cur = std::move(todo.back());
    todo.pop_back();
    if (--budget < 0) return false;
    if (!seen.insert(cur).second) continue;
    if (seen.size() > 4000) return false;
    const auto &b = p.code.at(cur.first);
    const Stack &s = cur.second;
    if (b.unsupported || b.need > int(s.size()) || int(s.size()) + b.peak >= 128)
      return false;
    if (b.op == 0 || b.op == 243 || b.op >= 253) continue;
    Stack out;
    for (auto x : b.prefix) {
      if (x.def < 0) {
        out.push_back(s.at(-x.def - 1));
      } else {
        int t = x.label < 0 ? s.at(-x.label - 1).first : x.label;
        out.emplace_back(max(0, t), x.def);
      }
    }
    out.insert(out.end(), s.begin() + b.need, s.end());
    if (b.next >= 0) todo.emplace_back(b.next, out);
    if (b.op != 86 && b.op != 87) continue;
    int t = label(b, s);
    if (reads && b.op == 86 && t > 0 && b.target < 0) reads->record(b, s, t);
    if (t > 0) {
      // The same raw exit can also be an internal jump. Its port is ambiguous.
      if (f.tails.count(b.tail)) return false;
      todo.emplace_back(t - 1, std::move(out));
      continue;
    }
    if (t != -f.m || b.op != 86 || !f.tails.count(b.tail) ||
        int(out.size()) != f.r) return false;
    Tuple tuple{t};
    for (auto word : out) {
      if (word.second == t) return false;
      tuple.push_back(word.second);
    }
    exits[b.tail].insert(std::move(tuple));
  }
  return exits.size() == f.tails.size();
}
} // namespace

extern "C" int derive_ports(const unsigned char *bytes, size_t n, const char *arity,
                      const char *frames, const char *output, const char *audit, const char *supports,
                      int *counts) noexcept {
  try {
    if (!n || n > 1000000) return 1;
    static once_flag init;
    call_once(init, [&] {
      ifstream ar(arity);
      for (int i = 0; i < 256; ++i)
        if (!(ar >> pops[i] >> pushes[i])) throw runtime_error("arity");
    });
    ifstream in(frames);
    ofstream transport(output), details, uses;
    if (supports) uses.open(supports);
    if (audit) details.open(audit);
    if (!in || !transport || (audit && !details) || (supports && !uses)) return 2;
    map<int, Frame> candidates;
    string line;
    while (getline(in, line)) {
      int e, j, a, r;
      if (!(istringstream(line) >> hex >> e >> j >> dec >> a >> r)) return 3;
      auto &f = candidates[e];
      if (!f.tails.empty() && (f.m != a || f.r != r)) return 4;
      f.m = a;
      f.r = r;
      f.tails.insert(j);
    }
    const int cap = 200000;
    int budget = cap, proofs = 0, bindings = 0, variants = 0;
    if (!candidates.empty()) {
      const vector<unsigned char> raw(bytes, bytes + n);
      du::Program p(raw);
      for (const auto &[pc, f] : candidates) {
        if (budget <= 0) break;
        auto pos = lower_bound(p.code.begin(), p.code.end(), pc,
                               [](const du::Block &b, int x) { return b.pc < x; });
        if (pos == p.code.end() || pos->pc != pc || raw[pc] != 91) continue;
        Exits exits;
        ReadSupport reads;
        if (!prove(p, int(pos - p.code.begin()), f, budget, exits,
                   supports ? &reads : nullptr)) continue;
        if (supports) reads.emit(uses, pc);
        ++proofs;
        for (const auto &[tail, ways] : exits) {
          variants += int(ways.size());
          if (audit) {
            for (const auto &row : ways) {
              details << "0x" << hex << pc << "\t0x" << tail << dec;
              for (int x : row) details << '\t' << x;
              details << '\n';
            }
          }
          // Project only evidence that holds on every represented path.
          for (int port = 0; port <= f.r; ++port) {
            int x = ways.begin()->at(port);
            if (x >= 0 || any_of(ways.begin(), ways.end(),
                [&](const auto &tuple) { return tuple[port] != x; })) continue;
            transport << "0x" << hex << pc << "\t0x" << tail << dec << '\t'
                      << port << '\t' << -x - 1 << '\n';
            ++bindings;
          }
        }
      }
    }
    transport.close();
    if (audit) details.close();
    if (supports) uses.close();
    counts[0] = int(candidates.size());
    counts[1] = proofs;
    counts[2] = variants;
    counts[3] = bindings;
    counts[4] = cap - budget;
    return transport && (!audit || details) && (!supports || uses) ? 0 : 5;
  } catch (...) { return 6; }
}
