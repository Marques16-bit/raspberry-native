/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * rb_gfx.c - see rb_gfx.h.
 */
#include "rb_gfx.h"

#include <string.h>

/* ---- maths without libm ---- */

float rb_sqrtf(float x) {
    if (x <= 0.f) return 0.f;
    uint32_t i;
    float y;
    memcpy(&i, &x, 4);
    i = 0x5f3759dfu - (i >> 1);
    memcpy(&y, &i, 4);
    y = y * (1.5f - 0.5f * x * y * y);
    y = y * (1.5f - 0.5f * x * y * y);
    y = y * (1.5f - 0.5f * x * y * y);
    return x * y;
}

float rb_sinf(float x) {
    const float PI = 3.14159265f, TWO = 6.28318531f, HALF = 1.57079633f;
    float k = x / TWO + 0.5f;
    int n = (int)k;
    if ((float)n > k) n--;
    x -= TWO * (float)n; /* now in [-pi, pi) */
    if (x > HALF) x = PI - x;
    else if (x < -HALF) x = -PI - x;
    float x2 = x * x;
    return x * (1.f + x2 * (-1.f / 6.f + x2 * (1.f / 120.f + x2 * (-1.f / 5040.f + x2 * (1.f / 362880.f)))));
}

float rb_cosf(float x) { return rb_sinf(x + 1.57079633f); }

/* ---- colour ---- */

uint32_t rb_fade(uint32_t argb, float f) {
    f = rb_clampf(f, 0.f, 1.f);
    uint32_t a = (uint32_t)((float)(argb >> 24) * f + 0.5f);
    return (argb & 0x00FFFFFFu) | (a << 24);
}

uint32_t rb_mix(uint32_t a, uint32_t b, float t) {
    t = rb_clampf(t, 0.f, 1.f);
    uint32_t out = 0;
    for (int s = 0; s <= 24; s += 8) {
        float ca = (float)((a >> s) & 255), cb = (float)((b >> s) & 255);
        out |= (uint32_t)(ca + (cb - ca) * t + 0.5f) << s;
    }
    return out;
}

/* d over by s with coverage a (0..255) */
static inline uint32_t over(uint32_t d, uint32_t s, uint32_t a) {
    a += a >> 7; /* 0..256 */
    uint32_t rb = (((s & 0x00FF00FFu) * a + (d & 0x00FF00FFu) * (256 - a)) >> 8) & 0x00FF00FFu;
    uint32_t g = (((s & 0x0000FF00u) * a + (d & 0x0000FF00u) * (256 - a)) >> 8) & 0x0000FF00u;
    return 0xFF000000u | rb | g;
}

static inline void put(RbCanvas *c, int x, int y, uint32_t argb, uint32_t cov) {
    if ((unsigned)x >= (unsigned)c->w || (unsigned)y >= (unsigned)c->h) return;
    uint32_t a = ((argb >> 24) * cov + 127) / 255;
    if (!a) return;
    uint32_t *p = &c->px[(size_t)y * (size_t)c->w + (size_t)x];
    *p = a >= 255 ? (argb | 0xFF000000u) : over(*p, argb, a);
}

static void span(RbCanvas *c, int y, int x0, int x1, uint32_t argb, uint32_t cov) {
    if ((unsigned)y >= (unsigned)c->h) return;
    if (x0 < 0) x0 = 0;
    if (x1 > c->w) x1 = c->w;
    uint32_t a = ((argb >> 24) * cov + 127) / 255;
    if (x0 >= x1 || !a) return;
    uint32_t *p = &c->px[(size_t)y * (size_t)c->w];
    if (a >= 255) {
        uint32_t v = argb | 0xFF000000u;
        for (int x = x0; x < x1; x++) p[x] = v;
    } else {
        for (int x = x0; x < x1; x++) p[x] = over(p[x], argb, a);
    }
}

void rb_clear(RbCanvas *c, uint32_t argb) {
    uint32_t v = argb | 0xFF000000u;
    size_t n = (size_t)c->w * (size_t)c->h;
    for (size_t i = 0; i < n; i++) c->px[i] = v;
}

