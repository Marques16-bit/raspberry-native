/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * rb_app.c - the PS4 side of the app: main(), the screen, the controller, the sound, the log. Built only for the PS4
 * (-DRB_PS4, ps4/build-elf.sh). The drawing and the music are in rb_ui.c and rb_music.c, which also run on a PC.
 *
 * It was written from the calls of the previous project (NX on Orbis), whose menu ran on a PS4 Pro: the same direct memory
 * framebuffers, the same sceVideoOut sequence, the same audio port settings, the same module list. THIS FILE HAS NOT RUN ON A
 * CONSOLE. That is why every step is written to /data/RaspBerry/logs/boot.log (flushed at once) and the last step reached is
 * kept in boot.stage: if the next start fails, the files say where.
 *
 * main() never returns. On this console, leaving main() makes the system report a crash (CE-34878-0), which looks like the
 * app "not opening"; the player closes the app with the PS button.
 */
#include <errno.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <time.h>
#include <unistd.h>

#include <orbis/Pad.h>

#include "rb_host.h"
#include "rb_music.h"
#include "rb_ui.h"

/* ---- the console's calls, declared here the way the previous project declared them ---- */
int32_t sceVideoOutOpen(int32_t user, int32_t bus, int32_t index, const void *param);
int32_t sceVideoOutClose(int32_t handle);
void sceVideoOutSetBufferAttribute(void *attribute, uint32_t pixel_format, uint32_t tiling, uint32_t aspect, uint32_t width, uint32_t height,
                                   uint32_t pitch);
int32_t sceVideoOutRegisterBuffers(int32_t handle, int32_t start, void *const *addresses, int32_t count, const void *attribute);
int32_t sceVideoOutSubmitFlip(int32_t handle, int32_t index, uint32_t mode, int64_t arg);
int32_t sceVideoOutSetFlipRate(int32_t handle, int32_t rate);
int32_t sceVideoOutIsFlipPending(int32_t handle);
int32_t sceKernelAllocateDirectMemory(off_t start, off_t end, size_t len, size_t align, int type, off_t *phys);
int32_t sceKernelMapDirectMemory(void **addr, size_t len, int prot, int flags, off_t phys, size_t align);
size_t sceKernelGetDirectMemorySize(void);
int32_t sceKernelLoadStartModule(const char *path, size_t argc, const void *argv, uint32_t flags, void *option, int32_t *result);
const char *sceKernelGetFsSandboxRandomWord(void);
int32_t sceKernelDebugOutText(int32_t channel, const char *text);
int32_t sceUserServiceInitialize(void *params);
int32_t sceUserServiceGetInitialUser(int32_t *user);
int32_t sceSystemServiceHideSplashScreen(void);
int sceAudioOutInit(void);
int sceAudioOutOpen(int user_id, int type, int index, unsigned int len, unsigned int freq, unsigned int param);
int sceAudioOutOutput(int handle, const void *ptr);
int sceAudioOutClose(int handle);

#define APP_VERSION "0.3.0"
#define DATA_DIR "/data/RaspBerry"
#define LOG_DIR "/data/RaspBerry/logs"
#define BOOT_LOG LOG_DIR "/boot.log"
#define STAGE_FILE LOG_DIR "/boot.stage"
#define SETTINGS_FILE DATA_DIR "/settings.txt"
#define AUDIO_MARKER DATA_DIR "/audio.marker"
#define ASSET_DIR "/app0/assets/rb"

#define W 1920
#define H 1080
#define ALIGN (2u << 20)
#define BUFFER_BYTES ((size_t)W * (size_t)H * 4u)
#define TOTAL_BYTES ((BUFFER_BYTES * 2u + ALIGN - 1u) & ~(size_t)(ALIGN - 1u))
#define GRAIN 256
#define RATE 48000

/* ---- time ---- */

static double now_s(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec / 1e9;
}

static void sleep_ms(int ms) {
    struct timespec ts = {ms / 1000, (long)(ms % 1000) * 1000000L};
    nanosleep(&ts, 0);
}

