/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * rb_music.c - see rb_music.h.
 */
#include "rb_music.h"
#include "rb_gfx.h" /* rb_sinf: the maths library is not used */

#include <stdlib.h>
#include <string.h>

#define TAB 4096
#define NVOICE 40
#define BARS 16
#define BPM 78

enum { K_PAD, K_PLUCK, K_BELL, K_BASS, K_SFX, K_KICK, K_SHAKE, K_RIM };
enum { G_BASS, G_PAD, G_ARP, G_MEL, G_KICK, G_SHAKE, G_RIM, G_SFX, NGROUP };

typedef struct Voice {
    int kind, active, delay, att, release;
    float ph, ph2, f, env, coef, amp, pan, send, aux, level;
} Voice;

typedef struct Comb {
    float *buf;
    int len, pos;
    float store;
} Comb;
typedef struct Allpass {
    float *buf;
    int len, pos;
} Allpass;

struct RbMusic {
    int rate;
    int cfg_music, cfg_effects, cfg_volume; /* written by any thread, read by the audio thread */
    int sfx_q[16];
    unsigned sfx_head, sfx_tail;
    float tab[TAB];
    Voice v[NVOICE];
    int eighth;      /* frames per eighth note */
    int step_pos;    /* frames into the current step */
    int step;        /* 0..BARS*8-1 */
    float musgain, mastergain;
    uint32_t seed;
    float lp_shake, bp1, bp2;
    Comb cl[4], cr[4];
    Allpass al[2], ar[2];
    float peak[NGROUP], lv[NGROUP];
    float duck;
    int started;
};

/* ---- the tune ---- */

typedef struct Chord {
    int bass;       /* midi note */
    int pad[4];
} Chord;

static const Chord CH_AM9 = {45, {57, 60, 64, 71}};
static const Chord CH_FM7 = {41, {57, 60, 64, 65}};
static const Chord CH_CM7 = {48, {55, 59, 64, 67}};
static const Chord CH_G6 = {43, {59, 62, 64, 67}};
static const Chord CH_EM7 = {40, {55, 59, 62, 64}};
static const Chord CH_DM7 = {50, {57, 60, 62, 65}};
static const Chord CH_G7S = {43, {55, 60, 62, 65}};

static const Chord *const PROG[BARS] = {&CH_AM9, &CH_FM7, &CH_CM7, &CH_G6, &CH_AM9, &CH_FM7, &CH_EM7, &CH_G7S,
                                        &CH_FM7, &CH_EM7, &CH_DM7, &CH_G7S, &CH_CM7, &CH_G6, &CH_AM9, &CH_G7S};

/* arpeggio patterns: index into the chord's pad notes, -1 = rest */
static const signed char ARP[4][8] = {{0, 1, 2, 3, 2, 1, 2, 1}, {0, 2, 1, 3, 2, 3, 1, 2}, {0, -1, 2, -1, 3, -1, 2, 1}, {3, 2, 1, 0, 1, 2, 3, -1}};
static const float ARP_VEL[8] = {0.9f, 0.5f, 0.7f, 0.5f, 0.8f, 0.5f, 0.65f, 0.5f};

/* the line: two notes a bar (on beats 1 and 3), 0 = rest */
static const unsigned char MEL[BARS][2] = {{76, 0}, {74, 72}, {76, 79}, {74, 0}, {76, 0}, {72, 74}, {71, 74}, {69, 0},
                                           {72, 76}, {74, 0}, {69, 72}, {74, 76}, {79, 76}, {74, 71}, {72, 0}, {69, 0}};

static float mtof(int n) {
    /* 440 * 2^((n-69)/12) from a table of the 12 semitones; no pow() */
    static const float semi[12] = {261.6256f, 277.1826f, 293.6648f, 311.1270f, 329.6276f, 349.2282f,
                                   369.9944f, 391.9954f, 415.3047f, 440.0000f, 466.1638f, 493.8833f};
    int o = n / 12 - 5, s = n % 12; /* midi 60 = C4 = 261.6256 */
    float f = semi[s];
    for (; o > 0; o--) f *= 2.f;
    for (; o < 0; o++) f *= 0.5f;
    return f;
}

static float decay_coef(float tau, int rate) {
    float x = 1.f / (tau * (float)rate);
    return 1.f - x + 0.5f * x * x;
}

static float frand(RbMusic *m) {
    m->seed = m->seed * 1664525u + 1013904223u;
    return (float)((m->seed >> 8) & 0xFFFF) / 32768.f - 1.f;
}

