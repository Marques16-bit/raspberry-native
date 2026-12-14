/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * rb_ui.c - see rb_ui.h.
 */
#include "rb_ui.h"
#include "rb_music.h" /* only the sound ids */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* ---- palette ---- */
#define C_CREAM RB_RGB(250, 240, 246)
#define C_DIM RB_RGB(196, 180, 206)
#define C_PINK RB_RGB(255, 92, 138)
#define C_MAGENTA RB_RGB(190, 40, 140)
#define C_TEAL RB_RGB(90, 216, 200)
#define C_GOOD RB_RGB(120, 230, 160)
#define C_BAD RB_RGB(255, 120, 120)
#define C_GLASS RB_ARGB(24, 255, 255, 255)
#define C_EDGE RB_ARGB(46, 255, 255, 255)

/* ---- text ---- */
enum {
    T_TAGLINE, T_MENU_TEST, T_MENU_GAME, T_MENU_SETTINGS, T_MENU_SYSTEM, T_MENU_LOG, T_MENU_ABOUT,
    T_TITLE_PROG, T_TITLE_SETTINGS, T_TITLE_SYSTEM, T_TITLE_LOG, T_TITLE_ABOUT,
    T_P_IDLE, T_P_RUNNING, T_P_DONE, T_P_FAILED, T_P_TEXT_TEST, T_P_TEXT_GAME,
    T_BTN_RUN, T_BTN_AGAIN, T_BTN_WAIT, T_OUTPUT, T_NOTHING_YET, T_STATUS,
    T_S_MUSIC, T_S_VOLUME, T_S_EFFECTS, T_S_BUBBLES, T_S_LANG, T_ON, T_OFF,
    T_SYS_VERSION, T_SYS_PACKAGE, T_SYS_ID, T_SYS_MODE, T_SYS_MODE_TEST, T_SYS_MODE_GAME, T_SYS_SCREEN, T_SYS_FPS,
    T_SYS_MEM, T_SYS_PADS, T_SYS_AUDIO, T_SYS_A_OFF, T_SYS_A_OK, T_SYS_A_SKIP, T_SYS_A_FAIL, T_SYS_FOLDER, T_SYS_LAST, T_SYS_UPTIME,
    T_HEAD_TEST, T_LOG_EMPTY, T_ABOUT_1, T_ABOUT_2, T_ABOUT_3, T_ABOUT_4,
    T_H_SELECT, T_H_BACK, T_H_PAGES, T_H_MUSIC, T_H_CHANGE, T_H_SCROLL, T_H_CLOSE,
    T_TOAST_MUSIC_ON, T_TOAST_MUSIC_OFF, T_TOAST_DONE, T_TOAST_FAIL, T_TOAST_START,
    T_COUNT
};

static const char *const TX[T_COUNT][2] = {
    [T_TAGLINE] = {"Recompilador Switch \xe2\x86\x92 PS4", "Switch \xe2\x86\x92 PS4 recompiler"},
    [T_MENU_TEST] = {"Teste", "Self-test"},
    [T_MENU_GAME] = {"Jogo", "Game"},
    [T_MENU_SETTINGS] = {"Ajustes", "Settings"},
    [T_MENU_SYSTEM] = {"Sistema", "System"},
    [T_MENU_LOG] = {"Registro", "Log"},
    [T_MENU_ABOUT] = {"Sobre", "About"},
    [T_TITLE_PROG] = {"Programa traduzido", "Translated program"},
    [T_TITLE_SETTINGS] = {"Ajustes", "Settings"},
    [T_TITLE_SYSTEM] = {"Sistema", "System"},
    [T_TITLE_LOG] = {"Registro do app", "App log"},
    [T_TITLE_ABOUT] = {"Sobre o RaspBerry", "About RaspBerry"},
    [T_P_IDLE] = {"Pronto para rodar", "Ready to run"},
    [T_P_RUNNING] = {"Rodando...", "Running..."},
    [T_P_DONE] = {"Terminou sem erro", "Finished without an error"},
    [T_P_FAILED] = {"Terminou com erro", "Finished with an error"},
    [T_P_TEXT_TEST] = {"Este pacote leva um programa de teste que foi traduzido de c\xc3\xb3" "digo ARM64 para C e compilado para o PS4. Ele roda aqui, sem emulador.",
                       "This package carries a test program that was translated from ARM64 code to C and compiled for the PS4. It runs here, with no emulator."},
    [T_P_TEXT_GAME] = {"O c\xc3\xb3" "digo deste jogo foi traduzido para o PS4 pelo RaspBerry. Por enquanto s\xc3\xb3 instru\xc3\xa7\xc3\xb5" "es de inteiros s\xc3\xa3o traduzidas, ent\xc3\xa3o a maioria dos jogos ainda n\xc3\xa3o roda.",
                       "This game's code was translated for the PS4 by RaspBerry. Only integer instructions are translated so far, so most games do not run yet."},
    [T_BTN_RUN] = {"Rodar programa", "Run program"},
    [T_BTN_AGAIN] = {"Rodar de novo", "Run again"},
    [T_BTN_WAIT] = {"Aguarde...", "Please wait..."},
    [T_OUTPUT] = {"Sa\xc3\xad" "da do programa", "Program output"},
    [T_NOTHING_YET] = {"(nada ainda)", "(nothing yet)"},
    [T_STATUS] = {"status", "status"},
    [T_S_MUSIC] = {"M\xc3\xbasica", "Music"},
    [T_S_VOLUME] = {"Volume", "Volume"},
    [T_S_EFFECTS] = {"Sons do menu", "Menu sounds"},
    [T_S_BUBBLES] = {"Bolhas animadas", "Animated bubbles"},
    [T_S_LANG] = {"Idioma", "Language"},
    [T_ON] = {"Ligado", "On"},
    [T_OFF] = {"Desligado", "Off"},
    [T_SYS_VERSION] = {"Vers\xc3\xa3o", "Version"},
    [T_SYS_PACKAGE] = {"Pacote", "Package"},
    [T_SYS_ID] = {"ID do t\xc3\xadtulo", "Title ID"},
    [T_SYS_MODE] = {"Modo", "Mode"},
    [T_SYS_MODE_TEST] = {"teste", "self-test"},
    [T_SYS_MODE_GAME] = {"jogo", "game"},
    [T_SYS_SCREEN] = {"Tela", "Screen"},
    [T_SYS_FPS] = {"Quadros por segundo", "Frames per second"},
    [T_SYS_MEM] = {"Mem\xc3\xb3ria direta", "Direct memory"},
    [T_SYS_PADS] = {"Controles", "Controllers"},
    [T_SYS_AUDIO] = {"\xc3\x81udio", "Audio"},
    [T_SYS_A_OFF] = {"desligado", "off"},
    [T_SYS_A_OK] = {"funcionando", "working"},
    [T_SYS_A_SKIP] = {"pulado (falhou antes)", "skipped (failed before)"},
    [T_SYS_A_FAIL] = {"falhou", "failed"},
    [T_SYS_FOLDER] = {"Pasta de dados", "Data folder"},
    [T_SYS_LAST] = {"\xc3\x9altima abertura", "Last start"},
    [T_SYS_UPTIME] = {"Tempo aberto", "Time open"},
    [T_HEAD_TEST] = {"Pacote de teste", "Test package"},
    [T_LOG_EMPTY] = {"(registro vazio)", "(the log is empty)"},
    [T_ABOUT_1] = {"O RaspBerry traduz o c\xc3\xb3" "digo de um jogo do Switch para o PS4 antes de rodar, em vez de imitar o console inteiro. Este pacote foi feito por esse app, no PC.",
                   "RaspBerry translates a Switch game's code for the PS4 before it runs, instead of imitating the whole console. This package was made by that app, on a PC."},
    [T_ABOUT_2] = {"Nenhum jogo, chave ou firmware vem junto: tudo sai dos seus pr\xc3\xb3prios arquivos.",
                   "No game, key or firmware is bundled: everything comes from your own files."},
    [T_ABOUT_3] = {"Licen\xc3\xa7" "a GPL-3.0. Letras em DejaVu Sans (licen\xc3\xa7" "a livre). Inspirado no Switch2RECOMP, escrito do zero.",
                   "Licence GPL-3.0. Lettering in DejaVu Sans (free licence). Inspired by Switch2RECOMP, written from scratch."},
    [T_ABOUT_4] = {"Para sair: bot\xc3\xa3o PS, depois Fechar aplicativo.", "To leave: PS button, then Close Application."},
    [T_H_SELECT] = {"Selecionar", "Select"},
    [T_H_BACK] = {"Voltar", "Back"},
    [T_H_PAGES] = {"P\xc3\xa1ginas", "Pages"},
    [T_H_MUSIC] = {"M\xc3\xbasica", "Music"},
    [T_H_CHANGE] = {"Mudar", "Change"},
    [T_H_SCROLL] = {"Rolar", "Scroll"},
    [T_H_CLOSE] = {"Bot\xc3\xa3o PS: fechar o app", "PS button: close the app"},
    [T_TOAST_MUSIC_ON] = {"M\xc3\xbasica ligada", "Music on"},
    [T_TOAST_MUSIC_OFF] = {"M\xc3\xbasica desligada", "Music off"},
    [T_TOAST_DONE] = {"O programa terminou", "The program finished"},
    [T_TOAST_FAIL] = {"O programa falhou", "The program failed"},
    [T_TOAST_START] = {"Rodando o programa...", "Running the program..."},
};