void rb_fill(RbCanvas *c, int x, int y, int w, int h, uint32_t argb) {
    for (int j = 0; j < h; j++) span(c, y + j, x, x + w, argb, 255);
}

void rb_vgradient(RbCanvas *c, int x, int y, int w, int h, uint32_t top, uint32_t bottom) {
    for (int j = 0; j < h; j++) span(c, y + j, x, x + w, rb_mix(top, bottom, h > 1 ? (float)j / (float)(h - 1) : 0.f), 255);
}

void rb_diag_gradient(RbCanvas *c, uint32_t tl, uint32_t br) {
    /* 256 steps along the diagonal; one lookup per pixel */
    uint32_t lut[256];
    for (int i = 0; i < 256; i++) lut[i] = rb_mix(tl, br, (float)i / 255.f) | 0xFF000000u;
    int w = c->w, h = c->h;
    for (int y = 0; y < h; y++) {
        uint32_t *p = &c->px[(size_t)y * (size_t)w];
        for (int x = 0; x < w; x++) {
            int t = (int)(((float)x / (float)w * 0.55f + (float)y / (float)h * 0.45f) * 255.f);
            p[x] = lut[t < 0 ? 0 : (t > 255 ? 255 : t)];
        }
    }
}

/* coverage (0..255) of a pixel centre at signed distance d from a shape's edge (negative inside) */
static inline uint32_t cover(float d) {
    float v = 0.5f - d;
    return v <= 0.f ? 0u : (v >= 1.f ? 255u : (uint32_t)(v * 255.f));
}

/* signed distance from the centre of pixel (px, py) to a rounded rectangle (negative inside) */
static inline float sd_round(float px, float py, float cx, float cy, float hw, float hh, float r) {
    float dx = px - cx, dy = py - cy;
    float qx = (dx < 0.f ? -dx : dx) - (hw - r), qy = (dy < 0.f ? -dy : dy) - (hh - r);
    if (qx > 0.f && qy > 0.f) return rb_sqrtf(qx * qx + qy * qy) - r;
    return (qx > qy ? qx : qy) - r;
}

static void round_rect_impl(RbCanvas *c, float x, float y, float w, float h, float r, uint32_t left, uint32_t right, int gradient) {
    if (w <= 0.f || h <= 0.f) return;
    float hw = w * 0.5f, hh = h * 0.5f, cx = x + hw, cy = y + hh;
    if (r > hw) r = hw;
    if (r > hh) r = hh;
    if (r < 0.f) r = 0.f;
    int y0 = (int)y, y1 = (int)(y + h + 0.999f), x0 = (int)x, x1 = (int)(x + w + 0.999f);
    if (y0 < 0) y0 = 0;
    if (y1 > c->h) y1 = c->h;
    int gx0 = (int)x, gw = x1 - gx0 > 1 ? x1 - gx0 - 1 : 1;
    for (int py = y0; py < y1; py++) {
        float fy = (float)py + 0.5f;
        float dy = fy - cy;
        float qy = (dy < 0.f ? -dy : dy) - (hh - r);
        if (!gradient && qy < -1.f && r >= 1.f) {
            /* a straight row: one soft pixel at each end and solid between */
            int sl = x0, sr = x1 - 1;
            put(c, sl, py, left, cover(x - ((float)sl + 0.5f)));
            put(c, sr, py, left, cover(((float)sr + 0.5f) - (x + w)));
            span(c, py, sl + 1, sr, left, 255);
            continue;
        }
        for (int px = x0; px < x1; px++) {
            if (px < 0 || px >= c->w) continue;
            uint32_t cov = cover(sd_round((float)px + 0.5f, fy, cx, cy, hw, hh, r));
            if (!cov) continue;
            put(c, px, py, gradient ? rb_mix(left, right, (float)(px - gx0) / (float)gw) : left, cov);
        }
    }
}

void rb_round_rect(RbCanvas *c, float x, float y, float w, float h, float r, uint32_t argb) {
    round_rect_impl(c, x, y, w, h, r, argb, argb, 0);
}