/* ---- the log: a file (flushed at once), a short list for the Log page, the console's debug channel ---- */

static pthread_mutex_t g_mu = PTHREAD_MUTEX_INITIALIZER;
static FILE *g_logf;
static double g_t0;
static char g_ring[RB_LOG_LINES][RB_LINE_LEN];
static int g_ring_n;
static char g_out[RB_OUT_LINES][RB_LINE_LEN];
static int g_out_n;
static char g_partial[RB_LINE_LEN];
static int g_partial_n;

static void ring_push(char (*ring)[RB_LINE_LEN], int *n, int cap, const char *line) {
    if (*n == cap) {
        memmove(ring[0], ring[1], (size_t)(cap - 1) * RB_LINE_LEN);
        (*n)--;
    }
    snprintf(ring[*n], RB_LINE_LEN, "%s", line);
    (*n)++;
}

static void log_line(const char *text) { /* the caller holds g_mu */
    double t = now_s() - g_t0;
    char line[RB_LINE_LEN];
    snprintf(line, sizeof line, "[%02d:%02d.%03d] %s", (int)(t / 60.0), (int)t % 60, (int)((t - (double)(int)t) * 1000.0), text);
    if (g_logf) {
        fputs(line, g_logf);
        fputc('\n', g_logf);
        fflush(g_logf);
    }
    ring_push(g_ring, &g_ring_n, RB_LOG_LINES, line);
    sceKernelDebugOutText(0, line);
    sceKernelDebugOutText(0, "\n");
}

static void applog(const char *fmt, ...) {
    char text[RB_LINE_LEN];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(text, sizeof text, fmt, ap);
    va_end(ap);
    pthread_mutex_lock(&g_mu);
    log_line(text);
    pthread_mutex_unlock(&g_mu);
}

/* the translated program's text arrives here in pieces; whole lines go to the log and to the output panel */
static void program_sink(const char *s, size_t n) {
    pthread_mutex_lock(&g_mu);
    for (size_t i = 0; i < n; i++) {
        char ch = s[i];
        if (ch == '\r') continue;
        if (ch == '\n' || g_partial_n >= RB_LINE_LEN - 8) {
            g_partial[g_partial_n] = 0;
            char text[RB_LINE_LEN];
            snprintf(text, sizeof text, "> %s", g_partial);
            log_line(text);
            ring_push(g_out, &g_out_n, RB_OUT_LINES, g_partial);
            g_partial_n = 0;
            if (ch == '\n') continue;
        }
        g_partial[g_partial_n++] = ch;
    }
    pthread_mutex_unlock(&g_mu);
}

/* ---- where the last start got to ---- */

static char g_last_start[120] = "first start";

static void stage(const char *name) {
    FILE *f = fopen(STAGE_FILE, "w");
    if (f) {
        fputs(name, f);
        fclose(f);
    }
    applog("stage: %s", name);
}

static void read_last_stage(void) {
    FILE *f = fopen(STAGE_FILE, "r");
    if (!f) return;
    char buf[64] = {0};
    size_t n = fread(buf, 1, sizeof buf - 1, f);
    fclose(f);
    buf[n] = 0;
    for (char *p = buf; *p; p++)
        if (*p == '\n' || *p == '\r') *p = 0;
    if (!strcmp(buf, "menu")) snprintf(g_last_start, sizeof g_last_start, "ok (reached the menu)");
    else if (buf[0]) snprintf(g_last_start, sizeof g_last_start, "stopped at: %s", buf);
}

/* ---- files ---- */

static void make_dirs(void) {
    mkdir(DATA_DIR, 0777);
    chmod(DATA_DIR, 0777);
    mkdir(LOG_DIR, 0777);
    chmod(LOG_DIR, 0777);
}

static int read_text(const char *path, char *buf, size_t size) {
    FILE *f = fopen(path, "rb");
    if (!f) return -1;
    size_t n = fread(buf, 1, size - 1, f);
    fclose(f);
    buf[n] = 0;
    return (int)n;
}

