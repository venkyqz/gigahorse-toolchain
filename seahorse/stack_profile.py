"""Exclusive CPU times for generated, single-threaded Souffle solvers.

IO measured inside a stratum is subtracted from that stratum. The peak
observed at a boundary is cumulative and is not an allocation count.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

HEAD = r"""
#include <ctime>
#include <cstdio>
#include <cstdint>
#include <sys/resource.h>
namespace shstats {
struct Row { const char* tag; uint64_t cpu; long high; };
struct Report {
  Row rows[4096];
  unsigned n=0;
  uint64_t input=0,output=0;
  ~Report(){
    auto f=std::fopen("strata.tsv","w");
    if(!f)return;
    for(unsigned i=0;i<n;++i)std::fprintf(f,"%s\t%llu\t%ld\n",rows[i].tag,(unsigned long long)rows[i].cpu,rows[i].high);
    std::fprintf(f,".reader\t%llu\t0\n.writer\t%llu\t0\n",(unsigned long long)input,(unsigned long long)output);
    std::fclose(f);
  }
};
static Report report;
static __attribute__((noinline)) uint64_t tick(){
  struct timespec t{}; clock_gettime(CLOCK_PROCESS_CPUTIME_ID,&t);
  return 1000000000ULL*t.tv_sec+t.tv_nsec;
}
static __attribute__((noinline)) void record(const char* tag,uint64_t start,uint64_t prior){
  const uint64_t elapsed=tick()-start;
  const uint64_t io=report.input+report.output-prior;
  struct rusage ru{}; getrusage(RUSAGE_SELF,&ru);
  if(report.n>=4096||io>elapsed)std::abort();
  report.rows[report.n++]={tag,elapsed-io,ru.ru_maxrss};
}
}
"""
HEAD = "#include <cstdlib>\n" + HEAD


def rewrite(program):
    def timed_io(m):
        kind = "input" if m[2] == "Reader" else "output"
        return (
            "{ auto _t_ = shstats::tick(); "
            + m[1]
            + " shstats::report."
            + kind
            + " += shstats::tick()-_t_; }"
        )

    text, ios = re.subn(
        r"(?m)^(IOSystem::getInstance\(\)\.get(Reader|Writer)\(.*->(?:read|write)All\(.*;)$",
        timed_io,
        program,
    )
    assert ios > 100

    def timed(m):
        return (
            "{ auto _prior_=shstats::report.input+shstats::report.output; auto _start_=shstats::tick(); "
            + m[0]
            + ' shstats::record("'
            + m[1]
            + '",_start_,_prior_); }'
        )

    text, n = re.subn(r"(?m)^stratum_(\w+?)_[0-9a-f]{16}\.run\(args, ret\);", timed, text)
    assert n > 900
    return HEAD + text, n, ios


def locate(tag, boundary):
    if tag in (".reader", ".writer"):
        return "input_io" if tag == ".reader" else "output_io"
    if tag in ("BenchJump", "BenchSize", "ExitPair"):
        return "observers"
    if tag.startswith("Analytics_"):
        return "analytics"
    if tag.startswith("firstFunctional_"):
        return "functional"
    if tag in ("global_AuxBlockOutputContentsJumpTarget", "global_BlockEdge"):
        return "main_global"
    if tag in ("incompleteGlobal_AuxBlockOutputContentsJumpTarget", "incompleteGlobal_BlockEdge"):
        return "pre_global"
    if tag in (
        "blockCloner_analysis_AuxBlockOutputContentsJumpTarget",
        "blockCloner_analysis_BlockEdge",
    ):
        return "cloner_global"
    if tag.endswith(("_BeforeLocalStackContents", "_SHIn")):
        return "local_step"
    if tag.endswith(
        (
            "_SHKind",
            "_SHDef",
            "_SHExtra",
            "_SHAction",
            "_SHOut",
            "_SHReadSpan",
            "_SHTail",
            "_SHCopy",
            "_SHWrite",
            "_SHShift",
            "_SHResult",
            "_SHUnknown",
            "_LocalStackContents",
            "_BlockOutLocalStackContents",
            "_BeforeSwapLocalStackContents",
            "_NextStmtInBlock",
        )
    ):
        return "local_projection"
    if tag.endswith(
        ("_StatementPopDelta", "_StatementStackDelta", "_BlockPopDelta", "_BlockStackDelta")
    ):
        return "watermark"
    if tag.startswith("TAC_") or tag in (
        "PHILocation",
        "FormalArgs",
        "ActualReturnArgs",
        "PolymorphicStackIndex",
        "FunctionalBlock_Uses_Local",
    ):
        return "tac"
    if tag.startswith(("global_", "incompleteGlobal_")):
        return "global_misc"
    if tag.startswith("factReader_"):
        return "input_decode"
    if tag.startswith(
        (
            "blockCloner_",
            "revertCloner_",
            "clonerHelperInsertor_",
            "beforeClonerLocal_",
            "preTrans_",
            "postTrans_",
            "insertor_",
        )
    ):
        return "transforms"
    return "other_" + boundary


def classify(r):
    ns = Counter()
    hw = Counter()
    total = Counter()
    peak_by_tag = Counter()
    previous = 0
    boundary = "front"
    for tag, elapsed, mem in r:
        cat = locate(tag, boundary)
        ns[cat] += elapsed
        total[tag] += elapsed
        if mem:
            high = max(0, mem - previous)
            peak_by_tag[tag] += high
            hw[cat] += high
            previous = mem
        if cat == "main_global":
            boundary = "functions"
        if tag == "LocalBlockEdge":
            boundary = "lifting"
        if tag == "TAC_Use":
            boundary = "export"
    return ns, hw, total, peak_by_tag


def read_profile(file):
    rows = []
    for line in Path(file).read_text().splitlines():
        key, elapsed, high = line.split("\t")
        rows.append((key, int(elapsed), int(high)))
    if not rows or rows[-1][0] != ".writer":
        raise ValueError("incomplete timing output")
    grouped, high, by_name, _ = classify(rows)
    return {"cpu_ns": dict(grouped), "hwm_growth_kib": dict(high), "strata_ns": dict(by_name)}


def total(records):
    complete = [r for r in records if r.get("profile") and r["outcome"] == "ok"]
    if not complete:
        return None
    ns = Counter()
    for r in complete:
        ns.update(r["profile"]["cpu_ns"])
    cpu = sum(r["cpu"] for r in complete)
    host = sum(r["host_cpu"] for r in complete)
    seconds = {k: n / 1e9 for k, n in ns.items()}
    seconds["exporter"] = cpu - host
    seconds["process_other"] = host - sum(ns.values()) / 1e9
    return {
        "profiled": len(complete),
        "cpu": cpu,
        "seconds": seconds,
        "percent": {k: 100 * v / cpu for k, v in seconds.items()},
    }
