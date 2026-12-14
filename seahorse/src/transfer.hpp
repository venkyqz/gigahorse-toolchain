#pragma once
#include "bytecode.hpp"
#include <chrono>
#include <map>
#include <set>
#include <stdexcept>
#include <tuple>
namespace du {
using namespace flow;
using Facts = vector<Key>;
// Position 0 is the top. Each result is fresh at PC+1 or a negative input
// selector. Low-bit masks can preserve a numeric label but never a definition.
struct Expr {
  int label, def;
};
struct Operand {
  int slot, site;
};
struct Block {
  int pc = 0, tail = 0, op = 0, need = 0, peak = 0, delta = 0, next = -1;
  int target = 0;
  bool unsupported = false;
  vector<Expr> prefix;
  vector<Operand> uses;
  vector<Mask> copies;
  Facts local;
  int linear() const {
    if (unsupported || op == 0x57)
      return -1;
    if (op == 0x56)
      return target > 0 ? target - 1 : -1;
    return next;
  }
  Mask image(int i) const { return i < need ? copies[i] : bit(i + delta); }
  int source(int i) const {
    return i < int(prefix.size()) ? prefix[i].def : -(i - delta) - 1;
  }
};
inline int site(int pc, int i) { return pc * 8 + i; }
struct Program {
  vector<Block> code;
  explicit Program(const vector<unsigned char> &raw) {
    int n = int(raw.size());
    vector<int> label(n), starts{0};
    bool split = false;
    for (int p = 0; p < n;) {
      int op = raw[p];
      if (p && (op == 91 || split))
        starts.push_back(p);
      if (op == 91)
        label[p] = int(starts.size());
      split = op == 86 || op == 87 || op == 0 || op == 243 || op >= 253 ||
              pops[op] < 0;
      p += 1 + (op >= 96 && op <= 127 ? op - 95 : 0);
    }
    code.resize(starts.size());
    starts.push_back(n);
    vector<Expr> stack;
    for (int j = 0; j < int(code.size()); ++j) {
      auto &b = code[j];
      b.pc = starts[j];
      stack.clear();
      int need = 0;
      bool mask = false;
      auto take = [&]() {
        if (stack.empty()) {
          ++need;
          return Expr{-need, -need};
        }
        Expr r = stack.back();
        stack.pop_back();
        return r;
      };
      for (int pc = b.pc; pc < starts[j + 1]; pc++) {
        b.tail = pc;
        int o = raw[pc];
        b.op = o;
        bool preserve = o == 22 && mask;
        mask = false;
        if (pops[o] < 0) {
          b.unsupported = true;
          break;
        }
        if (o >= 95 && o <= 127) {
          int value = 0;
          for (int k = 0; k < o - 95; k++) {
            ++pc;
            if (value < n)
              value = value * 256 + (pc < n ? raw[pc] : 0);
          }
          mask = n <= 65536 && o >= 97 && pc < n && raw[pc - 1] == 255 &&
                 raw[pc] == 255;
          stack.push_back({value < n ? label[value] : 0, b.tail + 1});
        } else if (o >= 128 && o <= 159) {
          int d = o < 144 ? o - 127 : o - 142;
          int more = d - int(stack.size());
          if (more > 0) {
            stack.insert(stack.begin(), more, {0, 0});
            for (int i = more - 1; i >= 0; --i) {
              ++need;
              stack[i] = {-need, -need};
            }
          }
          size_t i = stack.size() - d;
          if (o < 144) {
            auto copy = stack[i];
            stack.push_back(copy);
          } else
            swap(stack.back(), stack[i]);
        } else {
          int value = 0;
          for (int i = 0; i < pops[o]; ++i) {
            Expr x = take();
            if (i == 0 && (o == 86 || o == 87))
              b.target = x.label;
            if (preserve && i == 1)
              value = x.label;
            if (x.def < 0)
              b.uses.push_back({-x.def - 1, site(pc, i)});
            else
              b.local.push_back(key(site(pc, i), x.def - 1));
          }
          for (int i = 0; i < pushes[o]; ++i)
            stack.push_back({value, pc + 1});
        }
        b.peak = max(b.peak, int(stack.size()) - need);
      }
      if (!b.unsupported && b.op != 0 && b.op != 86 && b.op != 243 &&
          b.op < 253 && starts[j + 1] < n)
        b.next = j + 1;
      b.need = need;
      b.delta = int(stack.size()) - need;
      b.prefix.assign(stack.rbegin(), stack.rend());
      if (need + b.peak <= H) {
        b.copies.resize(need);
        for (int i = 0; i < int(b.prefix.size()); ++i) {
          int v = b.prefix[i].def;
          if (v < 0)
            b.copies[-v - 1] |= bit(i);
        }
      }
    }
  }
};
} // namespace du
