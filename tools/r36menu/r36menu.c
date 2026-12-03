/* r36menu: list menu for the R36S minimal OS. SDL2 + GLES2 (KMSDRM on the console, desktop GL on the Mac test).
 * Systems list and games list, read from the real EmulationStation config (es_systems.cfg).
 * Animation: only position, alpha and scale of textured quads, ease-out cubic-bezier(0.23,1,0.32,1), retargeted from the current value.
 * Launch: the menu frees the screen and the gamepad, then REPLACES itself (exec) with "bash -c '<game command>; exec r36menu'".
 *   So no memory of the menu stays while the game runs, and the menu comes back when the game ends.
 * Env (all optional): R36_ROOT (default /roms), R36_ROOT2 (default /roms2), R36_CFG, R36_ES_SETTINGS, R36_LOG, R36_SCRIPT_PATH,
 *   R36_SCRIPT (Mac test: scripted input, see run_script), R36_RESUME (set by the menu itself). */
#include <SDL.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <math.h>
#include <dirent.h>
#include <unistd.h>
#include <limits.h>
#include <time.h>
#include <sys/stat.h>
#include <sys/wait.h>
#ifdef __APPLE__
#include <OpenGL/gl.h>
#define GLSL_HEAD ""
#else
#include <SDL_opengles2.h>
#define GLSL_HEAD "precision mediump float;\n"
#endif
#define STB_IMAGE_IMPLEMENTATION
#define STBI_ONLY_PNG
#define STBI_ONLY_JPEG
#define STBI_NO_LINEAR
#define STBI_NO_HDR
#define STBI_NO_GIF
#include "stb_image.h"
#include "font8x8_basic.h"

#define W 640
#define H 480
#define VERSION "r36menu-v1"
#define LX 12            /* list left */
#define LW 400           /* list width */
#define LY 64            /* list top */
#define RH 30            /* row height */
#define VIS 11           /* visible rows */
#define AX 424           /* art box left */
#define AY 64
#define AW 200
#define AH 200
#define SLIDE_PX 160.0
#define DUR_LIST 180.0
#define DUR_SLIDE 200.0
#define DUR_ART 150.0
#define DUR_LAUNCH 120.0

/* ---------------- logging ---------------- */
static FILE *lf; static int evlines;
#define LOG(...) do { fprintf(stderr, __VA_ARGS__); fputc(10, stderr); if (lf) { fprintf(lf, __VA_ARGS__); fputc(10, lf); fflush(lf); } } while (0)
#define EV(...) do { if (evlines++ < 200) LOG(__VA_ARGS__); } while (0)

/* ---------------- easing and animation ---------------- */
static double bez(double a, double b, double t) { double u = 1 - t; return 3*u*u*t*a + 3*u*t*t*b + t*t*t; }
static double ease(double x) { /* cubic-bezier(0.23,1,0.32,1) */
    if (x <= 0) return 0;
    if (x >= 1) return 1;
    double lo = 0, hi = 1, t = x;
    for (int i = 0; i < 20; i++) { t = (lo + hi) / 2; if (bez(0.23, 0.32, t) < x) lo = t; else hi = t; }
    return bez(1, 1, t);
}
typedef struct { double from, to, t0, dur; } Anim;
static double aval(const Anim *a, double now) { return a->from + (a->to - a->from) * ease((now - a->t0) / a->dur); }
static int adone(const Anim *a, double now) { return now - a->t0 >= a->dur; }
static void aset(Anim *a, double to, double now, double dur) { a->from = aval(a, now); a->to = to; a->t0 = now; a->dur = dur; } /* retarget */
static void ainit(Anim *a, double v) { a->from = a->to = v; a->t0 = -1e9; a->dur = 1; }

/* ---------------- data ---------------- */
typedef struct { char *name, *path; } Game;
typedef struct { char *name, *full, *cmd, *emu, *core, *gov, *exts; char *sub; Game *g; int ng, cap; unsigned hue; } Sys;
static Sys *sys; static int nsys;
static const char *root1, *root2;