void rb_round_rect_gradient(RbCanvas *c, float x, float y, float w, float h, float r, uint32_t left, uint32_t right) {
    round_rect_impl(c, x, y, w, h, r, left, right, 1);
}

void rb_round_outline(RbCanvas *c, float x, float y, float w, float h, float r, float thick, uint32_t argb) {
    if (w <= 0.f || h <= 0.f) return;
    float hw = w * 0.5f, hh = h * 0.5f, cx = x + hw, cy = y + hh;
    if (r > hw) r = hw;
    if (r > hh) r = hh;
    int y0 = (int)y, y1 = (int)(y + h + 0.999f), x0 = (int)x, x1 = (int)(x + w + 0.999f);
    int band = (int)thick + 2;
    if (y0 < 0) y0 = 0;
    if (y1 > c->h) y1 = c->h;
    for (int py = y0; py < y1; py++) {
        float fy = (float)py + 0.5f;
        float dy = fy - cy;
        float qy = (dy < 0.f ? -dy : dy) - (hh - r);
        int straight = qy < -thick - 1.f; /* only the two side bands have anything on this row */
        for (int px = x0; px < x1; px++) {
            if (straight && px >= x0 + band && px < x1 - band) {
                px = x1 - band - 1;
                continue;
            }
            if (px < 0 || px >= c->w) continue;
            float d = sd_round((float)px + 0.5f, fy, cx, cy, hw, hh, r);
            float ad = d < 0.f ? -d : d;
            put(c, px, py, argb, cover(ad - thick * 0.5f));
        }
    }
}

void rb_disc(RbCanvas *c, float cx, float cy, float r, uint32_t argb) {
    int y0 = (int)(cy - r - 1.f), y1 = (int)(cy + r + 2.f);
    int bx0 = (int)(cx - r - 1.f), bx1 = (int)(cx + r + 2.f);
    float ri = r - 1.f;
    for (int py = y0; py < y1; py++) {
        if (py < 0 || py >= c->h) continue;
        float dy = (float)py + 0.5f - cy;
        float in2 = ri > 0.f ? ri * ri - dy * dy : -1.f;
        int sx0 = bx1, sx1 = bx1; /* the solid part of the row, [sx0, sx1) */
        if (in2 > 0.f) {
            float half = rb_sqrtf(in2);
            sx0 = (int)(cx - half + 0.5f);
            sx1 = (int)(cx + half + 0.5f);
            if (sx1 <= sx0) sx0 = sx1 = bx1;
        }
        for (int px = bx0; px < bx1; px++) {
            if (px >= sx0 && px < sx1) {
                span(c, py, px, sx1, argb, 255);
                px = sx1 - 1;
                continue;
            }
            float dx = (float)px + 0.5f - cx;
            float d2 = dx * dx + dy * dy;
            if (d2 > (r + 1.f) * (r + 1.f)) continue;
            put(c, px, py, argb, cover(rb_sqrtf(d2) - r));
        }
    }
}

void rb_ring(RbCanvas *c, float cx, float cy, float r, float thick, uint32_t argb) {
    float out = r + thick * 0.5f + 1.f;
    int y0 = (int)(cy - out), y1 = (int)(cy + out + 1.f), x0 = (int)(cx - out), x1 = (int)(cx + out + 1.f);
    for (int py = y0; py < y1; py++) {
        if (py < 0 || py >= c->h) continue;
        float dy = (float)py + 0.5f - cy;
        for (int px = x0; px < x1; px++) {
            float dx = (float)px + 0.5f - cx;
            float d = rb_sqrtf(dx * dx + dy * dy) - r;
            float ad = d < 0.f ? -d : d;
            put(c, px, py, argb, cover(ad - thick * 0.5f));
        }
    }
}

static uint8_t glow_lut[256];
static int glow_ready;