static void save_settings(const RbSettings *s) {
    char text[256], tmp[64];
    rb_settings_format(s, text, sizeof text);
    snprintf(tmp, sizeof tmp, "%s.tmp", SETTINGS_FILE);
    FILE *f = fopen(tmp, "wb");
    if (!f) {
        applog("settings: cannot write %s (errno %d)", tmp, errno);
        return;
    }
    fputs(text, f);
    fclose(f);
    if (rename(tmp, SETTINGS_FILE) != 0) { /* no rename: write plainly over it */
        f = fopen(SETTINGS_FILE, "wb");
        if (f) {
            fputs(text, f);
            fclose(f);
        }
        remove(tmp);
    }
    chmod(SETTINGS_FILE, 0666);
}

/* ---- the package's own description: assets/rb/app.txt (title, title_id, kind, version) ---- */

static void load_app_info(RbInfo *in) {
    snprintf(in->title, sizeof in->title, "RaspBerry");
    snprintf(in->title_id, sizeof in->title_id, "-");
    snprintf(in->version, sizeof in->version, "%s", APP_VERSION);
    in->kind = RB_KIND_SELFTEST;
    char text[1024];
    if (read_text(ASSET_DIR "/app.txt", text, sizeof text) < 0) {
        applog("app.txt: not in the package; using the defaults");
        return;
    }
    char *p = text;
    while (*p) {
        char *eol = strchr(p, '\n');
        if (eol) *eol = 0;
        char *eq = strchr(p, '=');
        if (eq) {
            *eq = 0;
            char *v = eq + 1;
            size_t n = strlen(v);
            while (n && (v[n - 1] == '\r' || v[n - 1] == ' ')) v[--n] = 0;
            if (!strcmp(p, "title")) snprintf(in->title, sizeof in->title, "%s", v);
            else if (!strcmp(p, "title_id")) snprintf(in->title_id, sizeof in->title_id, "%s", v);
            else if (!strcmp(p, "version")) snprintf(in->version, sizeof in->version, "%s", v);
            else if (!strcmp(p, "kind")) in->kind = !strcmp(v, "game") ? RB_KIND_GAME : RB_KIND_SELFTEST;
        }
        if (!eol) break;
        p = eol + 1;
    }
}

/* ---- the system's libraries (the list the previous project loaded before using the pad and the audio port) ---- */

static void load_system_modules(void) {
    const char *word = sceKernelGetFsSandboxRandomWord();
    char dir[128];
    snprintf(dir, sizeof dir, "/%s/common/lib/", word ? word : "system");
    static const char *const names[] = {"libSceSysCore", "libSceMbus", "libSceIpmi", "libSceSystemService", "libSceUserService", "libSceAudioOut", "libScePad"};
    for (size_t i = 0; i < sizeof names / sizeof names[0]; i++) {
        char path[192];
        int32_t result = 0;
        snprintf(path, sizeof path, "%s%s.sprx", dir, names[i]);
        int32_t h = sceKernelLoadStartModule(path, 0, 0, 0, 0, &result);
        applog("module %s: 0x%08x", names[i], (unsigned)h);
    }
}

/* ---- the controller ---- */

static int32_t g_pad = -1;

static int open_pad(void) {
    struct {
        int32_t priority;
    } params = {700};
    sceUserServiceInitialize(&params);
    int32_t user = -1;
    if (sceUserServiceGetInitialUser(&user) < 0) {
        applog("pad: sceUserServiceGetInitialUser failed");
        return -1;
    }
    int32_t rc = scePadInit();
    if (rc < 0) applog("pad: scePadInit 0x%08x", (unsigned)rc);
    g_pad = scePadOpen(user, ORBIS_PAD_PORT_TYPE_STANDARD, 0, 0);
    if (g_pad < 0) g_pad = scePadGetHandle(user, ORBIS_PAD_PORT_TYPE_STANDARD, 0);
    if (g_pad < 0) {
        applog("pad: scePadOpen failed 0x%08x", (unsigned)g_pad);
        return -1;
    }
    applog("pad: user 0x%x, handle %d", (unsigned)user, (int)g_pad);
    return 0;
}

