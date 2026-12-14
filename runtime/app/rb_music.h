/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * rb_music.h - the menu's music and sounds, made in code: nothing is recorded, nothing is sampled, no file is read.
 *
 * rb_music_render() fills a buffer with 16-bit stereo; the PS4 side calls it from the audio thread and the PC test
 * calls it to write a WAV file. The tune is original (a slow loop of 16 bars with soft chords, a plucked line, a bass
 * and light percussion). It is played note by note from tables, so it never ends and never loops audibly.
 */
#ifndef RB_MUSIC_H
#define RB_MUSIC_H

#include <stdint.h>

typedef struct RbMusic RbMusic;

enum { RB_SFX_MOVE, RB_SFX_SELECT, RB_SFX_BACK, RB_SFX_ON, RB_SFX_OFF, RB_SFX_RUN, RB_SFX_DONE, RB_SFX_ERROR, RB_SFX_START, RB_SFX_COUNT };

RbMusic *rb_music_create(int rate);
void rb_music_destroy(RbMusic *m);
/* may be called from any thread; volume is 0..10 */
void rb_music_config(RbMusic *m, int music_on, int effects_on, int volume);
void rb_music_sfx(RbMusic *m, int id);
void rb_music_render(RbMusic *m, int16_t *out, int frames);
/* how loud each part is right now, 0..1, for the little bars on the screen */
void rb_music_levels(const RbMusic *m, float out[8]);
/* the length of the whole tune in frames (16 bars) */
int rb_music_loop_frames(const RbMusic *m);

#endif
