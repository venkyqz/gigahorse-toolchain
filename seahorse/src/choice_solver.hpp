// Compute the same guarded observations as the backward model by a forward
// fixed point. One pair of columns per word, with independent anchors for a
// current definition and a truth bit when their dependencies differ.
#pragma once
#include "choice_row.hpp"
#include <mutex>
namespace binary {
enum Status { closed, partial, height, opcode, states, work, capacity, failed };
enum Mode { literal, shared, signed_copy };
enum Projection { conditions, transfers, slots };
using Output = array<int, 4>;
struct Atom {
  int source;
  bool neg;
};
struct Tests {
  vector<int8_t> value;
  vector<int> target;
  vector<Atom> condition, root;
  Tests(const Program &p, const vector<unsigned char> &raw)
      : value(raw.size() + 1, -1), target(p.code.size()),
        condition(p.code.size()), root(raw.size() + 1) {
    for (int pc = 0; pc < int(raw.size()); ++pc) {
      int op = raw[pc];
      if (op < 95 || op > 127)
        continue;
      int def = pc + 1;
      value[def] = 0;
      for (int n = op - 95; n--;)
        if (++pc < int(raw.size()) && raw[pc])
          value[def] = 1;
    }
    // A local ISZERO chain may cross the block boundary through its root.
    // Each result still owns its new direct definition.
    for (int j = 0; j < int(p.code.size()); ++j) {
      auto &b = p.code[j];
      auto collect = [&](int use, int expr) {
        int pc = use / 8, operand = use % 8;
        if (raw[pc] == 21)
          root[pc + 1] = {expr, true};
        if (pc == b.tail && (b.op == 86 || b.op == 87)) {
          if (operand == 0)
            target[j] = expr;
          else
            condition[j] = {expr, false};
        }
      };
      for (Key u : b.local)
        collect(high(u), low(u) + 1);
      for (auto u : b.uses)
        collect(u.site, -1 - u.slot);
    }
    for (size_t d = 1; d < root.size(); ++d) {
      auto &a = root[d];
      if (!a.source)
        a = {int(d), false};
      else if (a.source > 0) {
        auto v = root[a.source];
        a = {v.source, !v.neg};
      }
    }
    for (auto &a : condition)
      if (a.source > 0)
        a = root[a.source];
  }
};
struct Batch {
  unordered_set<Row, RowHash> seen;
  vector<Row> pending;
};
template <class Delivery> struct Solver {
  const Program &prog;
  const Tests &tests;
  Mode mode;
  Projection projection;
  int fold;
  bool observe;
  uint64_t bound, budget;
  uint64_t visited = 0, cost = 0, joins = 0, attempts = 0, widest = 0;
  Choices choices;
  vector<Batch> at;
  deque<int> ready;
  bool unresolved = false;
  Delivery delivery;
  set<Output> answers;
  Solver(const Program &prog, const Tests &t, Mode m, Projection projection,
         int fold, bool observe, uint64_t bound, uint64_t budget)
      : prog(prog), tests(t), mode(m), projection(projection), fold(fold),
        observe(observe), bound(bound), budget(budget), choices(t.value.size()),
        at(prog.code.size()) {}
  void charge(size_t n) {
    cost += n;
    if (cost > budget)
      throw work;
  }
  void enqueue(int q, Row row) {
    choices.normalize(row);
    auto &b = at[q];
    if (b.seen.count(row))
      return;
    if (b.pending.empty())
      ready.push_back(q);
    else if (fold) {
      // A failed union does not lose an arrival. Trying just the latest
      // pending row bounds the number of checks by the number of sends.
      size_t first = fold == 2 ? b.pending.size() - 1 : 0;
      for (size_t i = first; i < b.pending.size(); ++i) {
        auto &old = b.pending[i];
        if (old.size() != row.size())
          continue;
        ++attempts;
        charge(row.size() + 1);
        if (choices.join(old, row)) {
          ++joins;
          return;
        }
      }
    }
    b.pending.push_back(std::move(row));
  }
  // The temporary name for a new Boolean is disjoint from all entry
  // coordinates. Canonicalization at enqueue replaces it by a live anchor.
  Key truth(Atom a, const Row &r) {
    int x = a.source;
    Key v;
    if (x < 0)
      v = r[2 * (-1 - x) + 1];
    else if (tests.value[x] >= 0)
      v = tests.value[x];
    else if (mode == literal)
      v = 2;
    else
      v = choices.conditional(2048 + x, 0, 1);
    if (!a.neg)
      return v;
    if (!varied(v))
      return v == 2 ? v : 1 - v;
    auto [l, h] = choices.get(v);
    return choices.conditional(anchor(v), l == 2 ? l : 1 - l,
                               h == 2 ? h : 1 - h);
  }
  Key word(Expr e, const Row &r) {
    if (e.label >= 0)
      return key(e.label, e.def);
    Key v = r[2 * (-1 - e.label)];
    if (e.def < 0)
      return v;
    if (!varied(v))
      return key(high(v), e.def);
    auto [l, h] = choices.get(v);
    return choices.conditional(anchor(v), key(high(l), e.def),
                               key(high(h), e.def));
  }
  Row transfer(const Block &b, const Row &in) {
    Row r;
    r.reserve(int(in.size()) + 2 * b.delta);
    for (auto e : b.prefix) {
      r.push_back(word(e, in));
      auto a = e.def > 0 && mode == signed_copy ? tests.root[e.def]
                                                : Atom{e.def, false};
      r.push_back(truth(a, in));
    }
    r.insert(r.end(), in.begin() + 2 * b.need, in.end());
    return r;
  }
  template <class F> void each(Key k, F f) const {
    if (!varied(k))
      f(k);
    else {
      auto [a, b] = choices.get(k);
      f(a);
      f(b);
    }
  }
  void deliver(const Block &b, int pc, Row out) {
    if (b.op == 87 || (projection != conditions && b.target < 0)) {
      // Falling off a final JUMPI is an implicit stop. Include its words
      // in the source projection without creating a physical target.
      delivery.add(b.tail, pc < 0 ? -1 : prog.code[pc].pc, out, projection,
                   [&](Key x, auto f) { each(x, f); });
    }
    if (pc >= 0)
      enqueue(pc, std::move(out));
  }
  // Evaluate an edge predicate before renaming the row. Both the chosen
  // destination and all carried copies must agree with the branch decision.
  bool restrict_arm(Key test, bool taken, Row &out, Key &target) {
    if (!varied(test))
      return test == 2 || test == Key(taken);
    auto [l, h] = choices.get(test);
    bool a = l == 2 || l == Key(taken), b = h == 2 || h == Key(taken);
    if (a == b)
      return a;
    int p = anchor(test);
    choices.bind(out, p, b);
    if (varied(target) && anchor(target) == p) {
      auto [x, y] = choices.get(target);
      target = b ? y : x;
    }
    return true;
  }
  void route(const Block &b, Key w, Row row) {
    int k = high(w);
    if (!k) {
      unresolved = true;
      return;
    }
    if (observe)
      answers.insert({1, b.tail, prog.code[k - 1].pc, low(w) - 1});
    deliver(b, k - 1, std::move(row));
  }
  void step(int pc, const Row &in) {
    const auto &b = prog.code[pc];
    if (b.unsupported)
      throw opcode;
    int h = int(in.size() / 2);
    if (h < b.need || h + b.peak > 1024)
      throw height;
    if (++visited > bound)
      throw states;
    charge(in.size() + 2 * b.prefix.size() + b.uses.size() + 1);
    widest = max<uint64_t>(widest, choices.rank(in));
    if (observe) {
      for (auto x : b.local)
        answers.insert({2, high(x) / 8, high(x) % 8, low(x)});
      for (auto u : b.uses)
        each(in[2 * u.slot], [&](Key w) {
          answers.insert({2, u.site / 8, u.site % 8, low(w) - 1});
        });
    }
    if (b.op != 87 && b.op != 86) {
      if (b.next >= 0)
        enqueue(b.next, transfer(b, in));
      return;
    }
    auto out = transfer(b, in);
    Key dest = word({b.target, tests.target[pc]}, in);
    if (b.op == 87) {
      Key test = truth(tests.condition[pc], in);
      Row fall = out;
      Key unused = 0;
      if (restrict_arm(test, false, fall, unused))
        deliver(b, b.next, std::move(fall));
      if (!restrict_arm(test, true, out, dest))
        return;
    }
    if (!varied(dest)) {
      route(b, dest, std::move(out));
      return;
    }
    auto [a, z] = choices.get(dest);
    if (high(a) == high(z)) {
      if (observe && high(z))
        answers.insert({1, b.tail, prog.code[high(z) - 1].pc, low(z) - 1});
      route(b, a, std::move(out));
      return;
    }
    Row first = out;
    choices.bind(first, anchor(dest), false);
    choices.bind(out, anchor(dest), true);
    route(b, a, std::move(first));
    route(b, z, std::move(out));
  }
  Status solve() {
    enqueue(0, {});
    try {
      while (!ready.empty()) {
        int pc = ready.front();
        ready.pop_front();
        auto &b = at[pc];
        vector<Row> batch;
        batch.swap(b.pending);
        for (auto &row : batch) {
          auto [it, fresh] = b.seen.insert(std::move(row));
          if (fresh)
            step(pc, *it);
        }
      }
      if (unresolved)
        return partial;
      delivery.finish([&](size_t n) { charge(n); }, answers);
      return closed;
    } catch (Status reason) {
      return reason;
    }
  }
};
// Each dynamically loaded solver has its own opcode arrays. Keep the
// once flag local to its library even when both backends are loaded.
static void initialize(const int *arity) {
  static once_flag initialized;
  call_once(initialized, [&]() {
    for (int i = 0; i < 256; ++i) {
      flow::pops[i] = arity[2 * i];
      flow::pushes[i] = arity[2 * i + 1];
    }
  });
}

} // namespace binary