static char *sdup(const char *s) { return strdup(s ? s : ""); }
static void xml_dec(char *s) {
    static const struct { const char *a; char c; } t[] = {{"&amp;",'&'},{"&lt;",'<'},{"&gt;",'>'},{"&quot;",'"'},{"&apos;",'\''}};
    char *o = s;
    while (*s) {
        int hit = 0;
        if (*s == '&') for (int i = 0; i < 5; i++) { size_t n = strlen(t[i].a); if (!strncmp(s, t[i].a, n)) { *o++ = t[i].c; s += n; hit = 1; break; } }
        if (!hit) *o++ = *s++;
    }
    *o = 0;
}
/* text between <tag> and </tag> inside [b,e); returns malloc'd copy or NULL */
static char *tag(const char *b, const char *e, const char *name) {
    char o[64], c[64]; snprintf(o, sizeof o, "<%s>", name); snprintf(c, sizeof c, "</%s>", name);
    const char *p = strstr(b, o); if (!p || p >= e) return NULL;
    p += strlen(o); const char *q = strstr(p, c); if (!q || q > e) return NULL;
    char *r = strndup(p, q - p); xml_dec(r); return r;
}
static char *readfile(const char *p, long *n) {
    FILE *f = fopen(p, "rb"); if (!f) return NULL;
    fseek(f, 0, SEEK_END); long z = ftell(f); fseek(f, 0, SEEK_SET);
    char *b = malloc(z + 1); if (fread(b, 1, z, f) != (size_t)z) { fclose(f); free(b); return NULL; } b[z] = 0; fclose(f);
    if (n) *n = z; return b;
}
static char *es_settings;
/* value of <string name="KEY" value="..."/> in es_settings.cfg */
static char *setting(const char *key) {
    if (!es_settings) return NULL;
    char k[128]; snprintf(k, sizeof k, "name=\"%s\" value=\"", key);
    char *p = strstr(es_settings, k); if (!p) return NULL;
    p += strlen(k); char *q = strchr(p, '"'); if (!q) return NULL;
    char *r = strndup(p, q - p); xml_dec(r); if (!*r) { free(r); return NULL; } return r;
}
static int cmpgame(const void *a, const void *b) { return strcasecmp(((const Game*)a)->name, ((const Game*)b)->name); }
static int ext_ok(const char *exts, const char *file) {
    const char *d = strrchr(file, '.'); if (!d) return 0;
    size_t dl = strlen(d); const char *p = exts;
    while (*p) {
        while (*p == ' ' || *p == '\t' || *p == '\n') p++;
        const char *s = p; while (*p && *p != ' ' && *p != '\t' && *p != '\n') p++;
        if ((size_t)(p - s) == dl && !strncasecmp(s, d, dl)) return 1;
    }
    return 0;
}
static void scan_dir(Sys *s, const char *root) {
    char dir[PATH_MAX]; snprintf(dir, sizeof dir, "%s/%s", root, s->sub);
    DIR *d = opendir(dir); if (!d) return;
    struct dirent *e;
    while ((e = readdir(d))) {
        if (e->d_name[0] == '.' || !ext_ok(s->exts, e->d_name)) continue;
        char p[PATH_MAX]; snprintf(p, sizeof p, "%s/%s", dir, e->d_name);
        struct stat st; if (stat(p, &st) || S_ISDIR(st.st_mode)) continue;
        if (s->ng == s->cap) { s->cap = s->cap ? s->cap * 2 : 64; s->g = realloc(s->g, s->cap * sizeof(Game)); }
        char *nm = sdup(e->d_name); char *dot = strrchr(nm, '.'); if (dot) *dot = 0;
        s->g[s->ng].name = nm; s->g[s->ng].path = sdup(p); s->ng++;
    }
    closedir(d);
}
static unsigned hash(const char *s) { unsigned h = 5381; while (*s) h = h * 33 + (unsigned char)*s++; return h; }
static void load_systems(const char *cfgpath) {
    char *cfg = readfile(cfgpath, NULL);
    if (!cfg) { LOG("cfg: cannot read %s", cfgpath); return; }
    char *p = cfg; int total = 0;
    while ((p = strstr(p, "<system>"))) {
        char *e = strstr(p, "</system>"); if (!e) break;
        total++;
        Sys s = {0};
        s.name = tag(p, e, "name"); s.full = tag(p, e, "fullname"); char *path = tag(p, e, "path");
        s.exts = tag(p, e, "extension"); s.cmd = tag(p, e, "command");
        if (s.name && s.exts && s.cmd && path) {
            /* folder below /roms or /roms2: "/roms/gba/" -> "gba" */
            const char *q = path; if (!strncmp(q, "/roms2/", 7)) q += 7; else if (!strncmp(q, "/roms/", 6)) q += 6; else if (*q == '/') q++;
            s.sub = sdup(q); size_t l = strlen(s.sub); while (l && s.sub[l-1] == '/') s.sub[--l] = 0;
            if (!s.full) s.full = sdup(s.name);
            /* emulator and core: user setting, else the first listed (what EmulationStation does) */
            char k[128]; snprintf(k, sizeof k, "%s.emulator", s.name); s.emu = setting(k);
            snprintf(k, sizeof k, "%s.core", s.name); s.core = setting(k);
            snprintf(k, sizeof k, "%s.governor", s.name); s.gov = setting(k);
            if (!s.gov) s.gov = setting("DefaultGovernor");
            if (!s.gov) s.gov = sdup("performance");
            char *em = strstr(p, "<emulator name=\"");
            if (em && em < e) {
                char *eend = strstr(em, "</emulator>"); if (!eend || eend > e) eend = e;
                if (!s.emu) { char *a = em + 16, *b = strchr(a, '"'); if (b) s.emu = strndup(a, b - a); }
                if (!s.core) {
                    /* first core of the chosen emulator */
                    char m[160]; snprintf(m, sizeof m, "<emulator name=\"%s\"", s.emu ? s.emu : "");
                    char *pe = strstr(p, m);
                    if (pe && pe < e) { char *pend = strstr(pe, "</emulator>"); if (!pend || pend > e) pend = e; s.core = tag(pe, pend, "core"); }
                }
            }
            if (!s.emu) s.emu = sdup(""); if (!s.core) s.core = sdup("");
            if (s.sub[0]) {
                scan_dir(&s, root1); if (root2 && root2[0]) scan_dir(&s, root2);
            }
            if (s.ng > 0) {
                qsort(s.g, s.ng, sizeof(Game), cmpgame);
                s.hue = hash(s.name) % 360;
                sys = realloc(sys, (nsys + 1) * sizeof(Sys)); sys[nsys++] = s;
            }
        }
        free(path);
        p = e + 9;
    }
    LOG("cfg: %s: %d systems in file, %d with games", cfgpath, total, nsys);
    /* cfg stays allocated: strings in Sys are copies, but free is not needed (menu is short-lived) */
    free(cfg);
}

/* ---------------- drawing ---------------- */
typedef struct { float x, y, u, v; unsigned char r, g, b, a; } Vtx;
#define MAXV 24000
static Vtx vb[MAXV]; static int nv;
static GLuint prog, atlas;
static GLint uRes;
#define AT_W 128
#define AT_H 72
static int dw = W, dh = H;