enum { PG_PROGRAM, PG_SETTINGS, PG_SYSTEM, PG_LOG, PG_ABOUT, PG_COUNT };
enum { FOCUS_LIST, FOCUS_PAGE };
enum { ROW_MUSIC, ROW_VOLUME, ROW_EFFECTS, ROW_BUBBLES, ROW_LANG, ROW_COUNT };

#define NPART 26
typedef struct Part {
    float x, y, r, vy, ph, sway, alpha;
    int col;
} Part;

struct RbUi {
    int w, h;
    RbCanvas bg;
    RbSettings st;
    RbInfo info;
    int page, prev_page, focus, row;
    float page_t, sel_y, time, intro, spin;
    uint32_t prev_btn;
    float hold[4], next[4];
    RbEvent q[16];
    int qh, qt;
    char toast[96];
    float toast_t;
    Part part[NPART];
    int log_scroll;
    int last_prog;
    uint32_t seed;
};

#define TXT(ui, id) (TX[id][(ui)->st.lang == RB_LANG_EN ? 1 : 0])

static uint32_t rnd(RbUi *ui) {
    ui->seed = ui->seed * 1664525u + 1013904223u;
    return ui->seed >> 8;
}
static float rndf(RbUi *ui) { return (float)(rnd(ui) & 0xFFFF) / 65535.f; }

/* ---- settings text ---- */

void rb_settings_defaults(RbSettings *s) {
    s->music = 1;
    s->volume = 8;
    s->effects = 1;
    s->particles = 1;
    s->lang = RB_LANG_PT;
}

void rb_settings_parse(RbSettings *s, const char *text) {
    const char *p = text;
    while (p && *p) {
        const char *eol = strchr(p, '\n');
        size_t n = eol ? (size_t)(eol - p) : strlen(p);
        char line[64];
        if (n < sizeof line) {
            memcpy(line, p, n);
            line[n] = 0;
            char *eq = strchr(line, '=');
            if (eq) {
                *eq = 0;
                const char *k = line, *v = eq + 1;
                int val = atoi(v);
                if (!strcmp(k, "music")) s->music = val ? 1 : 0;
                else if (!strcmp(k, "volume")) s->volume = val < 0 ? 0 : (val > 10 ? 10 : val);
                else if (!strcmp(k, "effects")) s->effects = val ? 1 : 0;
                else if (!strcmp(k, "particles")) s->particles = val ? 1 : 0;
                else if (!strcmp(k, "lang")) s->lang = (v[0] == 'e' || v[0] == 'E') ? RB_LANG_EN : RB_LANG_PT;
            }
        }
        if (!eol) break;
        p = eol + 1;
    }
}

