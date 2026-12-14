/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * rb_gfx.h - the PS4 app's software drawing: a pixel canvas, shapes with soft edges, glows, text from the baked font.
 *
 * Pixels are 0xAARRGGBB with the canvas always opaque; a colour's alpha says how much of it is laid over what is there.
 * Nothing here calls the C maths library (the shapes use a fast square root and a polynomial sine) and nothing calls the
 * console, so the same file is built for the PS4 and for the PC test that draws frames into pictures.
 */
#ifndef RB_GFX_H
#define RB_GFX_H

#include <stdint.h>
#include "rb_font.h"

typedef struct RbCanvas {
    uint32_t *px;
    int w, h;
} RbCanvas;

#define RB_ARGB(a, r, g, b) ((uint32_t)(((uint32_t)(a) << 24) | ((uint32_t)(r) << 16) | ((uint32_t)(g) << 8) | (uint32_t)(b)))
#define RB_RGB(r, g, b) RB_ARGB(255, r, g, b)

float rb_sqrtf(float x);
float rb_sinf(float x);
float rb_cosf(float x);
static inline float rb_clampf(float v, float lo, float hi) { return v < lo ? lo : (v > hi ? hi : v); }
static inline float rb_lerpf(float a, float b, float t) { return a + (b - a) * t; }
static inline float rb_smooth(float t) { t = rb_clampf(t, 0.f, 1.f); return t * t * (3.f - 2.f * t); }

/* the colour with its alpha multiplied by f (0..1) */
uint32_t rb_fade(uint32_t argb, float f);
/* mix two colours (alpha too) */
uint32_t rb_mix(uint32_t a, uint32_t b, float t);

void rb_clear(RbCanvas *c, uint32_t argb);
void rb_fill(RbCanvas *c, int x, int y, int w, int h, uint32_t argb);
void rb_vgradient(RbCanvas *c, int x, int y, int w, int h, uint32_t top, uint32_t bottom);
/* a diagonal gradient over the whole canvas: tl at the top left corner, br at the bottom right one */
void rb_diag_gradient(RbCanvas *c, uint32_t tl, uint32_t br);
void rb_round_rect(RbCanvas *c, float x, float y, float w, float h, float r, uint32_t argb);
void rb_round_rect_gradient(RbCanvas *c, float x, float y, float w, float h, float r, uint32_t left, uint32_t right);
void rb_round_outline(RbCanvas *c, float x, float y, float w, float h, float r, float thick, uint32_t argb);
void rb_disc(RbCanvas *c, float cx, float cy, float r, uint32_t argb);
void rb_ring(RbCanvas *c, float cx, float cy, float r, float thick, uint32_t argb);
/* a soft round glow: full colour at the centre, nothing at radius r */
void rb_glow(RbCanvas *c, float cx, float cy, float r, uint32_t argb);
/* soft shadow under a round rect (a few translucent layers) */
void rb_shadow(RbCanvas *c, float x, float y, float w, float h, float r, float spread, uint32_t argb);
/* a filled triangle with soft edges */
void rb_tri(RbCanvas *c, float x0, float y0, float x1, float y1, float x2, float y2, uint32_t argb);
void rb_line(RbCanvas *c, float x0, float y0, float x1, float y1, float thick, uint32_t argb);
/* a darkening at the corners of the canvas */
void rb_vignette(RbCanvas *c, float strength);

/* text: the pen's y is the TOP of the line (the baseline is y + ascent). Strings are UTF-8. */
int rb_text_width(int face, const char *s);
int rb_text_ascent(int face);
int rb_text_height(int face);
void rb_text(RbCanvas *c, int face, int x, int y, const char *s, uint32_t argb);
void rb_text_shadow(RbCanvas *c, int face, int x, int y, const char *s, uint32_t argb);
/* centred on x */
void rb_text_center(RbCanvas *c, int face, int x, int y, const char *s, uint32_t argb);
/* right edge at x */
void rb_text_right(RbCanvas *c, int face, int x, int y, const char *s, uint32_t argb);
/* the longest start of s that fits in maxw, with "..." when it was cut; written into out (outsize bytes) */
void rb_text_fit(int face, const char *s, int maxw, char *out, int outsize);
/* wraps s on spaces and '\n' into lines of at most maxw pixels; returns the number of lines drawn (stops after maxlines) */
int rb_text_wrap(RbCanvas *c, int face, int x, int y, int maxw, int line_h, int maxlines, const char *s, uint32_t argb);

/* the four PlayStation button faces, drawn as shapes: kind 0 cross, 1 circle, 2 square, 3 triangle; r is the badge radius */
void rb_pad_glyph(RbCanvas *c, int kind, float cx, float cy, float r, float alpha);

/* the berry mark of the cover: drupelets, leaves and stem, in a box of about 8.2r by 15.4r centred on (cx, cy) */
void rb_berry(RbCanvas *c, float cx, float cy, float r);

#endif