static int read_pad(uint32_t *buttons, int *lx, int *ly) {
    *buttons = 0;
    *lx = *ly = 128;
    if (g_pad < 0) return 0;
    OrbisPadData d;
    memset(&d, 0, sizeof d);
    if (scePadReadState(g_pad, &d) < 0 || !d.connected) return 0;
    *buttons = d.buttons;
    *lx = d.leftStick.x;
    *ly = d.leftStick.y;
    return 1;
}

/* ---- the sound ---- */

static RbMusic *g_music;
static volatile int g_audio_state = RB_AUDIO_OFF;
static volatile int g_audio_stop;

static void *audio_thread(void *arg) {
    (void)arg;
    int init = sceAudioOutInit();
    if (init != 0 && (unsigned)init != 0x8026000Eu) { /* 0x8026000E: already initialised */
        applog("audio: sceAudioOutInit failed 0x%x; no sound", (unsigned)init);
        remove(AUDIO_MARKER);
        g_audio_state = RB_AUDIO_FAILED;
        return 0;
    }
    int h = sceAudioOutOpen(0xFF /* the system user */, 0 /* main port */, 0, GRAIN, RATE, 1 /* 16-bit stereo */);
    if (h < 0) {
        applog("audio: sceAudioOutOpen failed 0x%x; no sound", (unsigned)h);
        remove(AUDIO_MARKER);
        g_audio_state = RB_AUDIO_FAILED;
        return 0;
    }
    applog("audio: port %d open (%d Hz, %d frames a grain)", h, RATE, GRAIN);
    static int16_t grain[GRAIN * 2];
    int first = 1;
    while (!g_audio_stop) {
        rb_music_render(g_music, grain, GRAIN);
        int rc = sceAudioOutOutput(h, grain); /* blocks until the port has room: this paces the loop */
        if (first) {
            first = 0;
            remove(AUDIO_MARKER);
            g_audio_state = RB_AUDIO_OK;
            applog("audio: the first grain was taken (0x%x)", (unsigned)rc);
        }
        if (rc < 0) {
            applog("audio: sceAudioOutOutput failed 0x%x; the sound stops", (unsigned)rc);
            g_audio_state = RB_AUDIO_FAILED;
            break;
        }
    }
    sceAudioOutOutput(h, 0);
    sceAudioOutClose(h);
    return 0;
}

static void start_audio(void) {
    char tmp[64];
    if (read_text(AUDIO_MARKER, tmp, sizeof tmp) >= 0) {
        applog("audio: SKIPPED. The last start left %s: it did not get past opening the audio port. Delete that file to try again", AUDIO_MARKER);
        g_audio_state = RB_AUDIO_SKIPPED;
        return;
    }
    FILE *f = fopen(AUDIO_MARKER, "w");
    if (f) {
        fputs("opening the audio port; removed once it has taken its first grain\n", f);
        fclose(f);
    }
    g_music = rb_music_create(RATE);
    if (!g_music) {
        applog("audio: out of memory for the music");
        remove(AUDIO_MARKER);
        g_audio_state = RB_AUDIO_FAILED;
        return;
    }
    pthread_t th;
    if (pthread_create(&th, 0, audio_thread, 0) != 0) {
        applog("audio: could not start the audio thread");
        remove(AUDIO_MARKER);
        g_audio_state = RB_AUDIO_FAILED;
        return;
    }
    pthread_detach(th);
}

/* ---- the translated program, on its own thread so the screen keeps moving ---- */

static volatile int g_prog_state = RB_PROG_IDLE;
static volatile int g_prog_status;
static volatile int g_prog_ms;

