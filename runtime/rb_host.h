/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * rb_host.h - what the platform file (host_posix.c) offers to whoever starts the program: the PC's main() or the PS4 app.
 */
#ifndef RB_HOST_H
#define RB_HOST_H

#include <stddef.h>

/* Boots the translated program from the data directory and runs it to its end. Returns its status (0: normal end). */
int rb_host_run(const char *dir);

/* When set, everything the program writes (rb_log, debug strings) is also handed to this function. */
extern void (*rb_write_sink)(const char *s, size_t n);

#endif