static GLuint sh(GLenum t, const char *s) {
    GLuint o = glCreateShader(t); glShaderSource(o, 1, &s, 0); glCompileShader(o);
    GLint ok; glGetShaderiv(o, GL_COMPILE_STATUS, &ok);
    if (!ok) { char b[512]; glGetShaderInfoLog(o, 512, 0, b); LOG("shader: %s", b); exit(1); }
    return o;
}
static void make_tex_params(GLenum filt) {
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, filt); glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, filt);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE); glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
}
static void init_gl(void) {
    prog = glCreateProgram();
    glAttachShader(prog, sh(GL_VERTEX_SHADER,
        "attribute vec2 p; attribute vec2 t; attribute vec4 c; uniform vec2 res; varying vec2 uv; varying vec4 col;\n"
        "void main(){ uv = t; col = c; gl_Position = vec4(p.x / res.x * 2.0 - 1.0, 1.0 - p.y / res.y * 2.0, 0.0, 1.0); }"));
    glAttachShader(prog, sh(GL_FRAGMENT_SHADER, GLSL_HEAD
        "uniform sampler2D s; varying vec2 uv; varying vec4 col;\n"
        "void main(){ gl_FragColor = texture2D(s, uv) * col; }"));
    glBindAttribLocation(prog, 0, "p"); glBindAttribLocation(prog, 1, "t"); glBindAttribLocation(prog, 2, "c");
    glLinkProgram(prog); glUseProgram(prog);
    uRes = glGetUniformLocation(prog, "res"); glUniform2f(uRes, W, H);
    glEnableVertexAttribArray(0); glEnableVertexAttribArray(1); glEnableVertexAttribArray(2);
    glEnable(GL_BLEND); glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA); /* premultiplied alpha */
    /* font atlas: 16x8 glyphs of 8x8 (ASCII 0-127), plus a white block at row 64 */
    static unsigned char px[AT_W * AT_H * 4]; memset(px, 0, sizeof px);
    for (int ch = 0; ch < 128; ch++) for (int y = 0; y < 8; y++) for (int x = 0; x < 8; x++)
        if ((font8x8_basic[ch][y] >> x) & 1) { int o = ((ch / 16 * 8 + y) * AT_W + ch % 16 * 8 + x) * 4; px[o] = px[o+1] = px[o+2] = px[o+3] = 255; }
    for (int y = 64; y < 72; y++) for (int x = 0; x < 8; x++) { int o = (y * AT_W + x) * 4; px[o] = px[o+1] = px[o+2] = px[o+3] = 255; }
    glGenTextures(1, &atlas); glBindTexture(GL_TEXTURE_2D, atlas);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, AT_W, AT_H, 0, GL_RGBA, GL_UNSIGNED_BYTE, px);
    make_tex_params(GL_NEAREST);
}
static void flush(GLuint tex, GLenum filt) {
    if (!nv) return;
    glBindTexture(GL_TEXTURE_2D, tex);
    (void)filt;
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, sizeof(Vtx), &vb[0].x);
    glVertexAttribPointer(1, 2, GL_FLOAT, GL_FALSE, sizeof(Vtx), &vb[0].u);
    glVertexAttribPointer(2, 4, GL_UNSIGNED_BYTE, GL_TRUE, sizeof(Vtx), &vb[0].r);
    glDrawArrays(GL_TRIANGLES, 0, nv); nv = 0;
}
static unsigned char cb(float v) { return v <= 0 ? 0 : v >= 1 ? 255 : (unsigned char)(v * 255 + 0.5f); }
/* quad with texture rect (u0,v0)-(u1,v1) in 0..1, premultiplied colour (r,g,b are straight, a is opacity) */
static void quad(float x, float y, float w, float h, float u0, float v0, float u1, float v1, float r, float g, float b, float a) {
    if (nv + 6 > MAXV || a <= 0.002f) return;
    unsigned char R = cb(r * a), G = cb(g * a), B = cb(b * a), A = cb(a);
    Vtx q[4] = {{x, y, u0, v0, R, G, B, A}, {x + w, y, u1, v0, R, G, B, A}, {x, y + h, u0, v1, R, G, B, A}, {x + w, y + h, u1, v1, R, G, B, A}};
    vb[nv++] = q[0]; vb[nv++] = q[1]; vb[nv++] = q[2]; vb[nv++] = q[1]; vb[nv++] = q[3]; vb[nv++] = q[2];
}
static void rect(float x, float y, float w, float h, float r, float g, float b, float a) {
    quad(x, y, w, h, 0.5f / AT_W, 66.0f / AT_H, 6.0f / AT_W, 70.0f / AT_H, r, g, b, a);
}
static void glyph(int x, int y, int sc, int ch, float r, float g, float b, float a) {
    if (ch < 32 || ch > 126) ch = '?';
    float u0 = (ch % 16 * 8) / (float)AT_W, v0 = (ch / 16 * 8) / (float)AT_H;
    quad((float)x, (float)y, 8.0f * sc, 8.0f * sc, u0, v0, u0 + 8.0f / AT_W, v0 + 8.0f / AT_H, r, g, b, a);
}
/* UTF-8 bytes above 127 become one '?' per sequence */
static int text(float fx, float fy, int sc, const char *s, int maxcols, float r, float g, float b, float a) {
    int x = (int)floorf(fx + 0.5f), y = (int)floorf(fy + 0.5f), n = 0, len = (int)strlen(s);
    for (int i = 0; i < len; i++) {
        unsigned char c = s[i];
        if (c >= 0x80) { if (c >= 0xC0) c = '?'; else continue; }
        if (maxcols > 0 && n >= maxcols) break;
        if (maxcols > 0 && n == maxcols - 2 && len - i > 2) { glyph(x + n * 8 * sc, y, sc, '.', r, g, b, a); glyph(x + (n + 1) * 8 * sc, y, sc, '.', r, g, b, a); n += 2; break; }
        if (c != ' ') glyph(x + n * 8 * sc, y, sc, c, r, g, b, a);
        n++;
    }
    return n;
}
static int textlen(const char *s) { int n = 0; for (; *s; s++) if ((unsigned char)*s < 0x80 || (unsigned char)*s >= 0xC0) n++; return n; }
static void hsv(unsigned hue, float s, float v, float *r, float *g, float *b) {
    float h = hue / 60.0f; int i = (int)h; float f = h - i, p = v * (1 - s), q = v * (1 - s * f), t = v * (1 - s * (1 - f));
    switch (i % 6) { case 0: *r=v;*g=t;*b=p; break; case 1: *r=q;*g=v;*b=p; break; case 2: *r=p;*g=v;*b=t; break;
                     case 3: *r=p;*g=q;*b=v; break; case 4: *r=t;*g=p;*b=v; break; default: *r=v;*g=p;*b=q; }
}

