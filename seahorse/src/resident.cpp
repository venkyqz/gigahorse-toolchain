// Compile exactly the same generated SHRNKR matrix engine as a resident host.
// A new Souffle data base is constructed for each timed invocation.
#define __EMBEDDED_SOUFFLE__
#include "solver.cpp"
extern "C" int sea_run_resident(const char *input, const char *output) {
  try {
    auto program = std::make_unique<souffle::Sf_solver>();
    program->setNumThreads(1);
    program->runAll(input, output);
    return 0;
  } catch (const std::exception &e) {
    std::fprintf(stderr, "native lifting failed %s\n", e.what());
    return 1;
  }
}
