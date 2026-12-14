/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * rb_font.h - the baked lettering of the PS4 app (rb_font_data.c, made by tools/make_font.py).
 */
#ifndef RB_FONT_H
#define RB_FONT_H

#include <stdint.h>

typedef struct RbGlyph {
    uint32_t cp;      /* Unicode code point; the table is sorted by it */
    uint8_t w, h;     /* bitmap size in pixels */
    int8_t xo, yo;    /* bitmap's top-left corner relative to the pen on the baseline (yo is negative above it) */
    uint8_t adv;      /* pen advance */
    uint32_t off;     /* byte offset of the bitmap in the face's coverage data: 4 bits per pixel, rows packed, high nibble first */
} RbGlyph;

typedef struct RbFace {
    const char *name;
    int px, ascent, descent;
    int count;
    const RbGlyph *glyphs;
    const unsigned char *pix;
} RbFace;

enum { RB_FACE_SMALL, RB_FACE_BODY, RB_FACE_BOLD, RB_FACE_TITLE, RB_FACE_BRAND, RB_FACE_MONO, RB_FACE_COUNT };
extern const RbFace rb_faces[RB_FACE_COUNT];

#endif