static float tab_sin(const RbMusic *m, float ph) { /* ph in cycles */
    int i = (int)(ph * (float)TAB) & (TAB - 1);
    return m->tab[i];
}

/* ---- reverb ---- */

static const int COMB_LEN[4] = {1214, 1291, 1389, 1471};
static const int AP_LEN[2] = {605, 480};

static void comb_init(Comb *c, int len) {
    c->buf = (float *)calloc((size_t)len, sizeof(float));
    c->len = len;
    c->pos = 0;
    c->store = 0.f;
}
static void ap_init(Allpass *a, int len) {
    a->buf = (float *)calloc((size_t)len, sizeof(float));
    a->len = len;
    a->pos = 0;
}
static inline float comb_run(Comb *c, float in, float fb, float damp) {
    float out = c->buf[c->pos];
    c->store = out * (1.f - damp) + c->store * damp;
    c->buf[c->pos] = in + c->store * fb;
    if (++c->pos >= c->len) c->pos = 0;
    return out;
}
static inline float ap_run(Allpass *a, float in) {
    float b = a->buf[a->pos];
    float out = b - in;
    a->buf[a->pos] = in + b * 0.5f;
    if (++a->pos >= a->len) a->pos = 0;
    return out;
}

/* ---- voices ---- */

static Voice *alloc_voice(RbMusic *m) {
    for (int i = 0; i < NVOICE; i++)
        if (!m->v[i].active) return &m->v[i];
    /* all busy: steal the quietest */
    int q = 0;
    for (int i = 1; i < NVOICE; i++)
        if (m->v[i].env * m->v[i].amp < m->v[q].env * m->v[q].amp) q = i;
    return &m->v[q];
}

static void start(RbMusic *m, int kind, float f, float amp, float tau, float pan, float send, int delay) {
    Voice *v = alloc_voice(m);
    memset(v, 0, sizeof *v);
    v->kind = kind;
    v->active = 1;
    v->f = f;
    v->amp = amp;
    v->env = 1.f;
    v->coef = decay_coef(tau, m->rate);
    v->pan = pan;
    v->send = send;
    v->delay = delay;
    v->att = 0;
    v->aux = 1.f;
    v->ph = 0.f;
}

static void start_pad(RbMusic *m, float f, float amp, float pan) {
    Voice *v = alloc_voice(m);
    memset(v, 0, sizeof *v);
    v->kind = K_PAD;
    v->active = 1;
    v->f = f;
    v->amp = amp;
    v->env = 0.f; /* rises */
    v->coef = 1.f / (0.9f * (float)m->rate); /* attack step */
    v->pan = pan;
    v->send = 0.55f;
    v->ph2 = 0.37f;
}

static void release_pads(RbMusic *m) {
    for (int i = 0; i < NVOICE; i++)
        if (m->v[i].active && m->v[i].kind == K_PAD) m->v[i].release = 1;
}

static void on_step(RbMusic *m) {
    int bar = m->step / 8, st = m->step % 8;
    const Chord *ch = PROG[bar];
    int rate = m->rate;
    if (st == 0) {
        release_pads(m);
        static const float pans[4] = {-0.45f, 0.3f, -0.2f, 0.5f};
        for (int i = 0; i < 4; i++) start_pad(m, mtof(ch->pad[i]), 0.10f, pans[i]);
    }
    /* bass */
    {
        float vel = 0.f;
        int note = ch->bass;
        if (st == 0) vel = 1.f;
        else if (st == 3) vel = 0.5f;
        else if (st == 4) vel = 0.8f;
        else if (st == 7 && (bar & 1)) { vel = 0.4f; note += 12; }
        if (vel > 0.f) start(m, K_BASS, mtof(note), 0.24f * vel, 0.55f, 0.f, 0.f, 0);
    }
    /* arpeggio */
    {
        int idx = ARP[bar & 3][st];
        if (idx >= 0) {
            float pan = (st & 1) ? 0.35f : -0.35f;
            start(m, K_PLUCK, mtof(ch->pad[idx] + 12), 0.10f * ARP_VEL[st], 0.32f, pan, 0.5f, 0);
        }
    }
    /* the line */
    if (st == 0 || st == 4) {
        int n = MEL[bar][st / 4];
        if (n) start(m, K_BELL, mtof(n), 0.13f, 0.9f, 0.1f, 0.65f, 0);
    }
    /* percussion from bar 2 on */
    if (bar >= 2) {
        if (st == 0 || st == 4) {
            start(m, K_KICK, 50.f, 0.34f, 0.16f, 0.f, 0.05f, 0);
            m->duck = 1.f;
        }
        if (st & 1) start(m, K_SHAKE, 0.f, 0.07f, 0.05f, (st & 2) ? 0.3f : -0.3f, 0.15f, 0);
        if (st == 2 || st == 6) start(m, K_RIM, 0.f, 0.11f, 0.10f, 0.1f, 0.3f, 0);
    }
    (void)rate;
}