static void *program_thread(void *arg) {
    (void)arg;
    double t = now_s();
    pthread_mutex_lock(&g_mu);
    g_out_n = 0;
    g_partial_n = 0;
    pthread_mutex_unlock(&g_mu);
    stage("program");
    applog("program: start");
    int status = rb_host_run(ASSET_DIR);
    g_prog_ms = (int)((now_s() - t) * 1000.0);
    g_prog_status = status;
    applog("program: ended with status %d after %d ms", status, g_prog_ms);
    stage("menu");
    g_prog_state = status == 0 ? RB_PROG_DONE : RB_PROG_FAILED;
    return 0;
}

static void start_program(void) {
    if (g_prog_state == RB_PROG_RUNNING) return;
    g_prog_state = RB_PROG_RUNNING;
    pthread_t th;
    int made = pthread_create(&th, 0, program_thread, 0);
    if (made != 0) {
        applog("program: could not start its thread (%d)", made);
        g_prog_status = made;
        g_prog_state = RB_PROG_FAILED;
        return;
    }
    pthread_detach(th);
}

/* ---- the screen ---- */

static int g_video = -1;
static void *g_fb[2];

static int open_video(void) {
    off_t phys = 0;
    int rc = sceKernelAllocateDirectMemory(0, (off_t)sceKernelGetDirectMemorySize(), TOTAL_BYTES, ALIGN, 3 /* write-combined */, &phys);
    if (rc != 0) {
        applog("video: direct memory refused (0x%x)", (unsigned)rc);
        return -1;
    }
    void *mem = 0;
    rc = sceKernelMapDirectMemory(&mem, TOTAL_BYTES, 0x33 /* CPU and GPU read and write */, 0, phys, ALIGN);
    if (rc != 0) {
        applog("video: mapping the framebuffers failed (0x%x)", (unsigned)rc);
        return -1;
    }
    g_video = sceVideoOutOpen(255 /* the system user */, 0, 0, 0);
    if (g_video < 0) {
        applog("video: sceVideoOutOpen failed (0x%x)", (unsigned)g_video);
        return -1;
    }
    g_fb[0] = mem;
    g_fb[1] = (uint8_t *)mem + BUFFER_BYTES;
    static uint8_t attribute[64] __attribute__((aligned(16)));
    memset(attribute, 0, sizeof attribute);
    sceVideoOutSetBufferAttribute(attribute, 0x80000000u /* 0xAARRGGBB */, 1 /* linear */, 0, W, H, W);
    rc = sceVideoOutSetFlipRate(g_video, 1); /* 30 a second: the screen is drawn by the CPU */
    if (rc < 0) applog("video: sceVideoOutSetFlipRate(1) returned 0x%x", (unsigned)rc);
    rc = sceVideoOutRegisterBuffers(g_video, 0, g_fb, 2, attribute);
    if (rc < 0) {
        applog("video: sceVideoOutRegisterBuffers failed (0x%x)", (unsigned)rc);
        return -1;
    }
    applog("video: %dx%d, 2 buffers, %u MiB of direct memory, handle %d", W, H, (unsigned)(TOTAL_BYTES >> 20), (int)g_video);
    return 0;
}

static void fill_info(RbInfo *in, int pads, float fps, float frame_ms, int mem_mib, double t) {
    pthread_mutex_lock(&g_mu);
    in->out_n = g_out_n;
    memcpy(in->out, g_out, sizeof in->out);
    in->log_n = g_ring_n;
    memcpy(in->log, g_ring, sizeof in->log);
    pthread_mutex_unlock(&g_mu);
    in->prog_state = g_prog_state;
    in->prog_status = g_prog_status;
    in->prog_ms = g_prog_ms;
    in->mem_mib = mem_mib;
    in->pads = pads;
    in->audio_state = g_audio_state;
    in->video_w = W;
    in->video_h = H;
    in->fps = fps;
    in->frame_ms = frame_ms;
    in->uptime_s = (int)(t - g_t0);
    snprintf(in->data_dir, sizeof in->data_dir, "%s", DATA_DIR);
    snprintf(in->last_start, sizeof in->last_start, "%s", g_last_start);
    if (g_music) rb_music_levels(g_music, in->levels);
}