int rb_settings_format(const RbSettings *s, char *out, int outsize) {
    return snprintf(out, (size_t)outsize, "music=%d\nvolume=%d\neffects=%d\nparticles=%d\nlang=%s\n", s->music, s->volume, s->effects,
                    s->particles, s->lang == RB_LANG_EN ? "en" : "pt");
}

/* ---- events ---- */

static void push(RbUi *ui, int type, int arg) {
    int nt = (ui->qt + 1) % 16;
    if (nt == ui->qh) return; /* full: drop */
    ui->q[ui->qt].type = type;
    ui->q[ui->qt].arg = arg;
    ui->qt = nt;
}

int rb_ui_event(RbUi *ui, RbEvent *ev) {
    if (ui->qh == ui->qt) return 0;
    *ev = ui->q[ui->qh];
    ui->qh = (ui->qh + 1) % 16;
    return 1;
}

static void sfx(RbUi *ui, int id) { push(ui, RB_EV_SOUND, id); }

void rb_ui_toast(RbUi *ui, const char *text) {
    snprintf(ui->toast, sizeof ui->toast, "%s", text);
    ui->toast_t = 3.2f;
}

int rb_ui_page(const RbUi *ui) { return ui->page; }
int rb_ui_focus(const RbUi *ui) { return ui->focus; }
RbSettings *rb_ui_settings(RbUi *ui) { return &ui->st; }

/* ---- the still background ---- */

static void bake_background(RbUi *ui) {
    RbCanvas *c = &ui->bg;
    rb_diag_gradient(c, RB_RGB(44, 12, 56), RB_RGB(10, 14, 46));
    rb_glow(c, 1560, 240, 760, RB_ARGB(120, 255, 70, 130));
    rb_glow(c, 260, 980, 700, RB_ARGB(110, 110, 70, 230));
    rb_glow(c, 1100, 1080, 560, RB_ARGB(60, 60, 200, 200));
    rb_glow(c, 120, 120, 420, RB_ARGB(70, 255, 120, 170));
    rb_vignette(c, 0.55f);
    /* the right-hand panel */
    float px = 700.f, py = 250.f, pw = 1124.f, ph = 700.f;
    rb_shadow(c, px, py, pw, ph, 30.f, 34.f, RB_ARGB(255, 0, 0, 0));
    rb_round_rect(c, px, py, pw, ph, 30.f, RB_ARGB(34, 20, 8, 40));
    rb_round_rect(c, px, py, pw, ph, 30.f, C_GLASS);
    rb_round_outline(c, px, py, pw, ph, 30.f, 2.f, C_EDGE);
    /* the mark and the name */
    rb_berry(c, 168.f, 142.f, 9.5f);
    rb_text_shadow(c, RB_FACE_BRAND, 262, 38, "RaspBerry", C_CREAM);
}

/* ---- creation ---- */

RbUi *rb_ui_create(int w, int h) {
    RbUi *ui = (RbUi *)calloc(1, sizeof *ui);
    if (!ui) return 0;
    ui->w = w;
    ui->h = h;
    ui->bg.w = w;
    ui->bg.h = h;
    ui->bg.px = (uint32_t *)malloc((size_t)w * (size_t)h * 4);
    if (!ui->bg.px) {
        free(ui);
        return 0;
    }
    ui->seed = 20261211u;
    rb_settings_defaults(&ui->st);
    ui->sel_y = 296.f;
    ui->prev_page = -1;
    ui->page_t = 1.f;
    for (int i = 0; i < NPART; i++) {
        Part *p = &ui->part[i];
        p->x = rndf(ui) * (float)w;
        p->y = rndf(ui) * (float)h;
        p->r = 12.f + rndf(ui) * 46.f;
        p->vy = 9.f + rndf(ui) * 26.f;
        p->ph = rndf(ui) * 6.28f;
        p->sway = 8.f + rndf(ui) * 30.f;
        p->alpha = 0.10f + rndf(ui) * 0.16f;
        p->col = (int)(rnd(ui) % 3);
    }
    bake_background(ui);
    return ui;
}

void rb_ui_destroy(RbUi *ui) {
    if (!ui) return;
    free(ui->bg.px);
    free(ui);
}

/* ---- input ---- */

static int repeat(RbUi *ui, int i, int down, float dt) {
    if (!down) {
        ui->hold[i] = 0.f;
        return 0;
    }
    if (ui->hold[i] == 0.f) {
        ui->hold[i] = 0.0001f;
        ui->next[i] = 0.40f;
        return 1;
    }
    ui->hold[i] += dt;
    if (ui->hold[i] >= ui->next[i]) {
        ui->next[i] += 0.085f;
        return 1;
    }
    return 0;
}

static void set_page(RbUi *ui, int p) {
    if (p == ui->page) return;
    ui->prev_page = ui->page;
    ui->page = p;
    ui->page_t = 0.f;
    ui->row = 0;
    ui->log_scroll = 0;
    ui->focus = FOCUS_LIST;
}

static void settings_changed(RbUi *ui) { push(ui, RB_EV_SETTINGS, 0); }

static void change_row(RbUi *ui, int dir) {
    RbSettings *s = &ui->st;
    switch (ui->row) {
    case ROW_MUSIC:
        s->music = !s->music;
        sfx(ui, s->music ? RB_SFX_ON : RB_SFX_OFF);
        break;
    case ROW_VOLUME:
        s->volume += dir;
        if (s->volume > 10) s->volume = 10;
        if (s->volume < 0) s->volume = 0;
        sfx(ui, RB_SFX_MOVE);
        break;
    case ROW_EFFECTS:
        s->effects = !s->effects;
        if (s->effects) sfx(ui, RB_SFX_ON);
        break;
    case ROW_BUBBLES:
        s->particles = !s->particles;
        sfx(ui, s->particles ? RB_SFX_ON : RB_SFX_OFF);
        break;
    default:
        s->lang = s->lang == RB_LANG_PT ? RB_LANG_EN : RB_LANG_PT;
        sfx(ui, RB_SFX_SELECT);
        break;
    }
    settings_changed(ui);
}

