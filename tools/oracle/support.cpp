// SPDX-License-Identifier: GPL-3.0-or-later
// Link-time support for the Eden "common" symbols that Dynarmic references (assert / log sinks).
// This is NOT an emulation of anything: it only gives Dynarmic's LOG_*/ASSERT macros somewhere to go.
#include <cstdio>
#include <cstdlib>
#include <string>
#include <fmt/format.h>
#include "common/logging.h"

void AssertFailSoftImpl() {
    std::fprintf(stderr, "[dynarmic ASSERT FAILED (soft)]\n");
}
[[noreturn]] void AssertFatalImpl() {
    std::fprintf(stderr, "[dynarmic UNREACHABLE]\n");
    std::abort();
}

namespace Common::Log {
void FmtLogMessageImpl(Class, Level level, const char* filename, unsigned int line_num,
                       const char* function, fmt::string_view format, const fmt::format_args& args) {
    static const bool verbose = std::getenv("DYNRUN_LOG") != nullptr;
    if (!verbose && level < Level::Warning) return;
    std::string msg = fmt::vformat(format, args);
    std::fprintf(stderr, "[dynarmic log lvl=%d] %s:%u %s: %s\n", int(level), filename, line_num, function, msg.c_str());
}
} // namespace Common::Log