/* ---------------- art (only the selected game's picture is in memory) ---------------- */
static GLuint art_tex; static int art_w, art_h; static char *art_for;   /* art_for = path of game the texture belongs to */
static Anim art_fade;
static void art_free(void) { if (art_tex) { glDeleteTextures(1, &art_tex); art_tex = 0; } free(art_for); art_for = NULL; }
static char *art_find(const char *rom) {
    static const char *dirs[] = {"images/", "media/", "media/images/", "media/box2dfront/", "", NULL};
    static const char *sfx[] = {"-image", "", "-thumb", "-boxart", NULL};
    static const char *ext[] = {".png", ".jpg", ".jpeg", NULL};
    char dir[PATH_MAX], base[PATH_MAX]; const char *sl = strrchr(rom, '/'); if (!sl) return NULL;
    snprintf(dir, sizeof dir, "%.*s/", (int)(sl - rom), rom); snprintf(base, sizeof base, "%s", sl + 1);
    char *dot = strrchr(base, '.'); if (dot) *dot = 0;
    for (int d = 0; dirs[d]; d++) for (int s = 0; sfx[s]; s++) for (int e = 0; ext[e]; e++) {
        if (!dirs[d][0] && sfx[s][0]) continue; /* same folder: only <name>.png */
        char p[PATH_MAX]; snprintf(p, sizeof p, "%s%s%s%s%s", dir, dirs[d], base, sfx[s], ext[e]);
        if (access(p, R_OK) == 0) return sdup(p);
    }
    return NULL;
}
static int art_load(const char *rom) {
    art_free();
    art_for = sdup(rom);
    char *f = art_find(rom); if (!f) return 0;
    int w, h, n;
    if (!stbi_info(f, &w, &h, &n) || (long)w * h > 2000000L) { LOG("art: skip %s (%dx%d)", f, w, h); free(f); return 0; }
    unsigned char *px = stbi_load(f, &w, &h, &n, 4);
    if (!px) { LOG("art: decode failed %s: %s", f, stbi_failure_reason()); free(f); return 0; }
    /* shrink by an integer box filter so the texture is at most 256 px on the long side */
    int k = 1; while (w / k > 256 || h / k > 256) k++;
    int tw = w / k, th = h / k; unsigned char *o = malloc((size_t)tw * th * 4);
    for (int y = 0; y < th; y++) for (int x = 0; x < tw; x++) {
        unsigned s[4] = {0, 0, 0, 0};
        for (int j = 0; j < k; j++) for (int i = 0; i < k; i++) { unsigned char *q = px + (((size_t)y * k + j) * w + (size_t)x * k + i) * 4; for (int c = 0; c < 4; c++) s[c] += q[c]; }
        unsigned char *d = o + ((size_t)y * tw + x) * 4;
        for (int c = 0; c < 4; c++) d[c] = s[c] / (k * k);
        for (int c = 0; c < 3; c++) d[c] = d[c] * d[3] / 255; /* premultiply */
    }
    stbi_image_free(px);
    glGenTextures(1, &art_tex); glBindTexture(GL_TEXTURE_2D, art_tex);
    glPixelStorei(GL_UNPACK_ALIGNMENT, 4);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, tw, th, 0, GL_RGBA, GL_UNSIGNED_BYTE, o);
    make_tex_params(GL_LINEAR);
    free(o); art_w = tw; art_h = th;
    LOG("art: %s %dx%d -> %dx%d", f, w, h, tw, th);
    free(f); return 1;
}

/* ---------------- UI state ---------------- */
typedef struct { int mode; /* 0 systems, 1 games */ int si; int sel; Anim x, scr, bar; } Panel;
static Panel cur, out; static int have_out;
static Anim launch_fade, boot_fade; static int launching, launch_s, launch_g;
static double art_t_sel;       /* time of the last selection change in the current panel */

static int count_of(const Panel *p) { return p->mode == 0 ? nsys : sys[p->si].ng; }
static double scr_target(const Panel *p) {
    int n = count_of(p); double t = p->sel - (VIS - 1) / 2.0;
    double mx = n > VIS ? n - VIS : 0; return t < 0 ? 0 : t > mx ? mx : t;
}
static void panel_select(Panel *p, int sel, double now) {
    int n = count_of(p); if (sel < 0) sel = 0; if (sel >= n) sel = n - 1;
    if (sel == p->sel) return;
    p->sel = sel;
    aset(&p->scr, scr_target(p), now, DUR_LIST); aset(&p->bar, sel, now, DUR_LIST);
    if (p == &cur) art_t_sel = now;
}
static void panel_init(Panel *p, int mode, int si, int sel, double now, double fromx) {
    memset(p, 0, sizeof *p); p->mode = mode; p->si = si; p->sel = sel;
    ainit(&p->scr, 0); ainit(&p->bar, sel); p->scr.from = p->scr.to = scr_target(p);
    ainit(&p->x, 0); if (fromx != 0) { p->x.from = fromx; p->x.to = 0; p->x.t0 = now; p->x.dur = DUR_SLIDE; }
}
/* change panel with a slide: dir +1 = new comes from the right */
static void go_panel(int mode, int si, int sel, int dir, double now) {
    if (!have_out || adone(&out.x, now)) { out = cur; } /* if an old one is still sliding out, it is dropped */
    have_out = 1;
    aset(&out.x, -dir * SLIDE_PX, now, DUR_SLIDE);
    panel_init(&cur, mode, si, sel, now, dir * SLIDE_PX);
    art_t_sel = now; art_free();
}
static void do_launch(double now) {
    if (cur.mode != 1 || launching) return;
    launching = 1; launch_s = cur.si; launch_g = cur.sel; ainit(&launch_fade, 0); aset(&launch_fade, 1, now, DUR_LAUNCH);
}