void rb_ui_update(RbUi *ui, const RbInfo *info, uint32_t buttons, int lx, int ly, float dt) {
    if (dt > 0.1f) dt = 0.1f;
    ui->info = *info;
    ui->time += dt;
    ui->spin += dt;
    if (ui->intro < 1.f) ui->intro += dt / 1.1f;
    if (ui->page_t < 1.f) ui->page_t += dt / 0.22f;
    if (ui->toast_t > 0.f) ui->toast_t -= dt;
    for (int i = 0; i < NPART; i++) {
        Part *p = &ui->part[i];
        p->y -= p->vy * dt;
        if (p->y < -p->r * 2.f) {
            p->y = (float)ui->h + p->r * 2.f;
            p->x = rndf(ui) * (float)ui->w;
        }
    }
    /* target of the selection pill */
    float target = 296.f + (float)ui->page * 92.f;
    float k = dt * 16.f;
    if (k > 1.f) k = 1.f;
    ui->sel_y += (target - ui->sel_y) * k;

    /* the program changed state */
    if (ui->info.prog_state != ui->last_prog) {
        if (ui->info.prog_state == RB_PROG_DONE) {
            rb_ui_toast(ui, TXT(ui, T_TOAST_DONE));
            sfx(ui, RB_SFX_DONE);
        } else if (ui->info.prog_state == RB_PROG_FAILED) {
            rb_ui_toast(ui, TXT(ui, T_TOAST_FAIL));
            sfx(ui, RB_SFX_ERROR);
        }
        ui->last_prog = ui->info.prog_state;
    }

    uint32_t pressed = buttons & ~ui->prev_btn;
    ui->prev_btn = buttons;
    int up = repeat(ui, 0, (buttons & RB_PAD_UP) || ly < 60, dt);
    int down = repeat(ui, 1, (buttons & RB_PAD_DOWN) || ly > 196, dt);
    int left = repeat(ui, 2, (buttons & RB_PAD_LEFT) || lx < 60, dt);
    int right = repeat(ui, 3, (buttons & RB_PAD_RIGHT) || lx > 196, dt);
    if (ui->intro < 0.5f) return; /* the first half second: nothing reacts */

    if (pressed & RB_PAD_SQUARE) {
        ui->st.music = !ui->st.music;
        sfx(ui, ui->st.music ? RB_SFX_ON : RB_SFX_OFF);
        rb_ui_toast(ui, TXT(ui, ui->st.music ? T_TOAST_MUSIC_ON : T_TOAST_MUSIC_OFF));
        settings_changed(ui);
    }
    if (pressed & RB_PAD_L1) {
        set_page(ui, (ui->page + PG_COUNT - 1) % PG_COUNT);
        sfx(ui, RB_SFX_MOVE);
    }
    if (pressed & RB_PAD_R1) {
        set_page(ui, (ui->page + 1) % PG_COUNT);
        sfx(ui, RB_SFX_MOVE);
    }

    int run_ok = ui->info.prog_state != RB_PROG_RUNNING;
    if (ui->focus == FOCUS_LIST) {
        if (up) {
            set_page(ui, (ui->page + PG_COUNT - 1) % PG_COUNT);
            sfx(ui, RB_SFX_MOVE);
        }
        if (down) {
            set_page(ui, (ui->page + 1) % PG_COUNT);
            sfx(ui, RB_SFX_MOVE);
        }
        if ((pressed & RB_PAD_CROSS) || right) {
            if (ui->page == PG_PROGRAM) {
                if ((pressed & RB_PAD_CROSS) && run_ok) {
                    push(ui, RB_EV_RUN, 0);
                    sfx(ui, RB_SFX_RUN);
                    rb_ui_toast(ui, TXT(ui, T_TOAST_START));
                }
            } else if (ui->page == PG_SETTINGS || ui->page == PG_LOG) {
                ui->focus = FOCUS_PAGE;
                ui->row = 0;
                sfx(ui, RB_SFX_SELECT);
            } else if (pressed & RB_PAD_CROSS) {
                sfx(ui, RB_SFX_MOVE);
            }
        }
        if (pressed & RB_PAD_TRIANGLE) {
            if (ui->page == PG_PROGRAM && run_ok) {
                push(ui, RB_EV_RUN, 0);
                sfx(ui, RB_SFX_RUN);
            }
        }
    } else {
        if (ui->page == PG_SETTINGS) {
            if (up && ui->row > 0) {
                ui->row--;
                sfx(ui, RB_SFX_MOVE);
            }
            if (down && ui->row < ROW_COUNT - 1) {
                ui->row++;
                sfx(ui, RB_SFX_MOVE);
            }
            if (ui->row == ROW_VOLUME) {
                if (left && ui->st.volume > 0) change_row(ui, -1);
                if (right && ui->st.volume < 10) change_row(ui, 1);
            } else if (left || right) {
                change_row(ui, 0);
            }
            if (pressed & RB_PAD_CROSS) {
                if (ui->row == ROW_VOLUME) {
                    ui->st.volume = ui->st.volume >= 10 ? 0 : ui->st.volume + 1;
                    sfx(ui, RB_SFX_MOVE);
                    settings_changed(ui);
                } else {
                    change_row(ui, 0);
                }
            }
        } else if (ui->page == PG_LOG) {
            int max_scroll = ui->info.log_n > 21 ? ui->info.log_n - 21 : 0;
            if (up && ui->log_scroll < max_scroll) ui->log_scroll++;
            if (down && ui->log_scroll > 0) ui->log_scroll--;
            if (pressed & RB_PAD_L2) ui->log_scroll = ui->log_scroll + 10 > max_scroll ? max_scroll : ui->log_scroll + 10;
            if (pressed & RB_PAD_R2) ui->log_scroll = ui->log_scroll < 10 ? 0 : ui->log_scroll - 10;
        }
        if (pressed & RB_PAD_CIRCLE) {
            ui->focus = FOCUS_LIST;
            sfx(ui, RB_SFX_BACK);
        }
    }
}

/* ---- drawing helpers ---- */

