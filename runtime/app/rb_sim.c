/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * rb_sim.c - the PS4 app's screens and music on a PC: no console, no window. It plays a made-up session (buttons pressed at
 * fixed times), saves frames as PPM files and the music as a WAV file. The tests run it; it is not part of any package.
 *
 *   rb_sim OUTDIR [pt|en] [game]
 */
#include "rb_music.h"
#include "rb_ui.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static void save_ppm(const char *dir, const char *name, const RbCanvas *c) {
    char path[512];
    snprintf(path, sizeof path, "%s/%s.ppm", dir, name);
    FILE *f = fopen(path, "wb");
    if (!f) return;
    fprintf(f, "P6\n%d %d\n255\n", c->w, c->h);
    for (int i = 0; i < c->w * c->h; i++) {
        uint32_t p = c->px[i];
        fputc((int)(p >> 16) & 255, f);
        fputc((int)(p >> 8) & 255, f);
        fputc((int)p & 255, f);
    }
    fclose(f);
}

static void le32(FILE *f, unsigned v) { fputc((int)(v & 255), f); fputc((int)((v >> 8) & 255), f); fputc((int)((v >> 16) & 255), f); fputc((int)((v >> 24) & 255), f); }
static void le16(FILE *f, unsigned v) { fputc((int)(v & 255), f); fputc((int)((v >> 8) & 255), f); }

typedef struct Press {
    float at, hold;
    uint32_t btn;
} Press;

typedef struct Shot {
    float at;
    const char *name;
} Shot;