/* ---------------- draw ---------------- */
static void set_clip(int on) {
    if (on) { glEnable(GL_SCISSOR_TEST); glScissor(0, (int)((H - (LY + VIS * RH)) * (float)dh / H), dw, (int)(VIS * RH * (float)dh / H)); }
    else glDisable(GL_SCISSOR_TEST);
}
static void wrap2(const char *s, char *l1, char *l2, int cols) {
    int n = (int)strlen(s); l1[0] = l2[0] = 0;
    if (n <= cols) { strcpy(l1, s); return; }
    int cut = cols; while (cut > cols / 2 && s[cut] != ' ') cut--;
    if (s[cut] != ' ') cut = cols;
    snprintf(l1, cols + 1, "%.*s", cut, s);
    while (s[cut] == ' ') cut++;
    snprintf(l2, 128, "%s", s + cut);
}
static void draw_panel(const Panel *p, double now, int is_cur) {
    double ox = aval(&p->x, now); float pa = 1.0f - (float)fabs(ox) / (float)SLIDE_PX; if (pa < 0) pa = 0; if (pa > 1) pa = 1;
    if (pa <= 0.003f) return;
    float ar, ag, ab; unsigned hue = p->mode == 1 ? sys[p->si].hue : 210; hsv(hue, 0.55f, 0.85f, &ar, &ag, &ab);
    int n = count_of(p); float fx = (float)ox;
    /* header */
    char hb[160];
    if (p->mode == 1) {
        const char *t = sys[p->si].full; int sc = textlen(t) <= 16 ? 3 : 2;
        text(fx + 20, sc == 3 ? 14 : 22, sc, t, sc == 3 ? 16 : 24, 1, 1, 1, pa);
        snprintf(hb, sizeof hb, "%d game%s", n, n == 1 ? "" : "s");
    } else { text(fx + 20, 14, 3, "R36 Menu", 20, 1, 1, 1, pa); snprintf(hb, sizeof hb, "%d systems", n); }
    text(fx + W - 16 - textlen(hb) * 16, 22, 2, hb, 0, 0.62f, 0.66f, 0.74f, pa);
    rect(fx + 12, 54, W - 24, 2, ar, ag, ab, 0.9f * pa);
    flush(atlas, GL_NEAREST);
    /* list (clipped to the list area) */
    set_clip(1);
    double scr = aval(&p->scr, now), bar = aval(&p->bar, now);
    rect(fx + LX, LY + (float)(bar - scr) * RH + 1, LW, RH - 2, ar * 0.55f, ag * 0.55f, ab * 0.55f, 0.95f * pa);
    rect(fx + LX, LY + (float)(bar - scr) * RH + 1, 4, RH - 2, ar, ag, ab, pa);
    int i0 = (int)floor(scr) - 1; if (i0 < 0) i0 = 0;
    for (int i = i0; i < n && i <= scr + VIS + 1; i++) {
        float y = LY + (float)(i - scr) * RH + (RH - 16) / 2.0f;
        double d = fabs(i - bar); float k = d >= 1 ? 0 : 1 - (float)d, g = 0.68f + 0.32f * k;
        if (p->mode == 0) {
            char cnt[16]; snprintf(cnt, sizeof cnt, "%d", sys[i].ng); int cl = (int)strlen(cnt);
            text(fx + LX + 14, y, 2, sys[i].full, LW / 16 - 3 - cl - 1, g, g, g, pa);
            text(fx + LX + LW - 8 - cl * 16, y, 2, cnt, 0, 0.6f + 0.2f * k, 0.65f + 0.2f * k, 0.72f + 0.2f * k, pa);
        } else text(fx + LX + 14, y, 2, sys[p->si].g[i].name, LW / 16 - 1, g, g, g, pa);
    }
    flush(atlas, GL_NEAREST);
    set_clip(0);
    /* scroll bar */
    if (n > VIS) {
        float th = (float)VIS / n * VIS * RH, ty = LY + (float)(scr / (n - VIS)) * (VIS * RH - th);
        rect(fx + LX + LW + 3, LY, 3, VIS * RH, 1, 1, 1, 0.10f * pa);
        rect(fx + LX + LW + 3, ty, 3, th, ar, ag, ab, 0.9f * pa);
    }
    /* art box (placeholder; the picture is drawn later, on top) */
    float pr, pg, pb;
    if (p->mode == 1) hsv(hash(sys[p->si].g[p->sel].name) % 360, 0.45f, 0.42f, &pr, &pg, &pb); else hsv(hue, 0.5f, 0.4f, &pr, &pg, &pb);
    rect(fx + AX, AY, AW, AH, pr, pg, pb, pa);
    { const char *src = p->mode == 1 ? sys[p->si].g[p->sel].name : sys[p->sel].full; char L[2] = {src[0] ? src[0] : '?', 0};
      if (L[0] >= 'a' && L[0] <= 'z') L[0] -= 32;
      text(fx + AX + AW / 2 - 24, AY + AH / 2 - 24, 6, L, 1, 1, 1, 1, 0.55f * pa); }
    char pos[48]; snprintf(pos, sizeof pos, "%d / %d", n ? p->sel + 1 : 0, n);
    text(fx + AX + AW / 2 - textlen(pos) * 8, AY + AH + 12, 2, pos, 0, 0.62f, 0.66f, 0.74f, pa);
    /* footer: selected name (2 lines max) + key hints */
    rect(fx + 12, 398, W - 24, 1, 1, 1, 1, 0.12f * pa);
    char l1[130], l2[130];
    const char *sn = p->mode == 1 ? sys[p->si].g[p->sel].name : sys[p->sel].full;
    wrap2(sn, l1, l2, 38);
    text(fx + 20, 404, 2, l1, 38, 1, 1, 1, pa);
    if (l2[0]) text(fx + 20, 424, 2, l2, 38, 0.8f, 0.8f, 0.8f, pa);
    text(fx + 20, 454, 2, p->mode == 1 ? "A Play   B Back   L/R System" : "A Open   Start+Select Exit", 38, 0.5f, 0.55f, 0.62f, pa);
    flush(atlas, GL_NEAREST);
    (void)is_cur;
}
static void draw_art(const Panel *p, double now) {
    if (p->mode != 1 || !art_tex) return;
    double ox = aval(&p->x, now); float pa = 1.0f - (float)fabs(ox) / (float)SLIDE_PX; if (pa <= 0.003f) return;
    double f = aval(&art_fade, now); float sc = 0.95f + 0.05f * (float)f;
    float w = AW, h = AH, ratio = (float)art_w / art_h;
    if (ratio > 1) h = AW / ratio; else w = AH * ratio;
    w *= sc; h *= sc;
    quad((float)ox + AX + (AW - w) / 2, AY + (AH - h) / 2, w, h, 0, 0, 1, 1, 1, 1, 1, pa * (float)f);
    flush(art_tex, GL_LINEAR);
}

/* ---------------- stats ---------------- */
static int cmpd(const void *a, const void *b) { double x = *(double*)a, y = *(double*)b; return (x > y) - (x < y); }
static void log_stats(double *ms, int n, int sliding) {
    if (!n) return;
    double sum = 0, mx = 0; for (int i = 0; i < n; i++) { sum += ms[i]; if (ms[i] > mx) mx = ms[i]; }
    qsort(ms, n, sizeof *ms, cmpd);
    long rss = 0; char l[256]; FILE *f = fopen("/proc/self/status", "r");
    if (f) { while (fgets(l, sizeof l, f)) if (!strncmp(l, "VmRSS:", 6)) rss = atol(l + 6); fclose(f); }
    LOG("frames=%d avg=%.2fms max=%.2fms p99=%.2fms VmRSS=%ldkB sliding=%d", n, sum / n, mx, ms[(int)(n * 0.99)], rss, sliding);
}
static void sha1_of(const char *path, char *o, size_t on) {
    char c[PATH_MAX + 64]; snprintf(c, sizeof c, "(sha1sum '%s' 2>/dev/null || shasum -a 1 '%s' 2>/dev/null) | cut -c1-40", path, path);
    FILE *p = popen(c, "r"); o[0] = 0; if (p) { if (fgets(o, on, p)) o[strcspn(o, "\n")] = 0; pclose(p); }
}

