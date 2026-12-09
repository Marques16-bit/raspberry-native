// SPDX-License-Identifier: GPL-3.0-or-later
//
// oracle: runs short sequences of AArch64 instructions through the real Dynarmic A64 JIT (the one
// that ships in Eden) and prints the machine state afterwards. It is the independent judge of
// raspberry/a64.py: nothing in here interprets an instruction, it only sets state, runs, reads back.
//
// stdin, one case per line (all numbers hex without 0x):
//   id pc mseed nzcv sp n w0..w(n-1) x0..x30
// stdout, the same line followed by
//   | status pcout nzcv sp x0..x30 nchanged off:byte ...
// status is ok (stopped on the BRK after the sequence), exc<N> (Dynarmic raised exception N, e.g.
// an unallocated encoding), or oob (touched memory outside the data window).
//
// Guest memory is one flat 1 MiB buffer: code window 0x40000..0x4FFFF (filled with BRK #0, so
// whatever pc a branch reaches halts there), data window 0x80000..0x80FFF (4 KiB of bytes derived
// from mseed with xorshift32, identical to the generator in tests/test_a64_golden.py).
#include <array>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <optional>
#include <sstream>
#include <string>
#include <vector>

#include "dynarmic/interface/A64/a64.h"
#include "dynarmic/interface/A64/config.h"
#include "dynarmic/interface/exclusive_monitor.h"

using namespace Dynarmic;

namespace {

constexpr std::uint32_t BRK0 = 0xD4200000;
constexpr std::uint64_t CODE_LO = 0x40000, CODE_HI = 0x50000;
constexpr std::uint64_t DATA_LO = 0x80000, DATA_SIZE = 0x1000;
constexpr std::uint64_t MEM_SIZE = 0x100000;

struct Env final : A64::UserCallbacks {
    std::vector<std::uint8_t> mem = std::vector<std::uint8_t>(MEM_SIZE);
    A64::Jit* jit = nullptr;
    std::uint64_t ticks = 100000;
    bool got_exception = false;
    A64::Exception exc{};
    std::uint64_t exc_pc = ~0ull;
    int oob = 0;

    template <typename T> T rd(A64::VAddr a) {
        T v{};
        if (a + sizeof(T) > mem.size()) { ++oob; return v; }
        std::memcpy(&v, &mem[a], sizeof(T));
        if (a < DATA_LO || a + sizeof(T) > DATA_LO + DATA_SIZE) ++oob;
        return v;
    }
    template <typename T> void wr(A64::VAddr a, T v) {
        if (a + sizeof(T) > mem.size() || a < DATA_LO || a + sizeof(T) > DATA_LO + DATA_SIZE) { ++oob; return; }
        std::memcpy(&mem[a], &v, sizeof(T));
    }
    template <typename T> bool wrx(A64::VAddr a, T v, T expected) {
        if (a < DATA_LO || a + sizeof(T) > DATA_LO + DATA_SIZE) { ++oob; return false; }
        T cur;
        std::memcpy(&cur, &mem[a], sizeof(T));
        if (cur != expected) return false;
        std::memcpy(&mem[a], &v, sizeof(T));
        return true;
    }

    std::optional<std::uint32_t> MemoryReadCode(A64::VAddr a) override {
        if (a < CODE_LO || a + 4 > CODE_HI) return std::nullopt;
        std::uint32_t v;
        std::memcpy(&v, &mem[a], 4);
        return v;
    }
    std::uint8_t MemoryRead8(A64::VAddr a) override { return rd<std::uint8_t>(a); }
    std::uint16_t MemoryRead16(A64::VAddr a) override { return rd<std::uint16_t>(a); }
    std::uint32_t MemoryRead32(A64::VAddr a) override { return rd<std::uint32_t>(a); }
    std::uint64_t MemoryRead64(A64::VAddr a) override { return rd<std::uint64_t>(a); }
    A64::Vector MemoryRead128(A64::VAddr a) override { return {rd<std::uint64_t>(a), rd<std::uint64_t>(a + 8)}; }
    void MemoryWrite8(A64::VAddr a, std::uint8_t v) override { wr(a, v); }
    void MemoryWrite16(A64::VAddr a, std::uint16_t v) override { wr(a, v); }
    void MemoryWrite32(A64::VAddr a, std::uint32_t v) override { wr(a, v); }
    void MemoryWrite64(A64::VAddr a, std::uint64_t v) override { wr(a, v); }
    void MemoryWrite128(A64::VAddr a, A64::Vector v) override { wr(a, v[0]); wr(a + 8, v[1]); }
    bool MemoryWriteExclusive8(A64::VAddr a, std::uint8_t v, std::uint8_t e) override { return wrx(a, v, e); }
    bool MemoryWriteExclusive16(A64::VAddr a, std::uint16_t v, std::uint16_t e) override { return wrx(a, v, e); }
    bool MemoryWriteExclusive32(A64::VAddr a, std::uint32_t v, std::uint32_t e) override { return wrx(a, v, e); }
    bool MemoryWriteExclusive64(A64::VAddr a, std::uint64_t v, std::uint64_t e) override { return wrx(a, v, e); }