int main(int argc, char **argv) {
    if (argc < 2) return 2;
    const char *dir = argv[1];
    int en = argc > 2 && !strcmp(argv[2], "en");
    int game = argc > 3 && !strcmp(argv[3], "game");

    RbUi *ui = rb_ui_create(1920, 1080);
    RbMusic *mus = rb_music_create(48000);
    RbCanvas cv = {(uint32_t *)malloc(1920u * 1080u * 4u), 1920, 1080};
    RbInfo *in = (RbInfo *)calloc(1, sizeof *in);
    if (!ui || !mus || !cv.px || !in) return 1;
    if (en) rb_ui_settings(ui)->lang = RB_LANG_EN;

    snprintf(in->title, sizeof in->title, "%s", game ? "A Very Long Game Title That Should Be Cut Short Because It Does Not Fit" : "RaspBerry");
    snprintf(in->title_id, sizeof in->title_id, "RASP00042");
    snprintf(in->version, sizeof in->version, "0.3.0");
    in->kind = game ? RB_KIND_GAME : RB_KIND_SELFTEST;
    in->mem_mib = 5632;
    in->pads = 1;
    in->audio_state = RB_AUDIO_OK;
    in->video_w = 1920;
    in->video_h = 1080;
    in->fps = 60.f;
    in->frame_ms = 9.4f;
    snprintf(in->data_dir, sizeof in->data_dir, "/data/RaspBerry");
    snprintf(in->last_start, sizeof in->last_start, "%s", en ? "ended normally" : "terminou normalmente");
    for (int i = 0; i < 40; i++) {
        snprintf(in->log[i], RB_LINE_LEN, "[%02d:%02d] boot: step %d done%s", i / 60, i % 60, i, i == 7 ? " (video: 1920x1080, 3 buffers, direct memory 192 MiB)" : "");
    }
    in->log_n = 40;

    /* a session: pad presses at fixed times; the program "runs" for 0.7 s after the run event */
    const Press script[] = {
        {1.6f, 0.15f, RB_PAD_CROSS},   /* run */
        {4.0f, 0.15f, RB_PAD_DOWN},    /* settings */
        {4.6f, 0.15f, RB_PAD_CROSS},   /* into the page */
        {5.0f, 0.15f, RB_PAD_DOWN},    /* row: volume */
        {5.4f, 0.15f, RB_PAD_RIGHT},   /* volume down? up */
        {6.2f, 0.15f, RB_PAD_CIRCLE},  /* back to the list */
        {6.6f, 0.15f, RB_PAD_DOWN},    /* system */
        {8.0f, 0.15f, RB_PAD_DOWN},    /* log */
        {9.4f, 0.15f, RB_PAD_DOWN},    /* about */
    };
    const Shot shots[] = {{0.25f, "intro"}, {1.5f, "program-idle"}, {2.0f, "program-running"}, {3.3f, "program-done"}, {5.9f, "settings"}, {7.3f, "system"},
                          {8.8f, "log"}, {10.4f, "about"}};
    const float dt = 1.f / 30.f;
    const float end = 11.f;
    int16_t *audio = (int16_t *)malloc((size_t)(48000 * 12) * 4);
    int audio_frames = 0;
    float run_at = -1.f;
    int next_shot = 0;
    for (int f = 0; (float)f * dt < end; f++) {
        float t = (float)f * dt;
        uint32_t btn = 0;
        for (size_t i = 0; i < sizeof script / sizeof script[0]; i++)
            if (t >= script[i].at && t < script[i].at + script[i].hold) btn |= script[i].btn;
        if (run_at >= 0.f) {
            float e = t - run_at;
            in->prog_state = e < 0.7f ? RB_PROG_RUNNING : RB_PROG_DONE;
            if (e >= 0.7f) {
                in->prog_status = 0;
                in->prog_ms = 3;
                in->out_n = 3;
                snprintf(in->out[0], RB_LINE_LEN, "raspberry-native 0.3.0: program start");
                snprintf(in->out[1], RB_LINE_LEN, "13950");
                snprintf(in->out[2], RB_LINE_LEN, "program ended, status 0");
            }
        }
        for (int i = 0; i < 8; i++) in->levels[i] = 0.f;
        rb_music_levels(mus, in->levels);
        in->uptime_s = (int)t;
        rb_ui_update(ui, in, btn, 128, 128, dt);
        RbEvent ev;
        while (rb_ui_event(ui, &ev)) {
            if (ev.type == RB_EV_SOUND) rb_music_sfx(mus, ev.arg);
            else if (ev.type == RB_EV_RUN) run_at = t;
            else if (ev.type == RB_EV_SETTINGS) {
                const RbSettings *s = rb_ui_settings(ui);
                rb_music_config(mus, s->music, s->effects, s->volume);
            }
        }
        /* the audio thread's share of this frame */
        int n = 1600;
        rb_music_render(mus, audio + (size_t)audio_frames * 2, n);
        audio_frames += n;
        if (next_shot < (int)(sizeof shots / sizeof shots[0]) && t >= shots[next_shot].at) {
            rb_ui_draw(ui, &cv);
            save_ppm(dir, shots[next_shot].name, &cv);
            next_shot++;
        }
    }
    /* what one frame costs on this computer (the console's CPU is much slower: it is a number to compare between versions) */
    struct timespec t0, t1;
    clock_gettime(CLOCK_MONOTONIC, &t0);
    for (int i = 0; i < 30; i++) rb_ui_draw(ui, &cv);
    clock_gettime(CLOCK_MONOTONIC, &t1);
    double draw_ms = ((double)(t1.tv_sec - t0.tv_sec) * 1e3 + (double)(t1.tv_nsec - t0.tv_nsec) / 1e6) / 30.0;
    char path[512];
    snprintf(path, sizeof path, "%s/session.wav", dir);
    FILE *w = fopen(path, "wb");
    if (w) {
        fwrite("RIFF", 1, 4, w); le32(w, 36u + (unsigned)audio_frames * 4u); fwrite("WAVEfmt ", 1, 8, w);
        le32(w, 16); le16(w, 1); le16(w, 2); le32(w, 48000); le32(w, 48000u * 4u); le16(w, 4); le16(w, 16);
        fwrite("data", 1, 4, w); le32(w, (unsigned)audio_frames * 4u); fwrite(audio, 4, (size_t)audio_frames, w);
        fclose(w);
    }
    printf("frames=%d shots=%d audio_frames=%d draw_ms=%.2f\n", (int)(end / dt), next_shot, audio_frames, draw_ms);
    return next_shot == (int)(sizeof shots / sizeof shots[0]) ? 0 : 3;
}