/* ---------------- shell quoting and launch ---------------- */
static void sq(char *o, size_t n, const char *s) { /* 'abc' with ' -> '\'' */
    size_t k = 0; o[k++] = '\'';
    for (; *s && k + 6 < n; s++) { if (*s == '\'') { memcpy(o + k, "'\\''", 4); k += 4; } else o[k++] = *s; }
    o[k++] = '\''; o[k] = 0;
}
static char *subst(const char *t, const char *from, const char *to) {
    size_t fl = strlen(from), tl = strlen(to), n = 1; for (const char *p = t; (p = strstr(p, from)); p += fl) n += tl; n += strlen(t);
    char *r = malloc(n + 1), *o = r;
    while (*t) { if (!strncmp(t, from, fl)) { memcpy(o, to, tl); o += tl; t += fl; } else *o++ = *t++; }
    *o = 0; return r;
}
static char *build_cmd(const Sys *s, const Game *g) {
    char q[PATH_MAX * 2]; sq(q, sizeof q, g->path);
    char *a = subst(s->cmd, "%ROM%", q), *b = subst(a, "%EMULATOR%", s->emu), *c = subst(b, "%CORE%", s->core), *d = subst(c, "%GOVERNOR%", s->gov);
    free(a); free(b); free(c); return d;
}

/* ---------------- Mac test script ---------------- */
enum { A_UP = 1, A_DOWN, A_LEFT, A_RIGHT, A_OK, A_BACK, A_L, A_R, A_PGUP, A_PGDN };
static const char *script; static int script_i; static double script_wait_until; static const char *shot_path; static int shot_pending;
static int script_next(double now) { /* returns action, 0 none; handles w/s/q tokens itself */
    if (!script || !script[script_i] || now < script_wait_until) return 0;
    const char *p = script + script_i; int act = 0;
    switch (*p) {
    case 'u': act = A_UP; break; case 'd': act = A_DOWN; break; case 'l': act = A_LEFT; break; case 'r': act = A_RIGHT; break;
    case 'a': act = A_OK; break; case 'b': act = A_BACK; break; case 'L': act = A_L; break; case 'R': act = A_R; break;
    case 'w': script_wait_until = now + atof(p + 1); break;
    case 's': { static char sp[PATH_MAX]; const char *e = strchr(p, ',') ? strchr(p, ',') : p + strlen(p); snprintf(sp, sizeof sp, "%.*s", (int)(e - p - 1), p + 1); shot_path = sp; shot_pending = 1; break; }
    case 'q': script_i = (int)strlen(script); return -1;
    }
    const char *c = strchr(p, ','); script_i = c ? (int)(c - script) + 1 : (int)strlen(script);
    char b[32]; snprintf(b, sizeof b, "%d", script_i); setenv("R36_SCRIPT_I", b, 1);
    return act;
}
static void save_ppm(const char *path) {
    static unsigned char buf[W * H * 4];
    if (dw != W || dh != H) { LOG("shot: drawable is %dx%d, not %dx%d", dw, dh, W, H); return; }
    glReadPixels(0, 0, W, H, GL_RGBA, GL_UNSIGNED_BYTE, buf);
    FILE *f = fopen(path, "wb"); if (!f) return; fprintf(f, "P6\n%d %d\n255\n", W, H);
    for (int y = H - 1; y >= 0; y--) for (int x = 0; x < W; x++) fwrite(buf + (y * W + x) * 4, 1, 3, f);
    fclose(f); LOG("shot: %s", path);
}

static void teardown_and_exec(SDL_Window *win, SDL_GLContext ctx, const char *cmd, const char *self, const char *resume) {
    art_free(); glDeleteTextures(1, &atlas); glDeleteProgram(prog);
    SDL_GL_DeleteContext(ctx); SDL_DestroyWindow(win); SDL_Quit();
    LOG("launch: %s", cmd);
    if (lf) { fclose(lf); lf = NULL; }
    char qs[PATH_MAX * 2], qr[PATH_MAX * 2]; sq(qs, sizeof qs, self); sq(qr, sizeof qr, resume);
    size_t n = strlen(cmd) + strlen(qs) + strlen(qr) + 64; char *full = malloc(n);
    const char *vd = getenv("SDL_VIDEODRIVER"); char qv[128] = ""; if (vd) { snprintf(qv, sizeof qv, "SDL_VIDEODRIVER=%.100s ", vd); unsetenv("SDL_VIDEODRIVER"); } /* the game gets the environment EmulationStation gives it */
    n += strlen(qv); full = realloc(full, n);
    snprintf(full, n, "%s\n%sR36_RESUME=%s exec %s", cmd, qv, qr, qs);
    if (access("/home/ark", X_OK) == 0) { if (chdir("/home/ark")) {} } else if (chdir("/")) {}
    execl("/bin/bash", "bash", "-c", full, (char *)NULL);
    perror("exec bash"); exit(1);
}