void rb_glow(RbCanvas *c, float cx, float cy, float r, uint32_t argb) {
    if (!glow_ready) {
        for (int i = 0; i < 256; i++) {
            float t = rb_sqrtf((float)i / 255.f); /* distance / r */
            float v = 1.f - t;
            glow_lut[i] = (uint8_t)(v * v * 255.f);
        }
        glow_ready = 1;
    }
    int y0 = (int)(cy - r), y1 = (int)(cy + r) + 1, x0 = (int)(cx - r), x1 = (int)(cx + r) + 1;
    if (y0 < 0) y0 = 0;
    if (y1 > c->h) y1 = c->h;
    if (x0 < 0) x0 = 0;
    if (x1 > c->w) x1 = c->w;
    float inv = 255.f / (r * r);
    uint32_t a0 = argb >> 24;
    for (int py = y0; py < y1; py++) {
        float dy = (float)py + 0.5f - cy;
        uint32_t *row = &c->px[(size_t)py * (size_t)c->w];
        for (int px = x0; px < x1; px++) {
            float dx = (float)px + 0.5f - cx;
            int idx = (int)((dx * dx + dy * dy) * inv);
            if (idx > 255) continue;
            uint32_t a = (glow_lut[idx] * a0) / 255u;
            if (a) row[px] = over(row[px], argb, a);
        }
    }
}

void rb_shadow(RbCanvas *c, float x, float y, float w, float h, float r, float spread, uint32_t argb) {
    const int layers = 6;
    for (int i = layers; i >= 1; i--) {
        float g = spread * (float)i / (float)layers;
        rb_round_rect(c, x - g, y - g + spread * 0.35f, w + 2.f * g, h + 2.f * g, r + g, rb_fade(argb, 0.16f / (float)i * 1.4f));
    }
}

void rb_line(RbCanvas *c, float x0, float y0, float x1, float y1, float thick, uint32_t argb) {
    float dx = x1 - x0, dy = y1 - y0;
    float len = rb_sqrtf(dx * dx + dy * dy);
    if (len < 0.001f) { rb_disc(c, x0, y0, thick * 0.5f, argb); return; }
    float nx = -dy / len, ny = dx / len; /* unit normal */
    float minx = x0 < x1 ? x0 : x1, maxx = x0 > x1 ? x0 : x1, miny = y0 < y1 ? y0 : y1, maxy = y0 > y1 ? y0 : y1;
    float t2 = thick * 0.5f;
    for (int py = (int)(miny - t2 - 1.f); py < (int)(maxy + t2 + 2.f); py++) {
        for (int px = (int)(minx - t2 - 1.f); px < (int)(maxx + t2 + 2.f); px++) {
            float qx = (float)px + 0.5f - x0, qy = (float)py + 0.5f - y0;
            float along = (qx * dx + qy * dy) / len;
            if (along < 0.f) along = 0.f;
            else if (along > len) along = len;
            float ex = qx - dx / len * along, ey = qy - dy / len * along;
            (void)nx;
            (void)ny;
            float d = rb_sqrtf(ex * ex + ey * ey) - t2;
            put(c, px, py, argb, cover(d));
        }
    }
}

void rb_tri(RbCanvas *c, float x0, float y0, float x1, float y1, float x2, float y2, uint32_t argb) {
    float area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0);
    if (area == 0.f) return;
    float sgn = area > 0.f ? 1.f : -1.f;
    float xs[3] = {x0, x1, x2}, ys[3] = {y0, y1, y2};
    float minx = x0, maxx = x0, miny = y0, maxy = y0;
    float len[3], ex[3], ey[3];
    for (int i = 0; i < 3; i++) {
        if (xs[i] < minx) minx = xs[i];
        if (xs[i] > maxx) maxx = xs[i];
        if (ys[i] < miny) miny = ys[i];
        if (ys[i] > maxy) maxy = ys[i];
        int j = (i + 1) % 3;
        ex[i] = xs[j] - xs[i];
        ey[i] = ys[j] - ys[i];
        len[i] = rb_sqrtf(ex[i] * ex[i] + ey[i] * ey[i]);
        if (len[i] < 0.0001f) len[i] = 0.0001f;
    }
    for (int py = (int)miny - 1; py <= (int)maxy + 1; py++) {
        for (int px = (int)minx - 1; px <= (int)maxx + 1; px++) {
            float fx = (float)px + 0.5f, fy = (float)py + 0.5f;
            float d = -1e9f; /* signed distance, negative inside */
            for (int i = 0; i < 3; i++) {
                float e = sgn * ((fx - xs[i]) * ey[i] - (fy - ys[i]) * ex[i]) / len[i];
                if (e > d) d = e;
            }
            put(c, px, py, argb, cover(d));
        }
    }
}