int main(void) {
    g_t0 = now_s();
    make_dirs();
    read_last_stage();
    g_logf = fopen(BOOT_LOG, "w");
    chmod(BOOT_LOG, 0666);
    applog("RaspBerry %s: start (last start: %s)", APP_VERSION, g_last_start);
    stage("modules");
    load_system_modules();
    rb_write_sink = program_sink;

    static RbInfo info; /* large: not on the stack */
    memset(&info, 0, sizeof info);
    load_app_info(&info);
    applog("package: %s, %s, %s", info.title, info.title_id, info.kind == RB_KIND_GAME ? "game" : "self-test");

    stage("video");
    int mem_mib = (int)(sceKernelGetDirectMemorySize() >> 20);
    if (open_video() != 0) {
        stage("video-failed");
        applog("no picture is possible; the app stays open so the log can be read from the console's files");
        for (;;) sleep_ms(1000);
    }

    stage("pad");
    int have_pad = open_pad() == 0;

    stage("ui");
    RbUi *ui = rb_ui_create(W, H);
    static RbCanvas cv;
    cv.w = W;
    cv.h = H;
    cv.px = (uint32_t *)malloc(BUFFER_BYTES);
    if (!ui || !cv.px) {
        stage("ui-failed");
        applog("ui: out of memory");
        for (;;) sleep_ms(1000);
    }
    {
        char text[256];
        RbSettings *s = rb_ui_settings(ui);
        if (read_text(SETTINGS_FILE, text, sizeof text) >= 0) rb_settings_parse(s, text);
        applog("settings: music %d, volume %d, sounds %d, bubbles %d, language %s", s->music, s->volume, s->effects, s->particles, s->lang == RB_LANG_EN ? "en" : "pt");
    }

    stage("audio");
    start_audio();
    {
        const RbSettings *s = rb_ui_settings(ui);
        if (g_music) rb_music_config(g_music, s->music, s->effects, s->volume);
    }

    stage("menu");
    int back = 0, frames = 0, shown = 0;
    double last = now_s(), fps_t = last;
    float fps = 0.f, frame_ms = 0.f;
    for (;;) {
        double t0 = now_s();
        uint32_t buttons;
        int lx, ly;
        int pads = have_pad ? read_pad(&buttons, &lx, &ly) : (buttons = 0, lx = ly = 128, 0);
        float dt = (float)(t0 - last);
        last = t0;
        fill_info(&info, pads, fps, frame_ms, mem_mib, t0);
        rb_ui_update(ui, &info, buttons, lx, ly, dt);
        RbEvent ev;
        while (rb_ui_event(ui, &ev)) {
            if (ev.type == RB_EV_SOUND) {
                if (g_music) rb_music_sfx(g_music, ev.arg);
            } else if (ev.type == RB_EV_RUN) {
                start_program();
            } else if (ev.type == RB_EV_SETTINGS) {
                const RbSettings *s = rb_ui_settings(ui);
                if (g_music) rb_music_config(g_music, s->music, s->effects, s->volume);
                save_settings(s);
            }
        }
        rb_ui_draw(ui, &cv);
        while (sceVideoOutIsFlipPending(g_video) > 0) sleep_ms(1);
        memcpy(g_fb[back], cv.px, BUFFER_BYTES);
        sceVideoOutSubmitFlip(g_video, back, 1 /* wait for the vertical blank */, 0);
        back ^= 1;
        if (!shown) {
            shown = 1;
            sceSystemServiceHideSplashScreen();
            applog("the first frame is on the screen");
        }
        frames++;
        double t1 = now_s();
        frame_ms = (float)((t1 - t0) * 1000.0);
        if (t1 - fps_t >= 1.0) {
            fps = (float)frames / (float)(t1 - fps_t);
            frames = 0;
            fps_t = t1;
        }
    }
    /* no return here on purpose: the loop above never ends, and leaving main() is what crashed the first self-test package */
}