static void icon(RbCanvas *c, int kind, float cx, float cy, float s, uint32_t col) {
    switch (kind) {
    case PG_PROGRAM:
        rb_tri(c, cx - s * 0.38f, cy - s * 0.52f, cx - s * 0.38f, cy + s * 0.52f, cx + s * 0.55f, cy, col);
        break;
    case PG_SETTINGS:
        for (int i = 0; i < 8; i++) {
            float a = (float)i * 0.785398f;
            rb_line(c, cx + rb_cosf(a) * s * 0.42f, cy + rb_sinf(a) * s * 0.42f, cx + rb_cosf(a) * s * 0.62f, cy + rb_sinf(a) * s * 0.62f, s * 0.2f, col);
        }
        rb_ring(c, cx, cy, s * 0.36f, s * 0.2f, col);
        break;
    case PG_SYSTEM:
        rb_round_outline(c, cx - s * 0.62f, cy - s * 0.46f, s * 1.24f, s * 0.8f, 4.f, 3.5f, col);
        rb_line(c, cx, cy + s * 0.36f, cx, cy + s * 0.56f, 3.5f, col);
        rb_line(c, cx - s * 0.3f, cy + s * 0.58f, cx + s * 0.3f, cy + s * 0.58f, 3.5f, col);
        break;
    case PG_LOG:
        rb_line(c, cx - s * 0.55f, cy - s * 0.4f, cx + s * 0.55f, cy - s * 0.4f, 3.5f, col);
        rb_line(c, cx - s * 0.55f, cy, cx + s * 0.3f, cy, 3.5f, col);
        rb_line(c, cx - s * 0.55f, cy + s * 0.4f, cx + s * 0.45f, cy + s * 0.4f, 3.5f, col);
        break;
    default:
        rb_ring(c, cx, cy, s * 0.56f, 3.5f, col);
        rb_disc(c, cx, cy - s * 0.26f, 2.8f, col);
        rb_line(c, cx, cy - s * 0.06f, cx, cy + s * 0.3f, 3.5f, col);
        break;
    }
}

static const char *menu_label(const RbUi *ui, int p) {
    switch (p) {
    case PG_PROGRAM: return TXT(ui, ui->info.kind == RB_KIND_GAME ? T_MENU_GAME : T_MENU_TEST);
    case PG_SETTINGS: return TXT(ui, T_MENU_SETTINGS);
    case PG_SYSTEM: return TXT(ui, T_MENU_SYSTEM);
    case PG_LOG: return TXT(ui, T_MENU_LOG);
    default: return TXT(ui, T_MENU_ABOUT);
    }
}

static void toggle(RbCanvas *c, float x, float y, int on, float a) {
    rb_round_rect(c, x, y, 84.f, 42.f, 21.f, on ? rb_fade(C_PINK, a) : rb_fade(RB_RGB(255, 255, 255), 0.18f * a));
    rb_disc(c, x + (on ? 63.f : 21.f), y + 21.f, 16.f, rb_fade(on ? RB_RGB(255, 255, 255) : RB_RGB(206, 196, 214), a));
}

static void spinner(RbCanvas *c, float cx, float cy, float r, float t, float a) {
    for (int i = 0; i < 12; i++) {
        float ang = (float)i * 0.5236f;
        float fade = 1.f - (float)((((int)(t * 12.f) - i) % 12 + 12) % 12) / 12.f;
        rb_disc(c, cx + rb_cosf(ang) * r, cy + rb_sinf(ang) * r, 3.4f, rb_fade(C_PINK, a * (0.15f + 0.85f * fade)));
    }
}

static void pill(RbCanvas *c, float x, float y, float w, float h, uint32_t col) { rb_round_rect(c, x, y, w, h, h * 0.5f, col); }

/* the same key/value block on the System page */
static void kv(RbCanvas *c, int x, int y, int w, const char *key, const char *val, uint32_t vcol, float a) {
    char buf[160];
    rb_text(c, RB_FACE_SMALL, x, y, key, rb_fade(C_DIM, a));
    rb_text_fit(RB_FACE_BOLD, val, w, buf, sizeof buf);
    rb_text(c, RB_FACE_BOLD, x, y + 24, buf, rb_fade(vcol, a));
}

/* ---- pages ---- */