void rb_vignette(RbCanvas *c, float strength) {
    int w = c->w, h = c->h;
    for (int y = 0; y < h; y++) {
        float fy = ((float)y / (float)h - 0.5f) * 2.f;
        uint32_t *row = &c->px[(size_t)y * (size_t)w];
        for (int x = 0; x < w; x++) {
            float fx = ((float)x / (float)w - 0.5f) * 2.f;
            float d = (fx * fx * 0.55f + fy * fy) * 0.5f; /* 0 centre .. ~0.78 corners */
            float a = d * d * strength;
            if (a > 0.004f) row[x] = over(row[x], 0xFF000000u, (uint32_t)(rb_clampf(a, 0.f, 1.f) * 255.f));
        }
    }
}

/* ---- text ---- */

static const RbGlyph *find_glyph(const RbFace *f, uint32_t cp) {
    int lo = 0, hi = f->count - 1;
    while (lo <= hi) {
        int mid = (lo + hi) / 2;
        uint32_t v = f->glyphs[mid].cp;
        if (v == cp) return &f->glyphs[mid];
        if (v < cp) lo = mid + 1;
        else hi = mid - 1;
    }
    return 0;
}

/* next code point of a UTF-8 string; bad bytes come out as '?' */
static uint32_t next_cp(const char **ps) {
    const unsigned char *s = (const unsigned char *)*ps;
    uint32_t cp = s[0];
    int n = 1;
    if (cp >= 0xF0 && (s[1] & 0xC0) == 0x80 && (s[2] & 0xC0) == 0x80 && (s[3] & 0xC0) == 0x80) {
        cp = ((cp & 7u) << 18) | ((s[1] & 63u) << 12) | ((s[2] & 63u) << 6) | (s[3] & 63u);
        n = 4;
    } else if (cp >= 0xE0 && (s[1] & 0xC0) == 0x80 && (s[2] & 0xC0) == 0x80) {
        cp = ((cp & 15u) << 12) | ((s[1] & 63u) << 6) | (s[2] & 63u);
        n = 3;
    } else if (cp >= 0xC0 && (s[1] & 0xC0) == 0x80) {
        cp = ((cp & 31u) << 6) | (s[1] & 63u);
        n = 2;
    } else if (cp >= 0x80) {
        cp = '?';
    }
    *ps += n;
    return cp;
}

static const RbGlyph *glyph_or_fallback(const RbFace *f, uint32_t cp) {
    const RbGlyph *g = find_glyph(f, cp);
    return g ? g : find_glyph(f, '?');
}

int rb_text_width(int face, const char *s) {
    const RbFace *f = &rb_faces[face];
    int w = 0;
    while (*s) {
        const RbGlyph *g = glyph_or_fallback(f, next_cp(&s));
        if (g) w += g->adv;
    }
    return w;
}

int rb_text_ascent(int face) { return rb_faces[face].ascent; }
int rb_text_height(int face) { return rb_faces[face].ascent + rb_faces[face].descent; }

