/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * rb_ui.h - the PS4 app's screens: the menu, its pages, the settings. Pure drawing and state: the console is reached
 * only through RbInfo (what the platform tells the screen) and the events this file hands back (what the screen asks the
 * platform to do). The PC test drives it with made-up input and saves the frames as pictures.
 */
#ifndef RB_UI_H
#define RB_UI_H

#include <stdint.h>
#include "rb_gfx.h"

#define RB_OUT_LINES 8
#define RB_LOG_LINES 64
#define RB_LINE_LEN 160

/* pad buttons, as the console reports them */
#define RB_PAD_L3 0x0002u
#define RB_PAD_R3 0x0004u
#define RB_PAD_OPTIONS 0x0008u
#define RB_PAD_UP 0x0010u
#define RB_PAD_RIGHT 0x0020u
#define RB_PAD_DOWN 0x0040u
#define RB_PAD_LEFT 0x0080u
#define RB_PAD_L2 0x0100u
#define RB_PAD_R2 0x0200u
#define RB_PAD_L1 0x0400u
#define RB_PAD_R1 0x0800u
#define RB_PAD_TRIANGLE 0x1000u
#define RB_PAD_CIRCLE 0x2000u
#define RB_PAD_CROSS 0x4000u
#define RB_PAD_SQUARE 0x8000u

enum { RB_LANG_PT, RB_LANG_EN };
enum { RB_PROG_IDLE, RB_PROG_RUNNING, RB_PROG_DONE, RB_PROG_FAILED };
enum { RB_AUDIO_OFF, RB_AUDIO_OK, RB_AUDIO_SKIPPED, RB_AUDIO_FAILED };
enum { RB_KIND_SELFTEST, RB_KIND_GAME };

typedef struct RbSettings {
    int music;     /* 0/1 */
    int volume;    /* 0..10 */
    int effects;   /* 0/1 */
    int particles; /* 0/1 */
    int lang;      /* RB_LANG_* */
} RbSettings;

/* what the platform tells the screen; filled in again before every frame */
typedef struct RbInfo {
    char title[96];     /* the package's name: "RaspBerry" for the self-test, the game's name for a game */
    char title_id[24];
    char version[24];
    int kind;           /* RB_KIND_* */
    int prog_state;     /* RB_PROG_* */
    int prog_status;
    int prog_ms;
    char out[RB_OUT_LINES][RB_LINE_LEN]; /* the last lines the translated program wrote, oldest first */
    int out_n;
    char log[RB_LOG_LINES][RB_LINE_LEN]; /* the last lines of the app's own log, oldest first */
    int log_n;
    int mem_mib;        /* direct memory the console reports */
    int pads;           /* controllers connected */
    int audio_state;    /* RB_AUDIO_* */
    int video_w, video_h;
    float fps, frame_ms;
    int uptime_s;
    char data_dir[64];
    char last_start[120]; /* how the previous start ended */
    float levels[8];      /* the music's parts, 0..1 */
} RbInfo;

enum { RB_EV_NONE, RB_EV_SOUND, RB_EV_RUN, RB_EV_SETTINGS };
typedef struct RbEvent {
    int type, arg;
} RbEvent;

typedef struct RbUi RbUi;

/* the canvas size is fixed at creation; the background is drawn once here */
RbUi *rb_ui_create(int w, int h);
void rb_ui_destroy(RbUi *ui);
RbSettings *rb_ui_settings(RbUi *ui);
/* buttons: the bits held now; lx, ly: the left stick, 0..255 with 128 at rest; dt in seconds */
void rb_ui_update(RbUi *ui, const RbInfo *info, uint32_t buttons, int lx, int ly, float dt);
void rb_ui_draw(RbUi *ui, RbCanvas *cv);
/* 1 and fills *ev when there is an event waiting */
int rb_ui_event(RbUi *ui, RbEvent *ev);
void rb_ui_toast(RbUi *ui, const char *text);

/* settings as text lines ("music=1"), for the file the platform keeps */
void rb_settings_defaults(RbSettings *s);
void rb_settings_parse(RbSettings *s, const char *text);
int rb_settings_format(const RbSettings *s, char *out, int outsize);

/* the screen the menu is on, for tests and for the log */
int rb_ui_page(const RbUi *ui);
int rb_ui_focus(const RbUi *ui);

#endif
