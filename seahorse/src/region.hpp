#pragma once
// Entry-relative symbolic stacks. Incoming atoms have negative IDs, valid
// destination blocks have positive IDs, and a fresh opaque word has ID zero.
#include "transfer.hpp"
using namespace du;
namespace {
constexpr int initial = 32;
struct State {
  int b;
  vector<int> w;
  bool operator==(const State &s) const { return b == s.b && w == s.w; }
};
struct Hash {
  size_t operator()(const State &s) const {
    size_t h = s.b;
    for (int v : s.w)
      h = (h ^ uint32_t(v)) * 0x9e3779b185ebca87ULL;
    return h;
  }
};
struct Interpreter {
  const Program &p;
  vector<vector<pair<int, int>>> denied;
  vector<int> seed;
  int total = 0, rows = 0;
  explicit Interpreter(const Program &x) : p(x), denied(p.code.size()) {
    for (int i = 1; i <= initial; i++)
      seed.push_back(-i);
  }
  int block(int pc) const {
    auto it =
        lower_bound(p.code.begin(), p.code.end(), pc,
                    [](const du::Block &b, int pos) { return b.pc < pos; });
    return it == p.code.end() || it->pc != pc ? -1 : int(it - p.code.begin());
  }
  void query(int entry, ostream &out) {
    unordered_set<State, Hash> seen;
    vector<pair<State, int>> work;
    work.emplace_back(State{entry, seed}, -1);
    int need = 0, origin = 0, retH = -1;
    set<int> exits;
    int effort = 0;
    while (!work.empty()) {
      auto [cur, blocked] = std::move(work.back());
      work.pop_back();
      if (++effort > 8000 || ++total > 200000)
        return;
      auto &b = p.code[cur.b];
      const auto &words = cur.w;
      int h = int(words.size());
      if (b.unsupported || b.need > h || h + b.peak >= 128)
        return;
      need = max(need, initial + b.need - h);
      if (need > initial || (origin && origin != -need))
        return;
      if (blocked < 0 && !seen.insert(cur).second)
        continue;
      if (seen.size() > 4000)
        return;
      if (b.op == 0 || b.op == 243 || b.op >= 253)
        continue;
      vector<int> post;
      post.reserve(h + b.delta);
      for (auto x : b.prefix) {
        int t = x.label < 0 ? words[-x.label - 1] : x.label;
        if (x.def >= 0 && t < 0)
          t = 0;
        post.push_back(t);
      }
      post.insert(post.end(), words.begin() + b.need, words.end());
      auto forward = [&](int n) {
        if (blocked == n)
          return;
        int nextBlocked = -1;
        for (auto [g, d] : denied[cur.b])
          if (g == n)
            nextBlocked = d;
        work.emplace_back(State{n, post}, nextBlocked);
      };
      if (b.next >= 0)
        forward(b.next);
      if (b.op != 86 && b.op != 87)
        continue;
      int t = b.target < 0 ? words[-b.target - 1] : b.target;
      if (t > 0) {
        forward(t - 1);
        continue;
      }
      if (!t || b.op == 87 || t != -need || (origin && origin != t) ||
          find(post.begin(), post.end(), t) != post.end())
        return;
      if (retH >= 0 && int(post.size()) != retH)
        return;
      origin = t;
      retH = int(post.size());
      exits.insert(b.tail);
    }
    if (!origin || -origin != need)
      return;
    int r = retH - initial + need;
    if (r < 0 || r >= 50)
      return;
    for (int tail : exits) {
      out << "0x" << hex << p.code[entry].pc << "\t0x" << tail << dec << '\t'
          << need << '\t' << r << '\n';
      ++rows;
    }
  }
};
} // namespace

inline pair<int, int> summarize(const Program &p,
                                const vector<unsigned char> &raw, istream &cuts,
                                ostream &out) {
  Interpreter m(p);
  int b, g, d;
  while (cuts >> hex >> b >> g >> d) {
    int i = m.block(b), j = m.block(g), k = m.block(d);
    if (min({i, j, k}) >= 0)
      m.denied[i].emplace_back(j, k);
  }
  set<int> roots;
  for (int i = 0; i < int(raw.size()); ++i) {
    int op = raw[i];
    if (op < 95 || op > 127)
      continue;
    unsigned v = 0;
    for (int n = 0; n < op - 95; n++) {
      ++i;
      if (i >= int(raw.size())) {
        v = raw.size();
        break;
      }
      if (v < raw.size())
        v = (v << 8) + raw[i];
    }
    if (v < raw.size() && raw[v] == 91) {
      int j = m.block(int(v));
      if (j >= 0)
        roots.insert(j);
    }
  }
  for (int j : roots) {
    if (m.total >= 200000)
      break;
    m.query(j, out);
  }
  return {m.rows, m.total};
}