void rb_text(RbCanvas *c, int face, int x, int y, const char *s, uint32_t argb) {
    const RbFace *f = &rb_faces[face];
    int base = y + f->ascent;
    uint32_t a0 = argb >> 24;
    if (!a0) return;
    while (*s) {
        const RbGlyph *g = glyph_or_fallback(f, next_cp(&s));
        if (!g) continue;
        if (g->w && g->h) {
            const unsigned char *src = f->pix + g->off;
            int gx = x + g->xo, gy = base + g->yo;
            for (int j = 0; j < g->h; j++) {
                int py = gy + j;
                int rowbase = j * g->w;
                if ((unsigned)py >= (unsigned)c->h) continue;
                uint32_t *row = &c->px[(size_t)py * (size_t)c->w];
                for (int i = 0; i < g->w; i++) {
                    int idx = rowbase + i;
                    unsigned nib = (idx & 1) ? (src[idx >> 1] & 15u) : (src[idx >> 1] >> 4);
                    if (!nib) continue;
                    int px = gx + i;
                    if ((unsigned)px >= (unsigned)c->w) continue;
                    uint32_t a = (nib * 17u * a0) / 255u;
                    row[px] = a >= 255u ? (argb | 0xFF000000u) : over(row[px], argb, a);
                }
            }
        }
        x += g->adv;
    }
}

void rb_text_shadow(RbCanvas *c, int face, int x, int y, const char *s, uint32_t argb) {
    rb_text(c, face, x + 2, y + 2, s, RB_ARGB(((argb >> 24) * 110u) / 255u, 0, 0, 0));
    rb_text(c, face, x, y, s, argb);
}

void rb_text_center(RbCanvas *c, int face, int x, int y, const char *s, uint32_t argb) {
    rb_text(c, face, x - rb_text_width(face, s) / 2, y, s, argb);
}

void rb_text_right(RbCanvas *c, int face, int x, int y, const char *s, uint32_t argb) {
    rb_text(c, face, x - rb_text_width(face, s), y, s, argb);
}

void rb_text_fit(int face, const char *s, int maxw, char *out, int outsize) {
    if (outsize <= 0) return;
    if (rb_text_width(face, s) <= maxw) {
        strncpy(out, s, (size_t)outsize - 1);
        out[outsize - 1] = 0;
        return;
    }
    const RbFace *f = &rb_faces[face];
    const RbGlyph *dots = find_glyph(f, '.');
    int dots_w = dots ? dots->adv * 3 : 0;
    int w = 0, n = 0;
    const char *p = s;
    while (*p) {
        const char *q = p;
        const RbGlyph *g = glyph_or_fallback(f, next_cp(&q));
        int adv = g ? g->adv : 0;
        if (w + adv + dots_w > maxw || n + (int)(q - p) + 4 > outsize) break;
        w += adv;
        n += (int)(q - p);
        p = q;
    }
    memcpy(out, s, (size_t)n);
    out[n] = 0;
    if (n + 3 < outsize) strcat(out, "...");
}

int rb_text_wrap(RbCanvas *c, int face, int x, int y, int maxw, int line_h, int maxlines, const char *s, uint32_t argb) {
    char line[256];
    int lines = 0;
    const char *p = s;
    while (*p && lines < maxlines) {
        int n = 0, last_space = -1, w = 0;
        const RbFace *f = &rb_faces[face];
        const char *q = p;
        while (*q && *q != '\n') {
            const char *r = q;
            uint32_t cp = next_cp(&r);
            const RbGlyph *g = glyph_or_fallback(f, cp);
            int adv = g ? g->adv : 0;
            if (w + adv > maxw && n > 0) break;
            if (cp == ' ') last_space = (int)(q - p);
            if ((int)(r - p) >= (int)sizeof line - 1) break;
            w += adv;
            q = r;
            n = (int)(q - p);
        }
        int cut = n;
        if (*q && *q != '\n' && last_space > 0) cut = last_space; /* break at the last space */
        memcpy(line, p, (size_t)cut);
        line[cut] = 0;
        if (c) rb_text(c, face, x, y + lines * line_h, line, argb);
        lines++;
        p += cut;
        if (*p == ' ') p++;
        else if (*p == '\n') p++;
    }
    return lines;
}

/* ---- the marks ---- */

