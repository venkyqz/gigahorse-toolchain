// A restricted ablation of the entry-relative stack domain. Keep an effect only
// if some *single returning walk* visits the same indirect jump with two labels.
// Only the runtime bytecode is available to the interpreter.
#include "region.hpp"
#include <mutex>
namespace {
struct Node {
  State state;
  vector<int> succ, pred;
  int dest=0;
  bool returns=false;
};

bool multivisit(const Program &p, int entry, int need, int nret, int &budget) {
  vector<Node> graph;
  unordered_map<State,int,Hash> ids;
  auto add=[&](State s) {
    auto [it,isnew]=ids.emplace(s,int(graph.size()));
    if(isnew)graph.push_back({std::move(s),{},{},0,false});
    return it->second;
  };
  vector<int> seed;
  for(int i=1;i<=need;i++)seed.push_back(-i);
  add({entry,seed});
  deque<int> pending;
  map<int,vector<int>> sources;
  for(int i=0;i<int(graph.size());i++) {
    if(--budget<0||i>=4000)return false;
    auto [b,stack]=graph[i].state;
    const auto &op=p.code[b];
    if(op.unsupported||op.need>int(stack.size()))return false;
    if(op.op==0||op.op==243||op.op>=253)continue;
    vector<int> post;
    for(auto v:op.prefix){
      int word=v.label<0?stack[-v.label-1]:v.label;
      if(v.def>=0&&word<0)word=0;
      post.push_back(word);
    }
    post.insert(post.end(),stack.begin()+op.need,stack.end());
    auto edge=[&](int j){
      int dst=add({j,post});
      graph[i].succ.push_back(dst);
      graph[dst].pred.push_back(i);
    };
    if(op.next>=0)edge(op.next);
    if(op.op!=86&&op.op!=87)continue;
    int target=op.target<0?stack[-op.target-1]:op.target;
    if(target>0) {
      edge(target-1);
      if(op.target<0&&op.op==86) {
        graph[i].dest=target;
        sources[b].push_back(i);
      }
      continue;
    }
    if(target!=-need||op.op!=86||int(post.size())!=nret||
       find(post.begin(),post.end(),target)!=post.end())return false;
    // Check the terminal consumes the incoming definition, not a recomputation.
    if(none_of(op.uses.begin(),op.uses.end(),[&](auto u){return u.site==site(op.tail,0)&&u.slot==-op.target-1;}))return false;
    graph[i].returns=true;
    pending.push_back(i);
  }
  while(!pending.empty()) {
    int v=pending.front(); pending.pop_front();
    for(int u:graph[v].pred)if(!graph[u].returns){
      graph[u].returns=true;pending.push_back(u);
    }
  }
  vector<int> seen(graph.size(),-1);
  for(auto &[b,nodes]:sources) {
    if(nodes.size()<2)continue;
    for(int root:nodes) {
      if(!graph[root].returns)continue;
      pending.push_back(root);
      seen[root]=root;
      while(!pending.empty()){
        if(--budget<0)return false;
        int v=pending.front();pending.pop_front();
        if(graph[v].state.b==b&&graph[v].dest!=graph[root].dest)return true;
        for(int w:graph[v].succ)if(graph[w].returns&&seen[w]!=root) {
          seen[w]=root;pending.push_back(w);
        }
      }
    }
  }
  return false;
}
}
extern "C" int reentry(const unsigned char *bytes,size_t n,const char *table,const char *dest,int *counts) noexcept {
  try {
    if(!n||n>1000000)return 2;
    static once_flag flag;
    call_once(flag,[&]{
      ifstream ar(table);
      for(int i=0;i<256;i++)if(!(ar>>pops[i]>>pushes[i]))throw runtime_error("arity");
    });
    const vector<unsigned char> raw(bytes,bytes+n);
    const Program p(raw);
    istringstream cuts;
    ostringstream out;
    auto [all,states]=summarize(p,raw,cuts,out);
    istringstream frames(out.str());
    ofstream selected(dest);
    int budget=200000,count=0;
    string line;
    map<int,bool> keep;
    while(getline(frames,line)){
      int entry,exitpc,a,r;
      if(!(istringstream(line)>>hex>>entry>>exitpc>>dec>>a>>r))return 3;
      auto [it,fresh]=keep.emplace(entry,false);
      if(fresh&&budget>0){
        auto b=lower_bound(p.code.begin(),p.code.end(),entry,[](const du::Block& x,int pos){return x.pc<pos;});
        if(b==p.code.end()||b->pc!=entry)return 4;
        it->second=multivisit(p,int(b-p.code.begin()),a,r,budget);
      }
      if(it->second){selected<<line<<"\n";++count;}
    }
    selected.close();
    counts[0]=all;counts[1]=states;counts[2]=count;counts[3]=200000-budget;
    return selected?0:5;
  }catch(...){return 6;}
}