static void page_program(RbUi *ui, RbCanvas *c, int x, int y, float a) {
    const RbInfo *in = &ui->info;
    rb_text_wrap(c, RB_FACE_BODY, x, y, 1040, 35, 3, TXT(ui, in->kind == RB_KIND_GAME ? T_P_TEXT_GAME : T_P_TEXT_TEST), rb_fade(C_DIM, a));
    /* status */
    int sy = y + 120;
    const char *head;
    uint32_t col;
    switch (in->prog_state) {
    case RB_PROG_RUNNING: head = TXT(ui, T_P_RUNNING); col = C_PINK; break;
    case RB_PROG_DONE: head = TXT(ui, T_P_DONE); col = C_GOOD; break;
    case RB_PROG_FAILED: head = TXT(ui, T_P_FAILED); col = C_BAD; break;
    default: head = TXT(ui, T_P_IDLE); col = C_TEAL; break;
    }
    rb_disc(c, (float)x + 28.f, (float)sy + 28.f, 26.f, rb_fade(col, 0.22f * a));
    if (in->prog_state == RB_PROG_RUNNING) spinner(c, (float)x + 28.f, (float)sy + 28.f, 14.f, ui->spin, a);
    else if (in->prog_state == RB_PROG_DONE) {
        rb_line(c, (float)x + 17.f, (float)sy + 29.f, (float)x + 25.f, (float)sy + 37.f, 5.f, rb_fade(col, a));
        rb_line(c, (float)x + 25.f, (float)sy + 37.f, (float)x + 40.f, (float)sy + 19.f, 5.f, rb_fade(col, a));
    } else if (in->prog_state == RB_PROG_FAILED) {
        rb_line(c, (float)x + 18.f, (float)sy + 18.f, (float)x + 38.f, (float)sy + 38.f, 5.f, rb_fade(col, a));
        rb_line(c, (float)x + 18.f, (float)sy + 38.f, (float)x + 38.f, (float)sy + 18.f, 5.f, rb_fade(col, a));
    } else {
        rb_tri(c, (float)x + 21.f, (float)sy + 16.f, (float)x + 21.f, (float)sy + 40.f, (float)x + 40.f, (float)sy + 28.f, rb_fade(col, a));
    }
    rb_text(c, RB_FACE_BOLD, x + 76, sy + 2, head, rb_fade(C_CREAM, a));
    char sub[96] = "";
    if (in->prog_state == RB_PROG_DONE || in->prog_state == RB_PROG_FAILED)
        snprintf(sub, sizeof sub, "%s %d  \xc2\xb7  %d ms", TXT(ui, T_STATUS), in->prog_status, in->prog_ms);
    rb_text(c, RB_FACE_SMALL, x + 76, sy + 38, sub, rb_fade(C_DIM, a));
    /* the button */
    int by = sy + 80;
    int busy = in->prog_state == RB_PROG_RUNNING;
    const char *lab = busy ? TXT(ui, T_BTN_WAIT) : TXT(ui, in->prog_state == RB_PROG_IDLE ? T_BTN_RUN : T_BTN_AGAIN);
    if (ui->focus == FOCUS_LIST && !busy) rb_glow(c, (float)x + 230.f, (float)by + 36.f, 250.f, rb_fade(RB_ARGB((int)(60.f + 25.f * rb_sinf(ui->time * 3.f)), 255, 70, 130), a));
    rb_round_rect_gradient(c, (float)x, (float)by, 460.f, 72.f, 36.f, rb_fade(busy ? RB_RGB(110, 90, 130) : C_PINK, a), rb_fade(busy ? RB_RGB(90, 70, 110) : C_MAGENTA, a));
    rb_pad_glyph(c, 0, (float)x + 40.f, (float)by + 36.f, 22.f, a);
    rb_text(c, RB_FACE_BOLD, x + 82, by + 17, lab, rb_fade(RB_RGB(255, 255, 255), a));
    /* the output */
    int oy = by + 92;
    rb_round_rect(c, (float)x, (float)oy, 1044.f, 290.f, 22.f, rb_fade(RB_ARGB(120, 8, 4, 18), a));
    rb_text(c, RB_FACE_SMALL, x + 24, oy + 14, TXT(ui, T_OUTPUT), rb_fade(C_DIM, a));
    if (in->out_n == 0) rb_text(c, RB_FACE_MONO, x + 24, oy + 54, TXT(ui, T_NOTHING_YET), rb_fade(RB_RGB(130, 120, 150), a));
    for (int i = 0; i < in->out_n && i < RB_OUT_LINES; i++) {
        char buf[RB_LINE_LEN];
        rb_text_fit(RB_FACE_MONO, in->out[i], 996, buf, sizeof buf);
        rb_text(c, RB_FACE_MONO, x + 24, oy + 48 + i * 28, buf, rb_fade(RB_RGB(170, 236, 206), a));
    }
}

static void page_settings(RbUi *ui, RbCanvas *c, int x, int y, float a) {
    const RbSettings *s = &ui->st;
    for (int i = 0; i < ROW_COUNT; i++) {
        int ry = y + i * 98;
        int sel = ui->focus == FOCUS_PAGE && ui->row == i;
        rb_round_rect(c, (float)x, (float)ry, 1044.f, 86.f, 22.f, rb_fade(sel ? RB_ARGB(70, 255, 92, 138) : RB_ARGB(14, 255, 255, 255), a));
        if (sel) rb_round_outline(c, (float)x, (float)ry, 1044.f, 86.f, 22.f, 2.f, rb_fade(C_PINK, a));
        static const int names[ROW_COUNT] = {T_S_MUSIC, T_S_VOLUME, T_S_EFFECTS, T_S_BUBBLES, T_S_LANG};
        rb_text(c, RB_FACE_BOLD, x + 30, ry + 24, TXT(ui, names[i]), rb_fade(C_CREAM, a));
        int rx = x + 1044 - 30;
        if (i == ROW_VOLUME) {
            for (int k = 9; k >= 0; k--) {
                float bx = (float)(rx - 28 - (9 - k) * 30);
                rb_round_rect(c, bx, (float)ry + 25.f, 22.f, 36.f, 6.f, rb_fade(k < s->volume ? C_PINK : RB_RGB(255, 255, 255), k < s->volume ? a : 0.16f * a));
            }
            char v[8];
            snprintf(v, sizeof v, "%d", s->volume);
            rb_text_right(c, RB_FACE_BOLD, rx - 340, ry + 24, v, rb_fade(C_DIM, a));
        } else if (i == ROW_LANG) {
            const char *names2[2] = {"Portugu\xc3\xaas", "English"};
            for (int k = 1; k >= 0; k--) {
                int w2 = rb_text_width(RB_FACE_BODY, names2[k]) + 44;
                rx -= w2;
                int on = (s->lang == RB_LANG_EN) == (k == 1);
                pill(c, (float)rx, (float)ry + 20.f, (float)w2 - 8.f, 46.f, rb_fade(on ? C_PINK : RB_RGB(255, 255, 255), on ? a : 0.12f * a));
                rb_text_center(c, RB_FACE_BODY, rx + (w2 - 8) / 2, ry + 28, names2[k], rb_fade(on ? RB_RGB(255, 255, 255) : C_DIM, a));
            }
        } else {
            int on = i == ROW_MUSIC ? s->music : (i == ROW_EFFECTS ? s->effects : s->particles);
            toggle(c, (float)rx - 84.f, (float)ry + 22.f, on, a);
            rb_text_right(c, RB_FACE_BODY, rx - 104, ry + 28, TXT(ui, on ? T_ON : T_OFF), rb_fade(C_DIM, a));
        }
    }
}

