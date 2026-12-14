/* SPDX-License-Identifier: GPL-3.0-or-later
 * The PS4 app's pure parts on a PC: the settings file, the text the screens draw, the menu's navigation and events.
 * Prints "ok" and returns 0 when everything holds. Built by tests/test_ps4_app.py. */
#include "rb_gfx.h"
#include "rb_ui.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int fails;
#define CHECK(c) do { if (!(c)) { fprintf(stderr, "line %d: %s\n", __LINE__, #c); fails++; } } while (0)

static RbInfo info;

/* one frame with the given buttons held; returns the events collected */
static int frame(RbUi *ui, uint32_t btn, RbEvent *evs, int max) {
    rb_ui_update(ui, &info, btn, 128, 128, 1.f / 30.f);
    int n = 0;
    RbEvent e;
    while (rb_ui_event(ui, &e)) if (n < max) evs[n++] = e;
    return n;
}
/* a press: held for a few frames, then let go for a few (the menu repeats while held, so it is short) */
static int press(RbUi *ui, uint32_t btn, RbEvent *evs, int max) {
    int n = frame(ui, btn, evs, max);
    for (int i = 0; i < 6; i++) n += frame(ui, 0, evs + (n < max ? n : max), max - (n < max ? n : max));
    return n;
}

int main(void) {
    /* ---- settings file */
    RbSettings s;
    rb_settings_defaults(&s);
    CHECK(s.music == 1 && s.effects == 1 && s.particles == 1);
    CHECK(s.volume >= 1 && s.volume <= 10);
    CHECK(s.lang == RB_LANG_PT);                       /* Portuguese by default; the setting changes it */

    char buf[128];
    s.music = 0; s.volume = 3; s.effects = 0; s.particles = 0; s.lang = RB_LANG_EN;
    int n = rb_settings_format(&s, buf, sizeof buf);
    CHECK(n > 0 && n < (int)sizeof buf);
    CHECK(!strcmp(buf, "music=0\nvolume=3\neffects=0\nparticles=0\nlang=en\n"));
    RbSettings t;
    rb_settings_defaults(&t);
    rb_settings_parse(&t, buf);
    CHECK(!memcmp(&s, &t, sizeof s));

    rb_settings_defaults(&t);
    rb_settings_parse(&t, "volume=99\nmusic=0\r\nlang=EN\r\nnothing\nunknown=5\n=\n");
    CHECK(t.volume == 10 && t.music == 0 && t.lang == RB_LANG_EN);
    rb_settings_defaults(&t);
    rb_settings_parse(&t, "volume=-4\neffects=7\n");
    CHECK(t.volume == 0 && t.effects == 1);
    rb_settings_defaults(&s);
    rb_settings_parse(&t, "");                          /* an empty or missing file changes nothing */
    rb_settings_parse(&t, NULL);
    CHECK(t.volume == 0 && t.effects == 1);
    {
        char longline[200];
        memset(longline, 'a', sizeof longline - 1);
        longline[sizeof longline - 1] = 0;
        rb_settings_defaults(&t);
        rb_settings_parse(&t, longline);                /* a line longer than the buffer is skipped, not overrun */
        rb_settings_defaults(&s);
        CHECK(!memcmp(&s, &t, sizeof s));
    }
    char tiny[8];
    n = rb_settings_format(&s, tiny, sizeof tiny);      /* snprintf: cut, terminated, and the full length is reported */
    CHECK(n > (int)sizeof tiny && tiny[sizeof tiny - 1] == 0);

    /* ---- text */
    CHECK(rb_text_width(RB_FACE_BODY, "") == 0);
    CHECK(rb_text_width(RB_FACE_BODY, "iiii") < rb_text_width(RB_FACE_BODY, "WWWW"));
    CHECK(rb_text_width(RB_FACE_BODY, "Música") > rb_text_width(RB_FACE_BODY, "M"));            /* accents are in the font */
    char fit[64];
    rb_text_fit(RB_FACE_BODY, "short", 400, fit, sizeof fit);
    CHECK(!strcmp(fit, "short"));
    rb_text_fit(RB_FACE_BODY, "A very long title that will never fit in a narrow place", 120, fit, sizeof fit);
    CHECK(strlen(fit) < sizeof fit && rb_text_width(RB_FACE_BODY, fit) <= 120);
    CHECK(strlen(fit) > 3 && !strcmp(fit + strlen(fit) - 3, "..."));
    rb_text_fit(RB_FACE_BODY, "x", 1, fit, sizeof fit);                                         /* nothing fits: still terminated */
    CHECK(strlen(fit) < sizeof fit);
    {   /* drawing text outside the canvas, and with a half-built UTF-8 string, must not write outside it */
        uint32_t px[16 * 16];
        RbCanvas c = {px, 16, 16};
        memset(px, 0, sizeof px);
        rb_text(&c, RB_FACE_BODY, -40, -10, "Hello \xc3", 0xFFFFFFFFu);
        rb_text(&c, RB_FACE_BODY, 10, 10, "Hello \xe2\x86", 0xFFFFFFFFu);
        rb_text(&c, RB_FACE_BODY, 1000, 1000, "Hello", 0xFFFFFFFFu);
    }

    /* ---- the menu */
    RbUi *ui = rb_ui_create(1920, 1080);
    CHECK(ui != NULL);
    if (!ui) return 1;
    memset(&info, 0, sizeof info);
    snprintf(info.title, sizeof info.title, "RaspBerry");
    info.kind = RB_KIND_SELFTEST;
    RbEvent ev[16];
    CHECK(rb_ui_page(ui) == 0);
    CHECK(rb_ui_settings(ui)->lang == RB_LANG_PT);

    /* during the intro (about half a second) nothing reacts: a press then is ignored, so nothing is run by accident */
    int ne = press(ui, RB_PAD_CROSS, ev, 16);
    int runs = 0, sounds = 0;
    for (int i = 0; i < ne; i++) runs += ev[i].type == RB_EV_RUN;
    CHECK(runs == 0);
    for (int i = 0; i < 40; i++) frame(ui, 0, ev, 16);              /* the intro is over */

    /* cross on the first page asks the platform to run the program, once per press */
    ne = press(ui, RB_PAD_CROSS, ev, 16);
    runs = 0;
    for (int i = 0; i < ne; i++) { runs += ev[i].type == RB_EV_RUN; sounds += ev[i].type == RB_EV_SOUND; }
    CHECK(runs == 1);
    CHECK(sounds >= 1);

    /* down moves to the next page (the list has the focus), and each page has a picture */
    int before = rb_ui_page(ui);
    press(ui, RB_PAD_DOWN, ev, 16);
    CHECK(rb_ui_page(ui) == before + 1);
    press(ui, RB_PAD_UP, ev, 16);
    CHECK(rb_ui_page(ui) == before);
    for (int i = 0; i < 4; i++) press(ui, RB_PAD_DOWN, ev, 16);   /* the five pages: Program, Settings, System, Log, About */
    CHECK(rb_ui_page(ui) == 4);
    press(ui, RB_PAD_DOWN, ev, 16);                               /* the list wraps round; it never runs off the end */
    CHECK(rb_ui_page(ui) == 0);
    press(ui, RB_PAD_UP, ev, 16);
    CHECK(rb_ui_page(ui) == 4);
    press(ui, RB_PAD_DOWN, ev, 16);
    CHECK(rb_ui_page(ui) == 0);

    /* the settings page: into it with cross, a toggle with cross, and an event so the platform can save */
    press(ui, RB_PAD_DOWN, ev, 16);                                    /* settings */
    press(ui, RB_PAD_CROSS, ev, 16);                                   /* into the page */
    CHECK(rb_ui_focus(ui) != 0);
    int music_before = rb_ui_settings(ui)->music;
    ne = press(ui, RB_PAD_CROSS, ev, 16);                              /* first row: music */
    int changed = 0;
    for (int i = 0; i < ne; i++) changed += ev[i].type == RB_EV_SETTINGS;
    CHECK(changed >= 1);
    CHECK(rb_ui_settings(ui)->music == !music_before);
    press(ui, RB_PAD_CIRCLE, ev, 16);                                  /* back to the list */
    CHECK(rb_ui_focus(ui) == 0);

    /* the square button toggles the music from anywhere */
    int m = rb_ui_settings(ui)->music;
    press(ui, RB_PAD_SQUARE, ev, 16);
    CHECK(rb_ui_settings(ui)->music == !m);

    /* L1/R1 switch pages */
    int p0 = rb_ui_page(ui);
    press(ui, RB_PAD_R1, ev, 16);
    CHECK(rb_ui_page(ui) != p0);
    press(ui, RB_PAD_L1, ev, 16);
    CHECK(rb_ui_page(ui) == p0);

    /* every page and both languages and both kinds draw without touching memory outside the canvas */
    uint32_t *px = (uint32_t *)malloc(1920u * 1080u * 4u + 4096u);
    if (px) {
        RbCanvas cv = {px, 1920, 1080};
        const uint32_t guard = 0xDEADBEEFu;
        for (int i = 0; i < 1024; i++) px[1920 * 1080 + i] = guard;
        for (int lang = 0; lang < 2; lang++) {
            rb_ui_settings(ui)->lang = lang;
            for (int kind = 0; kind < 2; kind++) {
                info.kind = kind;
                for (int page = 0; page < 5; page++) {
                    while (rb_ui_page(ui) < page) press(ui, RB_PAD_DOWN, ev, 16);
                    while (rb_ui_page(ui) > page) press(ui, RB_PAD_UP, ev, 16);
                    info.prog_state = page % 4;
                    info.out_n = RB_OUT_LINES;
                    for (int l = 0; l < RB_OUT_LINES; l++) memset(info.out[l], 'x', RB_LINE_LEN - 1);   /* full-width lines */
                    info.log_n = RB_LOG_LINES;
                    for (int l = 0; l < RB_LOG_LINES; l++) memset(info.log[l], 'W', RB_LINE_LEN - 1);
                    memset(info.title, 'M', sizeof info.title - 1);
                    memset(info.last_start, 'W', sizeof info.last_start - 1);
                    rb_ui_update(ui, &info, 0, 128, 128, 1.f / 30.f);
                    rb_ui_draw(ui, &cv);
                }
            }
        }
        int bad = 0;
        for (int i = 0; i < 1024; i++) bad += px[1920 * 1080 + i] != guard;
        CHECK(bad == 0);
        free(px);
    }
    rb_ui_destroy(ui);

    if (fails) return 1;
    puts("ok");
    return 0;
}
