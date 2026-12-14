/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * host_posix.c - the platform file of the runtime, on POSIX calls.
 *
 * PC (Linux), the way the tests run translated code:   game_host <data-dir>
 * PS4 (-DRB_PS4, built by ps4/build-elf.sh): this file has no main(). The app (runtime/app/rb_app.c) owns the program's
 * life, shows the menu and calls rb_host_run() when the player asks; the program's files are under /app0/assets/rb and
 * its text goes to the app's log through rb_write_sink. See docs/PS4.md for what has and has not run on a console.
 */
#define _GNU_SOURCE
#include "rb_runtime.h"
#include "rb_host.h"
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#ifndef MAP_NORESERVE
#define MAP_NORESERVE 0 /* FreeBSD and the PS4 libc: anonymous memory is committed as it is touched, or not at all */
#endif

void (*rb_write_sink)(const char *s, size_t n);

u8 *rb_plat_alloc(u64 size) {
    void *p = mmap(0, size, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE, -1, 0);
    return p == MAP_FAILED ? 0 : (u8 *)p;
}

long rb_plat_read_file(const char *dir, const char *name, u8 *dst, u64 max) {
    char path[1024];
    snprintf(path, sizeof path, "%s/%s", dir, name);
    int fd = open(path, O_RDONLY);
    if (fd < 0) return -1;
    u64 total = 0;
    while (total < max) {
        ssize_t n = read(fd, dst + total, (size_t)(max - total));
        if (n <= 0) break;
        total += (u64)n;
    }
    close(fd);
    return (long)total;
}

void rb_plat_write(const char *s, u64 n) {
    fwrite(s, 1, (size_t)n, stdout);
    fflush(stdout);
    if (rb_write_sink) rb_write_sink(s, (size_t)n);
}

u64 rb_plat_ticks(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (u64)ts.tv_sec * 19200000ull + (u64)ts.tv_nsec * 19200000ull / 1000000000ull;
}

static void on_fault(RbCpu *c, u64 addr, u32 size, int is_write) {
    rb_log("[raspberry] guest memory fault: %s of %u bytes at 0x%llx\n", is_write ? "write" : "read", size, (unsigned long long)addr);
    if (!c->halt) { c->halt = 1; c->status = 7; }
}

static u64 cntvct(RbCpu *c) { (void)c; return rb_plat_ticks(); }

int rb_host_run(const char *dir) {
    static const RbHost host = { on_fault, cntvct };
    RbCpu *c = (RbCpu *)calloc(1, sizeof(RbCpu));
    if (!c) return 70;
    c->host = &host;
    int status = rb_boot(c, dir);
    free(c);
    return status;
}

#ifndef RB_PS4
int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: %s <data-dir>\n", argv[0]);
        return 64;
    }
    return rb_host_run(argv[1]);
}
#endif