static void page_system(RbUi *ui, RbCanvas *c, int x, int y, float a) {
    const RbInfo *in = &ui->info;
    char b[96];
    int w = 480, x2 = x + 540, rh = 90;
    kv(c, x, y, w, TXT(ui, T_SYS_VERSION), in->version, C_CREAM, a);
    kv(c, x2, y, w, TXT(ui, T_SYS_PACKAGE), in->title, C_CREAM, a);
    kv(c, x, y + rh, w, TXT(ui, T_SYS_ID), in->title_id, C_CREAM, a);
    kv(c, x2, y + rh, w, TXT(ui, T_SYS_MODE), TXT(ui, in->kind == RB_KIND_GAME ? T_SYS_MODE_GAME : T_SYS_MODE_TEST), C_CREAM, a);
    snprintf(b, sizeof b, "%d \xc3\x97 %d", in->video_w, in->video_h);
    kv(c, x, y + 2 * rh, w, TXT(ui, T_SYS_SCREEN), b, C_CREAM, a);
    snprintf(b, sizeof b, "%.0f  (%.1f ms)", (double)in->fps, (double)in->frame_ms);
    kv(c, x2, y + 2 * rh, w, TXT(ui, T_SYS_FPS), b, C_CREAM, a);
    snprintf(b, sizeof b, "%d MiB", in->mem_mib);
    kv(c, x, y + 3 * rh, w, TXT(ui, T_SYS_MEM), b, C_CREAM, a);
    snprintf(b, sizeof b, "%d", in->pads);
    kv(c, x2, y + 3 * rh, w, TXT(ui, T_SYS_PADS), b, in->pads ? C_GOOD : C_BAD, a);
    static const int audio_t[4] = {T_SYS_A_OFF, T_SYS_A_OK, T_SYS_A_SKIP, T_SYS_A_FAIL};
    int as = in->audio_state < 0 || in->audio_state > 3 ? 0 : in->audio_state;
    kv(c, x, y + 4 * rh, w, TXT(ui, T_SYS_AUDIO), TXT(ui, audio_t[as]), as == RB_AUDIO_OK ? C_GOOD : (as == RB_AUDIO_OFF ? C_CREAM : C_BAD), a);
    snprintf(b, sizeof b, "%d:%02d", in->uptime_s / 60, in->uptime_s % 60);
    kv(c, x2, y + 4 * rh, w, TXT(ui, T_SYS_UPTIME), b, C_CREAM, a);
    kv(c, x, y + 5 * rh, w, TXT(ui, T_SYS_FOLDER), in->data_dir, C_CREAM, a);
    kv(c, x2, y + 5 * rh, w, TXT(ui, T_SYS_LAST), in->last_start, C_CREAM, a);
}

static void page_log(RbUi *ui, RbCanvas *c, int x, int y, float a) {
    const RbInfo *in = &ui->info;
    rb_round_rect(c, (float)x, (float)y, 1044.f, 570.f, 22.f, rb_fade(RB_ARGB(120, 8, 4, 18), a));
    if (in->log_n == 0) rb_text(c, RB_FACE_MONO, x + 24, y + 20, TXT(ui, T_LOG_EMPTY), rb_fade(RB_RGB(130, 120, 150), a));
    int rows = 21;
    int last = in->log_n - ui->log_scroll; /* one past the last line shown */
    int first = last - rows;
    if (first < 0) first = 0;
    for (int i = first; i < last && i < in->log_n; i++) {
        char buf[RB_LINE_LEN];
        rb_text_fit(RB_FACE_MONO, in->log[i], 996, buf, sizeof buf);
        rb_text(c, RB_FACE_MONO, x + 24, y + 16 + (i - first) * 26, buf, rb_fade(RB_RGB(206, 196, 220), a));
    }
    if (in->log_n > rows) { /* a thin scroll mark */
        float frac = (float)rows / (float)in->log_n;
        float top = (float)(in->log_n - rows - ui->log_scroll) / (float)(in->log_n - rows);
        float th = 530.f * frac;
        rb_round_rect(c, (float)x + 1030.f, (float)y + 20.f + top * (530.f - th), 5.f, th, 2.5f, rb_fade(C_PINK, a));
    }
}

static void page_about(RbUi *ui, RbCanvas *c, int x, int y, float a) {
    static const int paras[4] = {T_ABOUT_1, T_ABOUT_2, T_ABOUT_3, T_ABOUT_4};
    int yy = y;
    for (int i = 0; i < 4; i++) {
        int n = rb_text_wrap(c, RB_FACE_BODY, x, yy, 1030, 36, 5, TXT(ui, paras[i]), rb_fade(i == 3 ? C_CREAM : C_DIM, a));
        yy += n * 36 + 22;
    }
}

static void hint(RbCanvas *c, int *x, int y, int kind, const char *text) {
    rb_pad_glyph(c, kind, (float)*x + 18.f, (float)y + 18.f, 17.f, 1.f);
    rb_text(c, RB_FACE_SMALL, *x + 46, y + 7, text, C_DIM);
    *x += 46 + rb_text_width(RB_FACE_SMALL, text) + 36;
}

static void chip(RbCanvas *c, int *x, int y, const char *text) {
    int w = rb_text_width(RB_FACE_SMALL, text) + 28;
    pill(c, (float)*x, (float)y + 2.f, (float)w, 32.f, RB_ARGB(40, 255, 255, 255));
    rb_text_center(c, RB_FACE_SMALL, *x + w / 2, y + 6, text, C_DIM);
    *x += w + 12;
}

/* ---- the frame ---- */