int main(int argc, char **argv) {
    (void)argc;
    root1 = getenv("R36_ROOT") ? getenv("R36_ROOT") : "/roms";
    root2 = getenv("R36_ROOT2") ? getenv("R36_ROOT2") : "/roms2";
    const char *cfgp = getenv("R36_CFG") ? getenv("R36_CFG") : "/etc/emulationstation/es_systems.cfg";
    const char *esp = getenv("R36_ES_SETTINGS") ? getenv("R36_ES_SETTINGS") : "/home/ark/.emulationstation/es_settings.cfg";
    const char *resume = getenv("R36_RESUME");
    script = getenv("R36_SCRIPT"); script_i = getenv("R36_SCRIPT_I") ? atoi(getenv("R36_SCRIPT_I")) : 0;
    int demo = script != NULL;
    char self[PATH_MAX]; { ssize_t k = readlink("/proc/self/exe", self, sizeof self - 1); if (k > 0) self[k] = 0; else if (!realpath(argv[0], self)) snprintf(self, sizeof self, "%s", argv[0]); }
    char logp[PATH_MAX];
    if (getenv("R36_LOG")) snprintf(logp, sizeof logp, "%s", getenv("R36_LOG"));
    else { time_t t = time(NULL); struct tm tm; localtime_r(&t, &tm); char ts[32]; strftime(ts, sizeof ts, "%Y%m%d-%H%M%S", &tm); snprintf(logp, sizeof logp, "%s/r36menu-%s.log", root1, ts); }
    setenv("R36_LOG", logp, 1);
    lf = fopen(logp, "a"); if (!lf) fprintf(stderr, "cannot open log %s\n", logp);
    LOG("---- %s pid=%d resume=%s", VERSION, (int)getpid(), resume ? resume : "(first start)");
    { struct stat st; char sha[64]; stat(self, &st); sha1_of(self, sha, sizeof sha);
      LOG("binary: path=%s size=%ld sha1=%s", self, (long)st.st_size, sha);
      const char *sp = getenv("R36_SCRIPT_PATH"); if (sp && !stat(sp, &st)) { sha1_of(sp, sha, sizeof sha); LOG("script: path=%s size=%ld sha1=%s", sp, (long)st.st_size, sha); } }
    LOG("roots: %s %s cfg: %s", root1, root2, cfgp);

    es_settings = readfile(esp, NULL);
    load_systems(cfgp);

    if (SDL_Init(SDL_INIT_VIDEO | SDL_INIT_JOYSTICK | SDL_INIT_TIMER) < 0) { LOG("SDL: %s", SDL_GetError()); return 1; }
#ifndef __APPLE__
    SDL_GL_SetAttribute(SDL_GL_CONTEXT_PROFILE_MASK, SDL_GL_CONTEXT_PROFILE_ES);
    SDL_GL_SetAttribute(SDL_GL_CONTEXT_MAJOR_VERSION, 2);
    SDL_GL_SetAttribute(SDL_GL_CONTEXT_MINOR_VERSION, 0);
#endif
    SDL_Window *win = SDL_CreateWindow("r36menu", SDL_WINDOWPOS_CENTERED, SDL_WINDOWPOS_CENTERED, W, H, SDL_WINDOW_OPENGL | (demo ? 0 : SDL_WINDOW_FULLSCREEN));
    if (!win) { LOG("window: %s", SDL_GetError()); return 1; }
    SDL_GLContext ctx = SDL_GL_CreateContext(win);
    if (!ctx) { LOG("context: %s", SDL_GetError()); return 1; }
    SDL_GL_SetSwapInterval(1); SDL_ShowCursor(SDL_DISABLE);
    SDL_GL_GetDrawableSize(win, &dw, &dh);
    LOG("video=%s drawable=%dx%d", SDL_GetCurrentVideoDriver(), dw, dh);
    for (int i = 0; i < SDL_NumJoysticks(); i++) {
        SDL_Joystick *j = SDL_JoystickOpen(i);
        LOG("joystick %d: %s axes=%d hats=%d buttons=%d opened=%d", i, SDL_JoystickNameForIndex(i), j ? SDL_JoystickNumAxes(j) : -1,
            j ? SDL_JoystickNumHats(j) : -1, j ? SDL_JoystickNumButtons(j) : -1, j != 0);
    }
    LOG("numjoysticks=%d", SDL_NumJoysticks());
    init_gl();

    Uint64 freq = SDL_GetPerformanceFrequency(), start = SDL_GetPerformanceCounter();
    double now = 0;
    /* initial panel: resume where the user was */
    int rs = -1, rg = 0;
    if (resume) { /* "sysname\tgamepath" */
        char *tb = strchr(resume, '\t');
        for (int i = 0; i < nsys; i++) if (tb && !strncmp(sys[i].name, resume, tb - resume) && strlen(sys[i].name) == (size_t)(tb - resume)) {
            rs = i; for (int g = 0; g < sys[i].ng; g++) if (!strcmp(sys[i].g[g].path, tb + 1)) rg = g; }
    }
    if (rs >= 0) panel_init(&cur, 1, rs, rg, 0, 0); else panel_init(&cur, 0, 0, 0, 0, 0);
    ainit(&art_fade, 1); boot_fade.from = 0; boot_fade.to = 1; boot_fade.t0 = 0; boot_fade.dur = 150;
    ainit(&launch_fade, 0);
    art_t_sel = 0;

    static double ms[4096]; int nms = 0, nslide = 0;
    Uint64 last = start, lastlog = start; int was_idle = 1;
    int running = 1, held_start = 0, held_sel = 0; int hold_dir = 0; double hold_next = 0; int axis_x = 0, axis_y = 0;
    char exitreason[64] = "";
    if (nsys == 0) LOG("no systems with games found");

    while (running) {
        now = (SDL_GetPerformanceCounter() - start) * 1000.0 / freq;
        int act = 0, got = 0;
        SDL_Event e;
        /* idle: wait for input (no frames, no power); busy: just poll */
        int busy = !adone(&cur.x, now) || !adone(&cur.scr, now) || !adone(&cur.bar, now) || (have_out && !adone(&out.x, now)) ||
                   !adone(&boot_fade, now) || launching || !adone(&art_fade, now) || (cur.mode == 1 && (!art_for || strcmp(art_for, sys[cur.si].g[cur.sel].path)));
        busy = busy || hold_dir || (script && script[script_i]) || shot_pending;
        int have_ev = busy ? SDL_PollEvent(&e) : SDL_WaitEventTimeout(&e, 500);
        if (!have_ev && !busy) { /* woke up by timeout: log idle stats occasionally, keep waiting */
            Uint64 t = SDL_GetPerformanceCounter(); if ((t - lastlog) / (double)freq >= 5.0) { log_stats(ms, nms, nslide); nms = 0; nslide = 0; lastlog = t; }
            continue;
        }
        while (have_ev) {
            got = 1; int a = 0;
            switch (e.type) {
            case SDL_QUIT: running = 0; strcpy(exitreason, "SDL_QUIT"); break;
            case SDL_KEYDOWN:
                if (e.key.repeat) break;
                EV("key %d", (int)e.key.keysym.sym);
                switch (e.key.keysym.sym) {
                case SDLK_ESCAPE: running = 0; strcpy(exitreason, "Esc"); break;
                case SDLK_UP: a = A_UP; break; case SDLK_DOWN: a = A_DOWN; break; case SDLK_LEFT: a = A_LEFT; break; case SDLK_RIGHT: a = A_RIGHT; break;
                case SDLK_RETURN: a = A_OK; break; case SDLK_BACKSPACE: a = A_BACK; break;
                case SDLK_LEFTBRACKET: a = A_L; break; case SDLK_RIGHTBRACKET: a = A_R; break;
                case SDLK_PAGEUP: a = A_PGUP; break; case SDLK_PAGEDOWN: a = A_PGDN; break;
                } break;
            case SDL_KEYUP: if (e.key.keysym.sym == SDLK_UP || e.key.keysym.sym == SDLK_DOWN) hold_dir = 0; break;
            case SDL_JOYBUTTONDOWN: {
                int bt = e.jbutton.button; EV("joybtn down %d", bt);
                switch (bt) { /* GO-Super Gamepad: dpad = buttons 8 up, 9 down, 10 left, 11 right */
                case 8: a = A_UP; break; case 9: a = A_DOWN; break; case 10: a = A_LEFT; break; case 11: a = A_RIGHT; break;
                case 1: a = A_OK; break; case 0: a = A_BACK; break; case 4: a = A_L; break; case 5: a = A_R; break;
                case 6: a = A_PGUP; break; case 7: a = A_PGDN; break;
                case 12: held_sel = 1; break; case 13: held_start = 1; break;
                } break; }
            case SDL_JOYBUTTONUP: {
                int bt = e.jbutton.button; EV("joybtn up %d", bt);
                if (bt == 12) held_sel = 0; else if (bt == 13) held_start = 0; else if (bt == 8 || bt == 9) hold_dir = 0; break; }
            case SDL_JOYHATMOTION: EV("joyhat %d %d", e.jhat.hat, e.jhat.value);
                if (e.jhat.value & SDL_HAT_UP) a = A_UP; else if (e.jhat.value & SDL_HAT_DOWN) a = A_DOWN;
                else if (e.jhat.value & SDL_HAT_LEFT) a = A_LEFT; else if (e.jhat.value & SDL_HAT_RIGHT) a = A_RIGHT; else hold_dir = 0;
                break;
            case SDL_JOYAXISMOTION: {
                EV("joyaxis %d %d", e.jaxis.axis, e.jaxis.value);
                int z = e.jaxis.value > 16000 ? 1 : e.jaxis.value < -16000 ? -1 : 0;
                if (e.jaxis.axis == 0) { if (z && z != axis_x) a = z > 0 ? A_RIGHT : A_LEFT; axis_x = z; }
                else if (e.jaxis.axis == 1) { if (z && z != axis_y) a = z > 0 ? A_DOWN : A_UP; if (!z) hold_dir = 0; axis_y = z; }
                break; }
            default: break;
            }
            if (a && !act) act = a;
            have_ev = SDL_PollEvent(&e);
        }
        if (held_start && held_sel) { running = 0; strcpy(exitreason, "Start+Select"); }
        int scripted = 0;
        if (!act) { int s = script_next(now); if (s < 0) { running = 0; strcpy(exitreason, "script end"); } else if (s) { act = s; scripted = 1; } }
        (void)got;
        if (!scripted && (act == A_UP || act == A_DOWN)) { hold_dir = act == A_UP ? -1 : 1; hold_next = now + 350; }
        else if (hold_dir && now >= hold_next) { act = hold_dir < 0 ? A_UP : A_DOWN; hold_next = now + 70; }
        if (act && !launching && nsys) {
            int n = count_of(&cur);
            switch (act) {
            case A_UP: if (cur.sel > 0) panel_select(&cur, cur.sel - 1, now); break;
            case A_DOWN: if (cur.sel < n - 1) panel_select(&cur, cur.sel + 1, now); break;
            case A_PGUP: panel_select(&cur, cur.sel - 10, now); break;
            case A_PGDN: panel_select(&cur, cur.sel + 10, now); break;
            case A_LEFT: case A_L: if (cur.mode == 1 && cur.si > 0) go_panel(1, cur.si - 1, 0, -1, now); else if (cur.mode == 0) panel_select(&cur, cur.sel - 1, now); break;
            case A_RIGHT: case A_R: if (cur.mode == 1 && cur.si < nsys - 1) go_panel(1, cur.si + 1, 0, 1, now); else if (cur.mode == 0) panel_select(&cur, cur.sel + 1, now); break;
            case A_OK: if (cur.mode == 0) go_panel(1, cur.sel, 0, 1, now); else do_launch(now); break;
            case A_BACK: if (cur.mode == 1) go_panel(0, 0, cur.si, -1, now); break;
            }
        }
        /* picture of the selected game: load after the selection rests for 100 ms */
        if (cur.mode == 1 && !launching && now - art_t_sel >= 100 && (!art_for || strcmp(art_for, sys[cur.si].g[cur.sel].path))) {
            if (art_load(sys[cur.si].g[cur.sel].path)) { ainit(&art_fade, 0); art_fade.from = 0; art_fade.to = 1; art_fade.t0 = now; art_fade.dur = DUR_ART; }
        }
        if (have_out && adone(&out.x, now)) have_out = 0;

        /* ---- draw ---- */
        glViewport(0, 0, dw, dh); glClearColor(0.055f, 0.065f, 0.09f, 1); glClear(GL_COLOR_BUFFER_BIT);
        if (nsys == 0) {
            text(40, 150, 3, "No games found", 0, 1, 1, 1, 1);
            char m[200]; snprintf(m, sizeof m, "Looked in %s/<system>", root1); text(40, 200, 2, m, 38, .7f, .7f, .7f, 1);
            text(40, 240, 2, "Start+Select: exit", 0, .7f, .7f, .7f, 1);
            flush(atlas, GL_NEAREST);
        } else {
            if (have_out) draw_panel(&out, now, 0);
            draw_panel(&cur, now, 1);
            draw_art(&cur, now);
        }
        float fa = 1.0f - (float)aval(&boot_fade, now); if (launching) fa = (float)aval(&launch_fade, now);
        if (fa > 0.003f) { rect(0, 0, W, H, 0.055f, 0.065f, 0.09f, fa); flush(atlas, GL_NEAREST); }
        if (shot_pending && shot_path && now >= 0) { save_ppm(shot_path); shot_pending = 0; }
        SDL_GL_SwapWindow(win);

        Uint64 t = SDL_GetPerformanceCounter();
        double dt = (t - last) * 1000.0 / freq; last = t;
        if (!was_idle && nms < 4096) ms[nms++] = dt;
        was_idle = !busy;
        nslide += !adone(&cur.scr, now) || !adone(&cur.x, now);
        if ((t - lastlog) / (double)freq >= 5.0) { log_stats(ms, nms, nslide); nms = 0; nslide = 0; lastlog = t; }

        if (launching && adone(&launch_fade, now)) {
            Sys *s = &sys[launch_s]; Game *g = &s->g[launch_g];
            char *cmd = build_cmd(s, g);
            char rsm[PATH_MAX + 64]; snprintf(rsm, sizeof rsm, "%s\t%s", s->name, g->path);
            LOG("game: system=%s emu=%s core=%s gov=%s rom=%s", s->name, s->emu, s->core, s->gov, g->path);
            teardown_and_exec(win, ctx, cmd, self, rsm);
        }
    }
    if (nms > 1) log_stats(ms, nms, nslide);
    LOG("exit: %s", exitreason[0] ? exitreason : "loop end");
    art_free(); SDL_GL_DeleteContext(ctx); SDL_DestroyWindow(win); SDL_Quit();
    if (lf) fclose(lf);
    return 0;
}