void rb_pad_glyph(RbCanvas *c, int kind, float cx, float cy, float r, float alpha) {
    static const uint32_t tint[4] = {RB_RGB(120, 160, 255), RB_RGB(255, 110, 120), RB_RGB(236, 130, 220), RB_RGB(90, 216, 170)};
    uint32_t col = tint[kind & 3];
    rb_disc(c, cx, cy, r, rb_fade(RB_RGB(14, 10, 28), 0.85f * alpha));
    rb_ring(c, cx, cy, r - 1.f, 2.f, rb_fade(col, 0.55f * alpha));
    float s = r * 0.46f, t = r * 0.14f;
    uint32_t g = rb_fade(col, alpha);
    if (kind == 0) { /* cross */
        rb_line(c, cx - s, cy - s, cx + s, cy + s, t * 2.f, g);
        rb_line(c, cx - s, cy + s, cx + s, cy - s, t * 2.f, g);
    } else if (kind == 1) { /* circle */
        rb_ring(c, cx, cy, s * 1.05f, t * 2.f, g);
    } else if (kind == 2) { /* square */
        rb_round_outline(c, cx - s, cy - s, s * 2.f, s * 2.f, 1.f, t * 2.f, g);
    } else { /* triangle */
        float h = s * 1.1f;
        rb_line(c, cx, cy - h, cx + h, cy + h * 0.8f, t * 2.f, g);
        rb_line(c, cx + h, cy + h * 0.8f, cx - h, cy + h * 0.8f, t * 2.f, g);
        rb_line(c, cx - h, cy + h * 0.8f, cx, cy - h, t * 2.f, g);
    }
}

void rb_berry(RbCanvas *c, float cx, float cy, float r) {
    static const int rows[9] = {3, 4, 5, 4, 5, 4, 3, 2, 1}; /* drupelets per row, top to bottom */
    const uint32_t light = RB_RGB(255, 96, 140), dark = RB_RGB(150, 14, 72);
    float dy = r * 1.62f;
    float top = cy - dy * 4.f;
    float ymin = top, ymax = top + dy * 8.f;
    /* soft glow behind */
    rb_glow(c, cx, cy, r * 9.f, RB_ARGB(70, 255, 70, 130));
    for (int i = 0; i < 9; i++) {
        float y = top + (float)i * dy;
        for (int k = 0; k < rows[i]; k++) {
            float x = cx + ((float)k - (float)(rows[i] - 1) / 2.f) * r * 1.98f;
            float t = ((y - ymin) / (ymax - ymin)) * 0.65f + (x - (cx - 4.f * r)) / (8.f * r) * 0.35f;
            uint32_t col = rb_mix(light, dark, rb_clampf(t, 0.f, 1.f));
            rb_disc(c, x, y, r, RB_RGB(90, 6, 44));
            rb_disc(c, x, y, r * 0.92f, col);
            rb_disc(c, x - r * 0.30f, y - r * 0.47f, r * 0.30f, RB_ARGB(150, 255, 235, 240));
            rb_disc(c, x + r * 0.16f, y + r * 0.48f, r * 0.16f, RB_ARGB(70, 60, 0, 30));
        }
    }
    /* leaves and stem */
    float sx = cx, sy = top - r * 0.9f;
    static const float ang[5] = {-62.f, -118.f, -90.f, -38.f, -142.f};
    static const float len[5] = {2.6f, 2.6f, 2.0f, 2.0f, 2.0f};
    for (int i = 0; i < 5; i++) {
        float a = ang[i] * 3.14159265f / 180.f;
        float ex = sx + rb_cosf(a) * r * len[i], ey = sy + rb_sinf(a) * r * len[i] * 0.62f;
        /* a leaf as a thick tapered line: three strokes */
        rb_line(c, sx, sy, ex, ey, r * 0.95f, RB_RGB(40, 130, 70));
        rb_line(c, sx, sy, ex, ey, r * 0.70f, RB_RGB(74, 190, 110));
        rb_line(c, sx + (ex - sx) * 0.25f, sy + (ey - sy) * 0.25f, ex, ey, r * 0.28f, RB_ARGB(120, 190, 255, 200));
    }
    rb_line(c, sx, sy + r * 0.2f, sx + r * 0.2f, sy - r * 1.5f, r * 0.28f, RB_RGB(60, 150, 80));
}