void rb_ui_draw(RbUi *ui, RbCanvas *c) {
    const RbInfo *in = &ui->info;
    memcpy(c->px, ui->bg.px, (size_t)ui->w * (size_t)ui->h * 4);
    float t = ui->time;

    /* the bubbles */
    if (ui->st.particles) {
        static const uint32_t cols[3] = {RB_RGB(255, 110, 160), RB_RGB(150, 120, 255), RB_RGB(90, 216, 200)};
        for (int i = 0; i < NPART; i++) {
            const Part *p = &ui->part[i];
            float x = p->x + rb_sinf(t * 0.4f + p->ph) * p->sway;
            rb_glow(c, x, p->y, p->r * 1.6f, rb_fade(cols[p->col], p->alpha * 0.7f));
            rb_ring(c, x, p->y, p->r * 0.8f, 1.2f, rb_fade(cols[p->col], p->alpha * 0.8f));
        }
    }

    /* the tagline and the package, under the name */
    rb_text(c, RB_FACE_BODY, 270, 172, TXT(ui, T_TAGLINE), C_DIM);
    {
        char head[120];
        snprintf(head, sizeof head, "%s", in->kind == RB_KIND_GAME ? in->title : "RaspBerry");
        int x = 1824;
        char l2[96];
        snprintf(l2, sizeof l2, "v%s  \xc2\xb7  %s", in->version, in->title_id);
        rb_text_right(c, RB_FACE_SMALL, x, 98, l2, C_DIM);
        char fit[120];
        rb_text_fit(RB_FACE_BOLD, head, 760, fit, sizeof fit);
        if (in->kind == RB_KIND_GAME) rb_text_right(c, RB_FACE_BOLD, x, 56, fit, C_CREAM);
        else rb_text_right(c, RB_FACE_BOLD, x, 56, TXT(ui, T_HEAD_TEST), C_PINK);
    }

    /* the menu */
    for (int p = 0; p < PG_COUNT; p++) {
        float y = 296.f + (float)p * 92.f;
        rb_round_rect(c, 96.f, y, 520.f, 76.f, 24.f, RB_ARGB(14, 255, 255, 255));
    }
    {
        float pulse = 0.75f + 0.25f * rb_sinf(t * 3.f);
        float sy = ui->sel_y;
        int listfocus = ui->focus == FOCUS_LIST;
        rb_glow(c, 356.f, sy + 38.f, 330.f, RB_ARGB((int)(70.f * pulse), 255, 70, 130));
        rb_round_rect_gradient(c, 96.f, sy, 520.f, 76.f, 24.f, listfocus ? C_PINK : RB_RGB(170, 70, 120), listfocus ? C_MAGENTA : RB_RGB(120, 50, 110));
        rb_round_outline(c, 96.f, sy, 520.f, 76.f, 24.f, 2.f, RB_ARGB(listfocus ? 130 : 70, 255, 255, 255));
    }
    for (int p = 0; p < PG_COUNT; p++) {
        float y = 296.f + (float)p * 92.f;
        float d = ui->sel_y - y;
        float near = 1.f - rb_clampf((d < 0.f ? -d : d) / 70.f, 0.f, 1.f); /* how selected it is now */
        uint32_t col = rb_mix(RB_RGB(212, 176, 204), RB_RGB(255, 255, 255), near);
        icon(c, p, 148.f, y + 38.f, 40.f, col);
        rb_text(c, RB_FACE_BOLD, 196, (int)y + 19, menu_label(ui, p), col);
    }

    /* the music bars */
    {
        float x0 = 96.f, y0 = 790.f;
        rb_round_rect(c, x0, y0, 520.f, 150.f, 24.f, RB_ARGB(14, 255, 255, 255));
        for (int i = 0; i < 8; i++) {
            float lv = ui->st.music ? rb_clampf(in->levels[i], 0.f, 1.f) : 0.f;
            float h = 10.f + lv * 96.f;
            float bx = x0 + 34.f + (float)i * 58.f;
            rb_round_rect_gradient(c, bx, y0 + 126.f - h, 34.f, h, 9.f, C_MAGENTA, C_PINK);
        }
        rb_text(c, RB_FACE_SMALL, 122, 800, TXT(ui, T_S_MUSIC), C_DIM);
    }

    /* the page */
    {
        float ca = rb_smooth(ui->page_t);
        int xo = (int)((1.f - ca) * 30.f);
        int x = 740 + xo, y = 300;
        static const int titles[PG_COUNT] = {T_TITLE_PROG, T_TITLE_SETTINGS, T_TITLE_SYSTEM, T_TITLE_LOG, T_TITLE_ABOUT};
        rb_text(c, RB_FACE_TITLE, x, 272, TXT(ui, titles[ui->page]), rb_fade(C_CREAM, ca));
        y = 352;
        switch (ui->page) {
        case PG_PROGRAM: page_program(ui, c, x, y, ca); break;
        case PG_SETTINGS: page_settings(ui, c, x, y, ca); break;
        case PG_SYSTEM: page_system(ui, c, x, y + 10, ca); break;
        case PG_LOG: page_log(ui, c, x, y, ca); break;
        default: page_about(ui, c, x, y + 6, ca); break;
        }
    }

    /* the toast */
    if (ui->toast_t > 0.f) {
        float a = rb_clampf(ui->toast_t * 2.f, 0.f, 1.f) * rb_clampf((3.2f - ui->toast_t) * 6.f, 0.f, 1.f);
        int w = rb_text_width(RB_FACE_BODY, ui->toast) + 56;
        float yo = (1.f - a) * -14.f;
        rb_shadow(c, 1824.f - (float)w, 150.f + yo, (float)w, 54.f, 27.f, 14.f, rb_fade(RB_RGB(0, 0, 0), a));
        pill(c, 1824.f - (float)w, 150.f + yo, (float)w, 54.f, rb_fade(RB_RGB(40, 24, 56), 0.95f * a));
        rb_round_outline(c, 1824.f - (float)w, 150.f + yo, (float)w, 54.f, 27.f, 2.f, rb_fade(C_PINK, a));
        rb_text(c, RB_FACE_BODY, 1824 - w + 28, 160 + (int)yo, ui->toast, rb_fade(C_CREAM, a));
    }

    /* the hints */
    {
        int x = 96, y = 984;
        hint(c, &x, y, 0, ui->focus == FOCUS_PAGE && ui->page == PG_SETTINGS ? TXT(ui, T_H_CHANGE) : (ui->page == PG_PROGRAM && ui->focus == FOCUS_LIST ? TXT(ui, T_BTN_RUN) : TXT(ui, T_H_SELECT)));
        hint(c, &x, y, 1, TXT(ui, T_H_BACK));
        hint(c, &x, y, 2, TXT(ui, T_H_MUSIC));
        chip(c, &x, y, "L1  R1");
        rb_text(c, RB_FACE_SMALL, x, y + 7, TXT(ui, T_H_PAGES), C_DIM);
        rb_text_right(c, RB_FACE_SMALL, 1824, y + 7, TXT(ui, T_H_CLOSE), RB_RGB(150, 136, 164));
    }

    /* the start: everything rises from black */
    if (ui->intro < 1.f) {
        float k = 1.f - rb_smooth(ui->intro);
        rb_fill(c, 0, 0, c->w, c->h, RB_ARGB((int)(k * 255.f), 6, 4, 14));
    }
}