static const struct {
    float f, start_ms, dur_ms, amp;
} SFX[RB_SFX_COUNT][5] = {
    [RB_SFX_MOVE] = {{1320, 0, 60, 0.20f}},
    [RB_SFX_SELECT] = {{880, 0, 120, 0.26f}, {1318, 70, 220, 0.26f}},
    [RB_SFX_BACK] = {{880, 0, 100, 0.22f}, {587, 70, 200, 0.22f}},
    [RB_SFX_ON] = {{660, 0, 90, 0.22f}, {990, 70, 200, 0.24f}},
    [RB_SFX_OFF] = {{990, 0, 90, 0.20f}, {660, 70, 200, 0.20f}},
    [RB_SFX_RUN] = {{523, 0, 100, 0.22f}, {659, 80, 100, 0.22f}, {784, 160, 100, 0.22f}, {1046, 240, 300, 0.24f}},
    [RB_SFX_DONE] = {{784, 0, 160, 0.22f}, {988, 110, 160, 0.22f}, {1175, 220, 420, 0.25f}},
    [RB_SFX_ERROR] = {{233, 0, 200, 0.26f}, {196, 190, 320, 0.26f}},
    [RB_SFX_START] = {{523, 0, 700, 0.16f}, {659, 0, 700, 0.16f}, {784, 0, 700, 0.16f}, {1046, 100, 800, 0.2f}},
};

static void play_sfx(RbMusic *m, int id) {
    if (id < 0 || id >= RB_SFX_COUNT) return;
    for (int i = 0; i < 5; i++) {
        if (SFX[id][i].f <= 0.f) break;
        float dur = SFX[id][i].dur_ms / 1000.f;
        start(m, K_SFX, SFX[id][i].f, SFX[id][i].amp, dur * 0.45f, 0.f, 0.25f, (int)(SFX[id][i].start_ms * (float)m->rate / 1000.f));
    }
}

/* ---- lifecycle ---- */

RbMusic *rb_music_create(int rate) {
    RbMusic *m = (RbMusic *)calloc(1, sizeof *m);
    if (!m) return 0;
    m->rate = rate;
    for (int i = 0; i < TAB; i++) m->tab[i] = rb_sinf((float)i * 6.28318531f / (float)TAB);
    m->eighth = rate * 60 / (BPM * 2);
    m->step_pos = m->eighth; /* the first step starts on the first frame */
    m->step = BARS * 8 - 1;
    m->seed = 12345u;
    m->cfg_music = 1;
    m->cfg_effects = 1;
    m->cfg_volume = 8;
    m->mastergain = 0.f;
    float scale = (float)rate / 44100.f;
    for (int i = 0; i < 4; i++) {
        comb_init(&m->cl[i], (int)((float)COMB_LEN[i] * scale));
        comb_init(&m->cr[i], (int)((float)(COMB_LEN[i] + 23) * scale));
    }
    for (int i = 0; i < 2; i++) {
        ap_init(&m->al[i], (int)((float)AP_LEN[i] * scale));
        ap_init(&m->ar[i], (int)((float)(AP_LEN[i] + 11) * scale));
    }
    return m;
}

void rb_music_destroy(RbMusic *m) {
    if (!m) return;
    for (int i = 0; i < 4; i++) {
        free(m->cl[i].buf);
        free(m->cr[i].buf);
    }
    for (int i = 0; i < 2; i++) {
        free(m->al[i].buf);
        free(m->ar[i].buf);
    }
    free(m);
}

void rb_music_config(RbMusic *m, int music_on, int effects_on, int volume) {
    if (volume < 0) volume = 0;
    if (volume > 10) volume = 10;
    __atomic_store_n(&m->cfg_music, music_on ? 1 : 0, __ATOMIC_RELAXED);
    __atomic_store_n(&m->cfg_effects, effects_on ? 1 : 0, __ATOMIC_RELAXED);
    __atomic_store_n(&m->cfg_volume, volume, __ATOMIC_RELAXED);
}