    // DC ZVA: Dynarmic only reports it; zeroing the 64-byte block (DCZID_EL0 = 4) is the host's job, as in Eden.
    // The expected value of this one instruction therefore comes from this callback, which follows the Arm ARM.
    void DataCacheOperationRaised(A64::DataCacheOperation op, A64::VAddr value) override {
        if (op != A64::DataCacheOperation::ZeroByVA) return;
        const std::uint64_t a = value & ~std::uint64_t(63);
        for (std::uint64_t i = 0; i < 64; i += 8) wr<std::uint64_t>(a + i, 0);
    }
    void CallSVC(std::uint32_t) override { jit->HaltExecution(); }
    void ExceptionRaised(A64::VAddr pc, A64::Exception e) override {
        got_exception = true;
        exc = e;
        exc_pc = pc;
        jit->HaltExecution();
    }
    void AddTicks(std::uint64_t t) override { ticks = (t >= ticks) ? 0 : ticks - t; }
    std::uint64_t GetTicksRemaining() override { return ticks; }
    std::uint64_t GetCNTPCT() override { return 0; }
};

std::uint32_t xorshift32(std::uint32_t& s) {
    s ^= s << 13;
    s ^= s >> 17;
    s ^= s << 5;
    return s;
}

void fill_data(std::uint8_t* p, std::uint32_t seed) {
    std::uint32_t s = seed ? seed : 0x9E3779B9u;
    for (std::uint64_t i = 0; i < DATA_SIZE; ++i) p[i] = std::uint8_t(xorshift32(s) >> 11);
}

}  // namespace

int main() {
    Env env;
    A64::UserConfig conf;
    conf.callbacks = &env;
    static std::uint64_t tpidr = 0, tpidrro = 0;
    static ExclusiveMonitor monitor(1);
    conf.global_monitor = &monitor;
    conf.tpidr_el0 = &tpidr;
    conf.tpidrro_el0 = &tpidrro;
    conf.cntfrq_el0 = 19200000;
    conf.dczid_el0 = 4;
    conf.hook_data_cache_operations = true;
    conf.code_cache_size = 32 * 1024 * 1024;
    A64::Jit jit{conf};
    env.jit = &jit;

    std::string line;
    std::vector<std::uint8_t> orig(DATA_SIZE);
    while (std::getline(std::cin, line)) {
        if (line.empty()) continue;
        std::istringstream in(line);
        std::string id;
        std::uint64_t pc, sp;
        std::uint32_t mseed, nzcv, n;
        in >> id >> std::hex >> pc >> mseed >> nzcv >> sp >> n;
        std::vector<std::uint32_t> words(n);
        for (auto& w : words) in >> w;
        std::array<std::uint64_t, 31> x{};
        for (auto& r : x) in >> r;
        if (!in) { std::printf("%s | badline\n", id.c_str()); continue; }

        for (std::uint64_t a = CODE_LO; a < CODE_HI; a += 4) std::memcpy(&env.mem[a], &BRK0, 4);
        for (std::uint32_t i = 0; i < n; ++i) std::memcpy(&env.mem[pc + 4 * i], &words[i], 4);
        fill_data(&env.mem[DATA_LO], mseed);
        std::memcpy(orig.data(), &env.mem[DATA_LO], DATA_SIZE);

        jit.Reset();
        jit.ClearCache();
        jit.ClearExclusiveState();
        monitor.Clear();
        for (int i = 0; i < 31; ++i) jit.SetRegister(i, x[i]);
        jit.SetSP(sp);
        jit.SetPC(pc);
        jit.SetPstate(nzcv);
        jit.SetFpcr(0);
        jit.SetFpsr(0);
        tpidr = 0;
        env.ticks = 100000;
        env.got_exception = false;
        env.oob = 0;
        jit.Run();

        std::string status;
        if (env.oob) status = "oob";
        else if (env.got_exception && env.exc == A64::Exception::Breakpoint) status = "ok";
        else status = "exc" + std::to_string(env.got_exception ? int(env.exc) : 99);

        std::printf("%s | %s %llx %x %llx", id.c_str(), status.c_str(), (unsigned long long)env.exc_pc,
                    jit.GetPstate() & 0xF0000000u, (unsigned long long)jit.GetSP());
        const auto regs = jit.GetRegisters();
        for (int i = 0; i < 31; ++i) std::printf(" %llx", (unsigned long long)regs[i]);
        std::vector<std::pair<unsigned, unsigned>> diff;
        for (unsigned i = 0; i < DATA_SIZE; ++i)
            if (env.mem[DATA_LO + i] != orig[i]) diff.push_back({i, env.mem[DATA_LO + i]});
        std::printf(" %zx", diff.size());
        for (auto& d : diff) std::printf(" %x:%02x", d.first, d.second);
        std::printf("\n");
    }
    return 0;
}