void rb_music_sfx(RbMusic *m, int id) {
    unsigned head = __atomic_load_n(&m->sfx_head, __ATOMIC_RELAXED);
    unsigned tail = __atomic_load_n(&m->sfx_tail, __ATOMIC_ACQUIRE);
    if (head - tail >= 16) return;
    m->sfx_q[head & 15] = id;
    __atomic_store_n(&m->sfx_head, head + 1, __ATOMIC_RELEASE);
}

int rb_music_loop_frames(const RbMusic *m) { return m->eighth * BARS * 8; }

void rb_music_levels(const RbMusic *m, float out[8]) {
    for (int i = 0; i < 8; i++) out[i] = m->lv[i];
}

/* ---- rendering ---- */

void rb_music_render(RbMusic *m, int16_t *out, int frames) {
    const int music_on = __atomic_load_n(&m->cfg_music, __ATOMIC_RELAXED);
    const int effects_on = __atomic_load_n(&m->cfg_effects, __ATOMIC_RELAXED);
    const int volume = __atomic_load_n(&m->cfg_volume, __ATOMIC_RELAXED);
    const float vol = (float)volume / 10.f;
    const float target_master = vol * vol * 0.95f + (volume ? 0.02f : 0.f);
    const float target_mus = music_on ? 1.f : 0.f;
    const float inv_rate = 1.f / (float)m->rate;
    const float duck_coef = decay_coef(0.12f, m->rate);
    for (int g = 0; g < NGROUP; g++) m->peak[g] = 0.f;

    /* sounds waiting to be played */
    for (;;) {
        unsigned tail = __atomic_load_n(&m->sfx_tail, __ATOMIC_RELAXED);
        unsigned head = __atomic_load_n(&m->sfx_head, __ATOMIC_ACQUIRE);
        if (tail == head) break;
        int id = m->sfx_q[tail & 15];
        __atomic_store_n(&m->sfx_tail, tail + 1, __ATOMIC_RELEASE);
        if (effects_on) play_sfx(m, id);
    }

    for (int n = 0; n < frames; n++) {
        m->mastergain += (target_master - m->mastergain) * 0.0008f;
        m->musgain += (target_mus - m->musgain) * 0.00025f;
        const int playing = m->musgain > 0.0005f || music_on;
        if (playing) {
            if (++m->step_pos >= m->eighth) {
                m->step_pos = 0;
                m->step = (m->step + 1) % (BARS * 8);
                on_step(m);
            }
        }
        m->duck *= duck_coef;
        float dl = 0.f, dr = 0.f, send = 0.f;
        for (int i = 0; i < NVOICE; i++) {
            Voice *v = &m->v[i];
            if (!v->active) continue;
            if (v->delay > 0) {
                v->delay--;
                continue;
            }
            float s = 0.f;
            int grp = G_ARP;
            switch (v->kind) {
            case K_PAD: {
                if (v->release) {
                    v->env -= 1.f / (1.3f * (float)m->rate);
                    if (v->env <= 0.f) { v->active = 0; continue; }
                } else if (v->env < 1.f) {
                    v->env += v->coef;
                    if (v->env > 1.f) v->env = 1.f;
                }
                float e = v->env * v->env * (3.f - 2.f * v->env);
                float a = tab_sin(m, v->ph), b = tab_sin(m, v->ph2);
                float a2 = tab_sin(m, v->ph * 2.f), b2 = tab_sin(m, v->ph2 * 2.f);
                float a3 = tab_sin(m, v->ph * 3.f), b3 = tab_sin(m, v->ph2 * 3.f);
                s = ((a + b) + 0.30f * (a2 + b2) + 0.10f * (a3 + b3)) * 0.5f * e * v->amp;
                v->ph += v->f * inv_rate;
                v->ph2 += v->f * 1.0035f * inv_rate;
                if (v->ph >= 1.f) v->ph -= 1.f;
                if (v->ph2 >= 1.f) v->ph2 -= 1.f;
                grp = G_PAD;
                break;
            }
            case K_PLUCK:
            case K_BELL:
            case K_BASS:
            case K_SFX: {
                float att = v->att < 144 ? (float)v->att / 144.f : 1.f;
                v->att++;
                float e = v->env;
                float h2 = e * e;
                float ph = v->ph;
                if (v->kind == K_BASS) s = (tab_sin(m, ph) + 0.18f * tab_sin(m, ph * 2.f) * h2) * e;
                else if (v->kind == K_BELL) s = (tab_sin(m, ph) + 0.22f * tab_sin(m, ph * 2.f) * h2 + 0.06f * tab_sin(m, ph * 3.f) * h2 * h2) * e;
                else if (v->kind == K_SFX) s = (tab_sin(m, ph) + 0.25f * tab_sin(m, ph * 2.f) * h2) * e;
                else s = (tab_sin(m, ph) + 0.35f * tab_sin(m, ph * 2.f) * h2 + 0.1f * tab_sin(m, ph * 3.f) * h2) * e;
                s *= att * v->amp;
                v->ph += v->f * inv_rate;
                if (v->ph >= 1.f) v->ph -= 1.f;
                v->env *= v->coef;
                if (v->env < 0.002f) v->active = 0;
                grp = v->kind == K_BASS ? G_BASS : (v->kind == K_BELL ? G_MEL : (v->kind == K_SFX ? G_SFX : G_ARP));
                break;
            }
            case K_KICK: {
                float f = 48.f + 110.f * v->aux * v->aux;
                v->aux *= 0.9993f;
                v->ph += f * inv_rate;
                if (v->ph >= 1.f) v->ph -= 1.f;
                float att = v->att < 48 ? (float)v->att / 48.f : 1.f;
                v->att++;
                s = tab_sin(m, v->ph) * v->env * att * v->amp;
                v->env *= v->coef;
                if (v->env < 0.003f) v->active = 0;
                grp = G_KICK;
                break;
            }
            case K_SHAKE: {
                float nz = frand(m);
                m->lp_shake += 0.35f * (nz - m->lp_shake);
                s = (nz - m->lp_shake) * v->env * v->amp;
                v->env *= v->coef;
                if (v->env < 0.003f) v->active = 0;
                grp = G_SHAKE;
                break;
            }
            default: { /* K_RIM: a short band of noise and a click */
                float nz = frand(m);
                m->bp1 += 0.28f * (nz - m->bp1);
                m->bp2 += 0.05f * (m->bp1 - m->bp2);
                float click = tab_sin(m, v->ph) * 0.6f;
                v->ph += 190.f * inv_rate;
                if (v->ph >= 1.f) v->ph -= 1.f;
                s = ((m->bp1 - m->bp2) * 1.6f + click * v->env * v->env) * v->env * v->amp;
                v->env *= v->coef;
                if (v->env < 0.003f) v->active = 0;
                grp = G_RIM;
                break;
            }
            }
            /* music parts fade with the music switch; sounds do not */
            float g = (v->kind == K_SFX) ? 1.f : m->musgain;
            if (v->kind == K_PAD || v->kind == K_PLUCK || v->kind == K_BELL) g *= 1.f - 0.35f * m->duck;
            s *= g;
            float a = s < 0.f ? -s : s;
            if (a > m->peak[grp]) m->peak[grp] = a;
            float pl = 0.5f - 0.5f * v->pan, pr = 0.5f + 0.5f * v->pan;
            dl += s * (0.5f + pl);
            dr += s * (0.5f + pr);
            send += s * v->send;
        }
        /* reverb */
        float rin = send * 0.35f;
        float wl = 0.f, wr = 0.f;
        for (int i = 0; i < 4; i++) {
            wl += comb_run(&m->cl[i], rin, 0.80f, 0.35f);
            wr += comb_run(&m->cr[i], rin, 0.80f, 0.35f);
        }
        for (int i = 0; i < 2; i++) {
            wl = ap_run(&m->al[i], wl);
            wr = ap_run(&m->ar[i], wr);
        }
        float l = (dl + wl * 0.55f) * m->mastergain, r = (dr + wr * 0.55f) * m->mastergain;
        /* soft clip, tanh-like */
        l = rb_clampf(l, -3.f, 3.f);
        r = rb_clampf(r, -3.f, 3.f);
        l = l * (27.f + l * l) / (27.f + 9.f * l * l);
        r = r * (27.f + r * r) / (27.f + 9.f * r * r);
        out[2 * n] = (int16_t)(l * 30000.f);
        out[2 * n + 1] = (int16_t)(r * 30000.f);
    }
    for (int g = 0; g < NGROUP; g++) {
        float p = m->peak[g] * 5.f;
        if (p > 1.f) p = 1.f;
        m->lv[g] = p > m->lv[g] ? p : m->lv[g] * 0.82f;
    }
}
