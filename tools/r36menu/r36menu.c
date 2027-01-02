/* r36menu: list menu for the R36S minimal OS. SDL2 + GLES2 (KMSDRM on the console, desktop GL on the Mac test).
 * Systems list and games list, read from the real EmulationStation config (es_systems.cfg).
 * Animation: only position, alpha and scale of textured quads, ease-out cubic-bezier(0.23,1,0.32,1), retargeted from the current value.
 * Launch: the menu frees the screen and the gamepad, then REPLACES itself (exec) with "bash -c '<game command>; exec r36menu'".
 *   So no memory of the menu stays while the game runs, and the menu comes back when the game ends.
 * Env (all optional): R36_ROOT (default /roms), R36_ROOT2 (default /roms2), R36_CFG, R36_ES_SETTINGS, R36_LOG, R36_SCRIPT_PATH,
 *   R36_SCRIPT (Mac test: scripted input, see run_script), R36_RESUME (set by the menu itself),
 *   R36_BAT (file with battery percent, default: first /sys/class/power_supply/NAME/capacity; "status" is read next to it),
 *   R36_UDC, R36_NETDEV (USB state file and network counters), R36_SAVEDIRS (colon list), R36_CMD_OFF, R36_CMD_REBOOT, R36_SERVICES (command overrides).
 * Layout: status strip (USB, battery), header (L previous, page name, next R), 16 rows, cover and details. L/R goes round a ring of
 * pages: every system, then Settings. Start jumps to Settings and back (so does B on Settings).
 * The menu opens on the page and game where it was left (<root>/.r36menu-state, written when idle and before anything is started).
 * Also: Tools system (/opt/system/{System,Tools,Advanced}), game-start/game-end hooks (R36_HOOKDIR), restart flags in R36_TMPDIR (default /tmp):
 *   es-restart removed at start, es-sysrestart / es-shutdown honoured at start, SIGHUP/SIGUSR1 = re-exec (re-scan).
 *   es_settings.cfg: HiddenSystems, SortSystems (alphabetical|manufacturer), InvertButtons; favorites from gamelist.xml.
 * R36_QUIT_COMBO=1 (set by "R36 Menu.sh", where the menu is started from EmulationStation): Start+Select quits back to it.
 * Play count and last played are recorded by this menu in <root>/.r36menu-plays. */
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
#include <sys/statvfs.h>
#include <signal.h>
#include <stdarg.h>
#include <pthread.h>
#include <sys/resource.h>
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
#ifndef R36_COMMIT
#define R36_COMMIT "unknown"
#endif
#define LX 8             /* selected-row bar left */
#define LW 400           /* list width */
#define LY 66            /* list top */
#define RH 24            /* row height */
#define VIS 16           /* visible rows */
#define AX 428           /* cover box left */
#define AY 66
#define AW 204
#define AH 204
#define DUR_LIST 110.0
#define DUR_PAGE 220.0   /* page change: header slides, body fades */
#define DUR_ART 150.0
#define DUR_LAUNCH 120.0

/* ---------------- logging ---------------- */
/* LOG() puts the line in a ring buffer and returns. One thread writes it to stderr, the /tmp log (lf) and the SD boot log (lf2), flushing each line.
 * So a slow sink (journald pipe, exFAT on the SD card) can never stall a frame. R36_LOGSYNC=1 writes in the caller (A/B test only);
 * R36_LOGDELAY=ms adds a delay per line in the writer (Mac stand-in for a slow sink). */
static FILE *lf, *lf2; static int evlines;
#define LQ 512
#define LLEN 400
static char lq[LQ][LLEN]; static int lq_h, lq_n, lq_drop, lq_busy, log_sync, lth_on; static unsigned log_delay_ms;
static pthread_mutex_t lmx = PTHREAD_MUTEX_INITIALIZER; static pthread_cond_t lcv = PTHREAD_COND_INITIALIZER; static pthread_t lth;
static void log_write(const char *s) {
    fprintf(stderr, "%s\n", s);
    if (lf) { fprintf(lf, "%s\n", s); fflush(lf); }
    if (lf2) { fprintf(lf2, "%s\n", s); fflush(lf2); }
}
static void *log_thread(void *arg) {
    (void)arg; char b[LLEN + 40];
    pthread_mutex_lock(&lmx);
    for (;;) {
        while (!lq_n) pthread_cond_wait(&lcv, &lmx);
        int dr = lq_drop; lq_drop = 0;
        snprintf(b, sizeof b, "%s", lq[lq_h]); lq_h = (lq_h + 1) % LQ; lq_n--; lq_busy = 1;
        pthread_mutex_unlock(&lmx);
        if (dr) { char d[64]; snprintf(d, sizeof d, "log: %d lines dropped", dr); log_write(d); }
        if (log_delay_ms) usleep(log_delay_ms * 1000);
        log_write(b);
        pthread_mutex_lock(&lmx); lq_busy = 0; pthread_cond_broadcast(&lcv);
    }
    return NULL;
}
static void logf_(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
static void logf_(const char *fmt, ...) {
    char b[LLEN]; va_list ap; va_start(ap, fmt); vsnprintf(b, sizeof b, fmt, ap); va_end(ap);
    if (!lth_on) { if (log_delay_ms) usleep(log_delay_ms * 1000); log_write(b); return; }
    pthread_mutex_lock(&lmx);
    if (lq_n == LQ) { lq_h = (lq_h + 1) % LQ; lq_n--; lq_drop++; }
    snprintf(lq[(lq_h + lq_n) % LQ], LLEN, "%s", b); lq_n++;
    pthread_cond_signal(&lcv); pthread_mutex_unlock(&lmx);
}
/* wait (at most 3 s) until every queued line is written; before exec or exit */
static void log_drain(void) {
    if (!lth_on) return;
    struct timespec ts; clock_gettime(CLOCK_REALTIME, &ts); ts.tv_sec += 3;
    pthread_mutex_lock(&lmx);
    while ((lq_n || lq_busy) && pthread_cond_timedwait(&lcv, &lmx, &ts) == 0) {}
    pthread_mutex_unlock(&lmx);
}
static void log_start(void) {
    log_sync = getenv("R36_LOGSYNC") != NULL; log_delay_ms = getenv("R36_LOGDELAY") ? (unsigned)atoi(getenv("R36_LOGDELAY")) : 0;
    if (!log_sync && !pthread_create(&lth, NULL, log_thread, NULL)) { pthread_detach(lth); lth_on = 1; }
}
#define LOG(...) logf_(__VA_ARGS__)
#define EV(...) do { if (evlines++ < 200) LOG(__VA_ARGS__); } while (0)

static void push_wake(void) { SDL_Event ev; memset(&ev, 0, sizeof ev); ev.type = SDL_USEREVENT; SDL_PushEvent(&ev); }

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
typedef struct { char *name, *path; int fav, save, plays; long last; long long size; } Game;   /* save: 0 none, 1 found */
typedef struct { char *name, *full, *cmd, *emu, *core, *gov, *exts; char *sub, *manu; int rel, tool, saves_known, saves_done; Game *g; int ng, cap; } Sys;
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
static int cmpgame(const void *a, const void *b) {
    const Game *x = a, *y = b; if (x->fav != y->fav) return y->fav - x->fav;
    return strcasecmp(x->name, y->name);
}
/* favorites: <game><path>./name.ext</path><favorite>true</favorite></game> in <dir>/gamelist.xml */
static void load_favs(Sys *s, const char *root, int from) {
    char gl[PATH_MAX]; snprintf(gl, sizeof gl, "%s/%s/gamelist.xml", root, s->sub);
    char *x = readfile(gl, NULL); if (!x) return;
    char *p = x;
    while ((p = strstr(p, "<game>"))) {
        char *e = strstr(p, "</game>"); if (!e) break;
        char *fv = tag(p, e, "favorite"), *pa = tag(p, e, "path");
        if (fv && pa && !strcmp(fv, "true")) {
            const char *b = strrchr(pa, '/'); b = b ? b + 1 : pa;
            for (int i = from; i < s->ng; i++) { const char *q = strrchr(s->g[i].path, '/'); if (q && !strcmp(q + 1, b)) s->g[i].fav = 1; }
        }
        free(fv); free(pa); p = e + 7;
    }
    free(x);
}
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
    int from = s->ng;
    char dir[PATH_MAX]; snprintf(dir, sizeof dir, "%s/%s", root, s->sub);
    DIR *d = opendir(dir); if (!d) return;
    struct dirent *e;
    while ((e = readdir(d))) {
        if (e->d_name[0] == '.' || !ext_ok(s->exts, e->d_name)) continue;
        char p[PATH_MAX]; snprintf(p, sizeof p, "%s/%s", dir, e->d_name);
        struct stat st; if (stat(p, &st) || S_ISDIR(st.st_mode)) continue;
        char *nm = sdup(e->d_name); char *dot = strrchr(nm, '.'); if (dot) *dot = 0;
        int dup = 0; for (int k = 0; k < s->ng; k++) if (!strcmp(s->g[k].name, nm)) { dup = 1; break; }
        if (dup) { LOG("dedupe %s: dropped %s", s->name, p); free(nm); continue; }
        if (s->ng == s->cap) { s->cap = s->cap ? s->cap * 2 : 64; s->g = realloc(s->g, s->cap * sizeof(Game)); }
        memset(&s->g[s->ng], 0, sizeof(Game)); s->g[s->ng].name = nm; s->g[s->ng].path = sdup(p); s->g[s->ng].size = -1; s->ng++;
    }
    closedir(d);
    load_favs(s, root, from);
}
static char *hidden_list; static int invert; static const char *tmpdir_ = "/tmp";
/* HiddenSystems=a;b;c in es_settings.cfg (matches the system name or full name) */
static int is_hidden(const char *name, const char *full) {
    if (!hidden_list) return 0;
    const char *p = hidden_list;
    while (*p) {
        const char *e = strchr(p, ';'); size_t n = e ? (size_t)(e - p) : strlen(p);
        if (n && ((strlen(name) == n && !strncmp(p, name, n)) || (full && strlen(full) == n && !strncmp(p, full, n)))) return 1;
        p += n; if (*p == ';') p++;
    }
    return 0;
}
static int sortmode; /* 0 file order, 1 alphabetical, 2 manufacturer */
static int cmpsys(const void *a, const void *b) {
    const Sys *x = a, *y = b;
    if (x->tool != y->tool) return x->tool - y->tool; /* Tools always last */
    if (sortmode == 2) {
        int c = strcasecmp(x->manu ? x->manu : "~", y->manu ? y->manu : "~"); if (c) return c;
        if (x->rel != y->rel) return x->rel - y->rel;
    }
    return strcasecmp(x->full, y->full);
}
static int cmp_tool(const void *a, const void *b) { return strcasecmp(((const Game*)a)->name, ((const Game*)b)->name); }
/* Tools system from <root>/System, Tools, Advanced (all *.sh) (R36_TOOLSROOT, default /opt/system); name = file name without .sh */
static void add_tools(void) {
    const char *tr = getenv("R36_TOOLSROOT") ? getenv("R36_TOOLSROOT") : "/opt/system";
    static const char *sub[] = {"System", "Tools", "Advanced"};
    Sys s = {0}; s.name = sdup("tools"); s.full = sdup("Tools"); s.tool = 1; s.sub = sdup(""); s.exts = sdup(".sh"); s.cmd = sdup(""); s.emu = sdup(""); s.core = sdup(""); s.gov = sdup("");
    for (int k = 0; k < 3; k++) {
        char dir[PATH_MAX]; snprintf(dir, sizeof dir, "%s/%s", tr, sub[k]);
        DIR *d = opendir(dir); if (!d) continue;
        struct dirent *e;
        while ((e = readdir(d))) {
            size_t l = strlen(e->d_name);
            if (e->d_name[0] == '.' || l < 4 || strcmp(e->d_name + l - 3, ".sh")) continue;
            char p[PATH_MAX]; snprintf(p, sizeof p, "%s/%s", dir, e->d_name);
            struct stat st; if (stat(p, &st) || S_ISDIR(st.st_mode)) continue;
            if (s.ng == s.cap) { s.cap = s.cap ? s.cap * 2 : 32; s.g = realloc(s.g, s.cap * sizeof(Game)); }
            memset(&s.g[s.ng], 0, sizeof(Game)); s.g[s.ng].name = strndup(e->d_name, l - 3); s.g[s.ng].path = sdup(p); s.g[s.ng].size = -1; s.ng++;
        }
        closedir(d);
    }
    if (!s.ng) { free(s.g); return; }
    qsort(s.g, s.ng, sizeof(Game), cmp_tool);
    sys = realloc(sys, (nsys + 1) * sizeof(Sys)); sys[nsys++] = s;
    LOG("tools: %d scripts from %s", s.ng, tr);
}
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
            s.manu = tag(p, e, "manufacturer"); { char *r = tag(p, e, "release"); s.rel = r ? atoi(r) : 0; free(r); }
            if (is_hidden(s.name, s.full)) { LOG("hidden system: %s", s.name); free(path); p = e + 9; continue; }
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
                sys = realloc(sys, (nsys + 1) * sizeof(Sys)); sys[nsys++] = s;
            }
        }
        free(path);
        p = e + 9;
    }
    if (sortmode && nsys > 1) qsort(sys, nsys, sizeof(Sys), cmpsys);
    add_tools();
    LOG("cfg: %s: %d systems in file, %d shown (incl. Tools)", cfgpath, total, nsys);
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
static void box(float x, float y, float w, float h, float v, float a);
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
/* ---- the splash: our name in the menu font. The same pixels are the boot picture (R36_SPLASH_BMP writes logo.bmp), so the
 * bootloader's still image and the menu's first frame match. Power on: it dissolves into the menu. Shut down / reboot: back, then black. ---- */
#define SPLASH_NAME "FAKA"
#define SHINE_MS 800.0   /* one shimmer pass over the name while the game list loads */
#define IN_MS 600.0
#define OUT_MS 500.0
#define OUT_HOLD 400.0
static void splash_pixels(unsigned char *px) {   /* W*H RGBA, top row first */
    int sc = 12, n = (int)strlen(SPLASH_NAME), x0 = (W - n * 8 * sc) / 2, y0 = 176;
    for (int i = 0; i < W * H; i++) { px[i*4] = px[i*4+1] = px[i*4+2] = 0; px[i*4+3] = 255; }
    for (int c = 0; c < n; c++) for (int y = 0; y < 8 * sc; y++) for (int x = 0; x < 8 * sc; x++)
        if (font8x8_basic[(int)SPLASH_NAME[c]][y / sc] >> (x / sc) & 1) memset(px + ((y0 + y) * W + x0 + c * 8 * sc + x) * 4, 128, 3);   /* grey, so the shimmer can light it up */
    for (int y = 288; y < 290; y++) for (int x = x0; x < W - x0; x++) memset(px + (y * W + x) * 4, 69, 3);   /* the header's divider grey (0.27) */
}
static int splash_bmp(const char *path) {
    unsigned char *px = malloc(W * H * 4), h[54] = {'B', 'M'}; if (!px) return 1;
    splash_pixels(px);
    unsigned v[] = {54 + W * H * 3, 0, 54, 40, W, H, 1 | 24 << 16, 0, W * H * 3, 2835, 2835, 0, 0};
    for (int i = 0; i < 13; i++) for (int b = 0; b < 4; b++) h[2 + i * 4 + b] = v[i] >> (8 * b);
    FILE *f = fopen(path, "wb"); if (!f) { free(px); return 1; }
    int ok = fwrite(h, 1, 54, f) == 54;
    for (int y = H - 1; y >= 0; y--) for (int x = 0; x < W; x++) ok &= fwrite(px + (y * W + x) * 4, 1, 3, f) == 3;   /* grey: BGR = RGB */
    free(px); return !(fclose(f) == 0 && ok);
}
static GLuint dprog, splash_tex; static GLint uT, uInv, uK, uSh;
static float shine = -1;   /* where the shimmer is, across the screen; -1 = off */
static float shine_at(double ms) { return 0.15f + (float)fmod(ms, SHINE_MS) / (float)SHINE_MS; }
static void init_dither(void) {
    dprog = glCreateProgram();
    glAttachShader(dprog, sh(GL_VERTEX_SHADER,
        "attribute vec2 p; attribute vec2 t; attribute vec4 c; uniform vec2 res; varying vec2 uv; varying vec4 col;\n"
        "void main(){ uv = t; col = c; gl_Position = vec4(p.x / res.x * 2.0 - 1.0, 1.0 - p.y / res.y * 2.0, 0.0, 1.0); }"));
    /* 4x4 ordered (Bayer) dither on 4 px cells; the progress runs down the screen (the sweep) */
    glAttachShader(dprog, sh(GL_FRAGMENT_SHADER, GLSL_HEAD
        "uniform sampler2D s; uniform float t; uniform float inv; uniform float k; uniform float sn; varying vec2 uv; varying vec4 col;\n"
        "float b2(vec2 a){ a = floor(a); return fract(a.x / 2.0 + a.y * a.y * 0.75); }\n"
        "void main(){ vec2 cell = floor(uv * vec2(160.0, 120.0)); float q = clamp(t * 2.0 - cell.y / 120.0, 0.0, 1.0);\n"
        "  float on = step(b2(0.5 * cell) * 0.25 + b2(cell) + 0.03125, q); if (abs(on - inv) < 0.5) discard;\n"
        "  vec3 c = texture2D(s, uv).rgb;\n"
        "  float glow = clamp(1.3 - abs((cell.x + cell.y * 0.33) / 160.0 - sn) / 0.07, 0.0, 1.0);\n"
        "  float lit = step(b2(0.5 * cell) * 0.25 + b2(cell) + 0.03125, glow) * step(0.4, c.r);\n"
        "  gl_FragColor = vec4(mix(c, vec3(1.0), lit) * k, 1.0) * col; }"));
    glBindAttribLocation(dprog, 0, "p"); glBindAttribLocation(dprog, 1, "t"); glBindAttribLocation(dprog, 2, "c");
    glLinkProgram(dprog); glUseProgram(dprog); glUniform2f(glGetUniformLocation(dprog, "res"), W, H);
    uT = glGetUniformLocation(dprog, "t"); uInv = glGetUniformLocation(dprog, "inv"); uK = glGetUniformLocation(dprog, "k"); uSh = glGetUniformLocation(dprog, "sn");
    glUseProgram(prog);
    unsigned char *px = malloc(W * H * 4); if (!px) return;
    splash_pixels(px);
    glGenTextures(1, &splash_tex); glBindTexture(GL_TEXTURE_2D, splash_tex);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, W, H, 0, GL_RGBA, GL_UNSIGNED_BYTE, px);
    make_tex_params(GL_NEAREST); free(px);
}
/* draw the splash (k=1) or black (k=0) over the frame: on the cells the dither has reached (inv=0) or not yet reached (inv=1) */
static void dither(float t, int inv, float k) {
    flush(atlas, GL_NEAREST);
    glUseProgram(dprog); glUniform1f(uT, t); glUniform1f(uInv, (float)inv); glUniform1f(uK, k); glUniform1f(uSh, shine);
    quad(0, 0, W, H, 0, 0, 1, 1, 1, 1, 1, 1); flush(splash_tex, GL_NEAREST);
    glUseProgram(prog);
}
static void scan_line(float t) {
    float y = floorf(t * 2 * H / 4 + 0.5f) * 4;
    if (t > 0 && t < 1 && y < H) { box(0, y, W, 2, 1, 1); flush(atlas, GL_NEAREST); }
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
/* ---------------- art ---------------- */
/* The last ART_N pictures stay on the GPU (at most 256x256 RGBA each), so going back to a game shows it at once. tex 0 = the game has none. */
#define ART_N 24
static struct { char *path; GLuint tex; int w, h; unsigned used; } arts[ART_N];
static unsigned art_tick; static int art_fresh = -1;   /* the slot that is fading in: it arrived while its game was selected */
static int art_slot(const char *path) { for (int i = 0; i < ART_N; i++) if (arts[i].path && !strcmp(arts[i].path, path)) return i; return -1; }
static GLuint up_tex;   /* texture being uploaded, not in the cache yet */
static Anim art_fade;
/* Art pipeline. Worker thread: find + decode + shrink + premultiply (single slot, newest request wins, stale results dropped).
 * Render thread: only uploads a ready pixel buffer, in chunks of at most ART_CHUNK bytes per frame, and only when no animation runs. */
#define ART_CHUNK 49152
static pthread_mutex_t amx = PTHREAD_MUTEX_INITIALIZER; static pthread_cond_t acv = PTHREAD_COND_INITIALIZER; static pthread_t ath; static int ath_on;
static char *rq_path; static unsigned rq_seq;                                   /* request slot (guarded by amx) */
static char *res_path; static unsigned char *res_px; static int res_w, res_h, res_ready; static double res_ms; /* result slot (guarded by amx) */
static char *art_req;                                                             /* render thread: path last requested */
static unsigned char *up_px; static int up_w, up_h, up_row, up_chunks; static char *up_path; static double up_t0, up_max; /* upload in progress */
static void art_drop_upload(void) { if (up_tex) { glDeleteTextures(1, &up_tex); up_tex = 0; } free(up_px); up_px = NULL; free(up_path); up_path = NULL; }
static void art_cancel(void) { /* drop request, result and upload */
    pthread_mutex_lock(&amx); free(rq_path); rq_path = NULL; rq_seq++; free(res_path); free(res_px); res_path = NULL; res_px = NULL; res_ready = 0; pthread_mutex_unlock(&amx);
    art_drop_upload(); free(art_req); art_req = NULL;
}
static void art_free(void) {
    for (int i = 0; i < ART_N; i++) { if (arts[i].tex) glDeleteTextures(1, &arts[i].tex); free(arts[i].path); arts[i].path = NULL; arts[i].tex = 0; }
    art_fresh = -1; art_cancel();
}
/* takes path; the least recently shown slot is reused */
static void art_store(char *path, GLuint tex, int w, int h, const char *sel, double now) {
    int k = 0; for (int i = 1; i < ART_N; i++) if (!arts[i].path || (arts[k].path && arts[i].used < arts[k].used)) k = i;
    if (arts[k].tex) glDeleteTextures(1, &arts[k].tex);
    free(arts[k].path); arts[k].path = path; arts[k].tex = tex; arts[k].w = w; arts[k].h = h; arts[k].used = ++art_tick;
    if (art_fresh == k) art_fresh = -1;
    if (tex && !strcmp(path, sel)) { art_fresh = k; ainit(&art_fade, 0); art_fade.from = 0; art_fade.to = 1; art_fade.t0 = now; art_fade.dur = DUR_ART; }
}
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
static double wall_ms(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1000.0 + t.tv_nsec / 1e6; }
/* worker: decode to a premultiplied RGBA buffer no bigger than 256 px on the long side. Returns 1 with *out set, 0 when there is no usable picture. */
static int art_decode(const char *rom, unsigned char **out, int *ow, int *oh) {
    char *f = art_find(rom); if (!f) return 0;
    int w, h, n;
    if (!stbi_info(f, &w, &h, &n) || (long)w * h > 2000000L) { LOG("art: skip %s (%dx%d)", f, w, h); free(f); return 0; }
    int slow = getenv("R36_SLOWDOWN") ? atoi(getenv("R36_SLOWDOWN")) : 1; /* test: repeat the decode to cost what the device costs */
    unsigned char *px = stbi_load(f, &w, &h, &n, 4);
    for (int i = 1; i < slow && px; i++) { stbi_image_free(px); px = stbi_load(f, &w, &h, &n, 4); }
    if (!px) { LOG("art: decode failed %s: %s", f, stbi_failure_reason()); free(f); return 0; }
    int k = 1; while (w / k > 256 || h / k > 256) k++;
    int tw = w / k, th = h / k; unsigned char *o = malloc((size_t)tw * th * 4);
    for (int y = 0; y < th; y++) for (int x = 0; x < tw; x++) {
        unsigned sm[4] = {0, 0, 0, 0};
        for (int j = 0; j < k; j++) for (int i = 0; i < k; i++) { unsigned char *q = px + (((size_t)y * k + j) * w + (size_t)x * k + i) * 4; for (int c = 0; c < 4; c++) sm[c] += q[c]; }
        unsigned char *d = o + ((size_t)y * tw + x) * 4;
        for (int c = 0; c < 4; c++) d[c] = sm[c] / (k * k);
        for (int c = 0; c < 3; c++) d[c] = d[c] * d[3] / 255; /* premultiply */
    }
    stbi_image_free(px);
    LOG("art: %s %dx%d -> %dx%d", f, w, h, tw, th);
    free(f); *out = o; *ow = tw; *oh = th; return 1;
}
static void *art_thread(void *arg) {
    (void)arg;
    for (;;) {
        pthread_mutex_lock(&amx); while (!rq_path) pthread_cond_wait(&acv, &amx);
        char *p = rq_path; rq_path = NULL; unsigned seq = rq_seq; pthread_mutex_unlock(&amx);
        double t0 = wall_ms(); unsigned char *px = NULL; int w = 0, h = 0; art_decode(p, &px, &w, &h); double ms = wall_ms() - t0;
        pthread_mutex_lock(&amx);
        if (seq == rq_seq) { free(res_path); free(res_px); res_path = p; res_px = px; res_w = w; res_h = h; res_ready = 1; res_ms = ms; p = NULL; px = NULL; }
        pthread_mutex_unlock(&amx);
        free(p); free(px);
        push_wake(); /* the render thread may be asleep */
    }
    return NULL;
}
static void art_submit(const char *path) {
    pthread_mutex_lock(&amx); free(rq_path); rq_path = sdup(path); rq_seq++; pthread_cond_signal(&acv); pthread_mutex_unlock(&amx);
    free(art_req); art_req = sdup(path);
}
/* test injector (Mac): R36_INJECT="ms:key,ms:key" pushes real key events from a thread while the loop is idle (the scripted input keeps the loop busy, so it cannot show idle-wait bugs). keys: ret bs left right l r tab up down q */
static const char *inj_s; static pthread_t inj_th;
static unsigned long long jb_stale;   /* pad buttons that were down before the menu was up; their presses are ignored until the button is released */
static void *inj_thread(void *a) {
    (void)a; double t0 = wall_ms(); const char *p = inj_s;
    while (p && *p) {
        double at = atof(p); const char *c = strchr(p, ':'); if (!c) break; c++;
        char k[16]; int n = 0; while (*c && *c != ',' && n < 15) k[n++] = *c++; k[n] = 0; p = *c ? c + 1 : c;
        while (wall_ms() - t0 < at) usleep(1000);
        if (k[0] == 'j' && (k[1] == 'd' || k[1] == 'u')) { SDL_Event e; memset(&e, 0, sizeof e); e.type = k[1] == 'd' ? SDL_JOYBUTTONDOWN : SDL_JOYBUTTONUP; e.jbutton.button = atoi(k + 2); SDL_PushEvent(&e); continue; }   /* jd12 / ju12: pad button down / up */
        SDL_Keycode kc = !strcmp(k, "ret") ? SDLK_RETURN : !strcmp(k, "bs") ? SDLK_BACKSPACE : !strcmp(k, "left") ? SDLK_LEFT : !strcmp(k, "right") ? SDLK_RIGHT :
                         !strcmp(k, "l") ? SDLK_LEFTBRACKET : !strcmp(k, "r") ? SDLK_RIGHTBRACKET : !strcmp(k, "tab") ? SDLK_TAB : !strcmp(k, "up") ? SDLK_UP : !strcmp(k, "down") ? SDLK_DOWN : SDLK_ESCAPE;
        SDL_Event e; memset(&e, 0, sizeof e); e.type = SDL_KEYDOWN; e.key.keysym.sym = kc; SDL_PushEvent(&e);
        e.type = SDL_KEYUP; SDL_PushEvent(&e);
    }
    return NULL;
}
static Uint64 g_start, g_freq;
static double now_real(void) { return (SDL_GetPerformanceCounter() - g_start) * 1000.0 / g_freq; }
/* ---------------- UI state ----------------
 * Pages form a ring: 0..nsys-1 are the systems, nsys is Settings. Each page keeps its own selection and scroll.
 * Only the current page is drawn: a page change slides the header text and fades the body. */
typedef struct { int sel; Anim scr, bar; } List;
static List *lists;          /* lists[nsys + 1] */
static int page, back_page;
static Anim hdr_x, body_a;
static char foot[2][48], foot_prev[2][48];   /* bottom line: left and right text, now and on the page just left */
static Anim launch_fade, boot_fade; static int launching, launch_s, launch_g;
static int pend;               /* what the launch fade leads to: 0 game, else 1 + the Settings row (shut down, reboot, services) */
static int sure;               /* Shut down was picked once: a second A powers off */
enum { M_VOL, M_BRI, M_WIFI, M_BT, M_SERV, M_REBOOT, M_OFF, NSET };
static const char *set_items[NSET] = {"Volume", "Light", "Wi-Fi", "Bluetooth", "Services", "Reboot", "Shut down"};
static volatile int vol = -1, bri = -1, wifi_st = -1, bt_st = -1;
/* Settings: A on Volume or Light starts editing (left/right change the value, A keeps, B puts the old value back) */
static int edit = -1, edit_orig = -1;
static volatile int p_vol_set = -1, p_bri_set = -1;
/* Wi-Fi / Bluetooth: the row says what is happening until the toggle script ends; "failed" stays for 3 s */
#define TOGGLE_MS 20000
static volatile int busy_row = -1, fail_row = -1; static double busy_until, fail_until;
static const char *toggle_cmd(int row) {
    const char *k = row == M_WIFI ? "R36_CMD_WIFI" : "R36_CMD_BT", *def = row == M_WIFI ? "/usr/local/bin/toggle_wifi.sh" : "/usr/local/bin/toggle_bt.sh";
    const char *v = getenv(k); return v ? v : access(def, X_OK) ? NULL : def;
}
static volatile sig_atomic_t want_restart;
static void on_sig(int sg) { (void)sg; want_restart = 1; }
/* command from env or default; all of them can be replaced for the Mac test */
static const char *envcmd(const char *k, const char *def) { const char *v = getenv(k); return v ? v : def; }
/* status light (LED A, class device r36:status, dtb default on): the front end script turns it off when the menu is up; here it goes on the moment
 * the user picks Shut down or Reboot, so it stays on until power is cut. R36_LED = brightness file (tests). Direct write first (udev rule makes it writable), sudo second. */
static void led_status(int on) {
    const char *f = getenv("R36_LED"); if (!f) f = "/sys/class/leds/r36:status/brightness";
    FILE *o = fopen(f, "w");
    if (o) { fputs(on ? "1\n" : "0\n", o); fclose(o); LOG("led: %s -> %d", f, on); return; }
    if (getenv("R36_LED")) { LOG("led: cannot write %s", f); return; }
    { char c[PATH_MAX + 64]; snprintf(c, sizeof c, "echo %d | sudo tee %s >/dev/null 2>&1", on ? 1 : 0, f); if (system(c)) {} LOG("led: sudo tee %s -> %d", f, on); }
}
static int run_get(const char *cmd) { FILE *f = popen(cmd, "r"); int v = -1; if (f) { if (fscanf(f, "%d", &v) != 1) v = -1; pclose(f); } return v > 100 ? 100 : v; }
static void run_bg(const char *cmd) { char b[1024]; snprintf(b, sizeof b, "(%s) >/dev/null 2>&1 &", cmd); if (system(b)) {} }
static void run_fg(const char *cmd) { char b[1024]; snprintf(b, sizeof b, "(%s) >/dev/null 2>&1", cmd); if (system(b)) {} }
static int read_state(const char *name) {
    char p[PATH_MAX]; snprintf(p, sizeof p, "%s/%s", tmpdir_, name); FILE *f = fopen(p, "r"); int v = -1;
    if (f) { if (fscanf(f, "%d", &v) != 1) v = -1; fclose(f); } return v;
}
/* state file of the status service; without the service: no wlan0 interface means off (the service's own rule) */
static int wifi_read(void) { int w = read_state("es-wifi-state"); return w >= 0 ? w : access("/sys/class/net/wlan0", F_OK) ? 0 : 1; }
static volatile int battery = -1; static char bat_path[PATH_MAX];
static volatile int bat_state;       /* 0 on battery, 1 charging, 2 full */
static volatile int usb_st;          /* 0 no computer, 1 linked, 2 sending or receiving */
static volatile int usb_kbs, usb_up; /* transfer speed in kB/s and direction (1 = console to computer) */
static volatile int free_mb = -1;    /* free space on the games card */
static volatile int on_settings; static volatile int p_vol_steps, p_bri_steps, p_refresh, p_stop; static pthread_mutex_t pmx = PTHREAD_MUTEX_INITIALIZER; static pthread_cond_t pcv = PTHREAD_COND_INITIALIZER; static pthread_t pth; static int pth_on;
static double art_t_sel;       /* time of the last selection change */
static void poll_wake(void) { pthread_mutex_lock(&pmx); pthread_cond_signal(&pcv); pthread_mutex_unlock(&pmx); }

#define NPAGE (nsys + 1)
static List *cl(void) { return &lists[page]; }
static int count_of(void) { return page == nsys ? NSET : sys[page].ng; }
static int in_games(void) { return page < nsys; }
static const char *pname(int pg, char *b, size_t n) { if (pg == nsys) return "settings"; snprintf(b, n, "games:%s", sys[pg].name); return b; }
static void trans_log(const char *kind, int tpg, const char *what, const char *reason, double now) {
    char a[96], b[96]; LOG("transition: kind=%s from=%s to=%s %s reason=%s age=%.0fms sliding=%d", kind, pname(page, a, sizeof a), pname(tpg, b, sizeof b), what, reason, now_real() - now, !adone(&body_a, now));
}
/* keep the selected row in view: the list scrolls only when the bar gets within MARGIN rows of the edge. Starts from the scroll TARGET, so holding a key stays one smooth motion. */
#define MARGIN 1
static double scr_target(const List *p, int n) {
    double t = p->scr.to, mx = n > VIS ? n - VIS : 0;
    if (p->sel < t + MARGIN) t = p->sel - MARGIN;
    if (p->sel > t + VIS - 1 - MARGIN) t = p->sel - (VIS - 1 - MARGIN);
    return t < 0 ? 0 : t > mx ? mx : t;
}
/* put a list on row sel with no motion, the row near the middle of the window */
static void list_place(List *p, int sel, int n) {
    double t = sel - (VIS - 1) / 2.0, mx = n > VIS ? n - VIS : 0;
    p->sel = sel; ainit(&p->bar, sel); ainit(&p->scr, t < 0 ? 0 : t > mx ? mx : t);
}
static void list_select(int sel, double now) {
    List *p = cl(); int n = count_of(); if (sel < 0) sel = 0; if (sel >= n) sel = n - 1;
    if (sel == p->sel) return;
    p->sel = sel; sure = 0;
    aset(&p->scr, scr_target(p, n), now, DUR_LIST); aset(&p->bar, sel, now, DUR_LIST);
    art_t_sel = now;
}
/* games page -> games page: the frame (bar, cover box, keys, equal values) stays solid, only what differs fades */
static int keep_frame, had_sbar;
static char det[5][32], det_prev[5][32], letter, letter_prev;
/* ONE function for every page change. dir +1/-1: the header text comes from the right/left; 0: only the body fades. */
static void go(const char *kind, int tpg, int dir, const char *reason, double now) {
    trans_log(kind, tpg, "started", reason, now);
    memcpy(foot_prev, foot, sizeof foot);
    int was_set = page == nsys;
    keep_frame = !was_set && tpg != nsys; had_sbar = !was_set && count_of() > VIS;
    memcpy(det_prev, det, sizeof det); letter_prev = letter;
    page = tpg; sure = 0; edit = -1;
    int is_set = page == nsys;
    if (is_set != was_set) { on_settings = is_set; if (is_set) p_refresh = 1; poll_wake(); }
    ainit(&body_a, 0); aset(&body_a, 1, now, DUR_PAGE);
    ainit(&hdr_x, 0); if (dir) { hdr_x.from = dir > 0 ? 140 : -140; hdr_x.to = 0; hdr_x.t0 = now; hdr_x.dur = DUR_PAGE; }
    art_t_sel = now;
}
static void settings_toggle(double now) { /* Start: to Settings, and back to where you were */
    if (page == nsys) { if (back_page != nsys) go("back", back_page, -1, "leave-settings", now); return; }
    back_page = page; if (lists[nsys].sel) list_place(&lists[nsys], 0, NSET);
    go("in", nsys, 1, "open-settings", now);
}

/* battery percent (called from the poll thread only) */
static int bat_read(void) {
    int v = -1;
    if (!bat_path[0]) {
        const char *e = getenv("R36_BAT");
        if (e) snprintf(bat_path, sizeof bat_path, "%s", e);
        else {
            DIR *d = opendir("/sys/class/power_supply"); struct dirent *de;
            while (d && (de = readdir(d))) {
                if (de->d_name[0] == '.') continue;
                char p[PATH_MAX]; snprintf(p, sizeof p, "/sys/class/power_supply/%s/capacity", de->d_name);
                if (access(p, R_OK) == 0) { snprintf(bat_path, sizeof bat_path, "%s", p); break; }
            }
            if (d) closedir(d);
            if (!bat_path[0]) snprintf(bat_path, sizeof bat_path, "-");
        }
    }
    if (bat_path[0] != '-' || bat_path[1]) { FILE *f = fopen(bat_path, "r"); if (f) { if (fscanf(f, "%d", &v) != 1) v = -1; fclose(f); } }
    if (v > 100) v = 100;
    return v;
}
static int read_word(const char *path, char *o, int n) {
    FILE *f = fopen(path, "r"); o[0] = 0; if (!f) return 0; if (fgets(o, n, f)) o[strcspn(o, "\n")] = 0; fclose(f); return o[0] != 0;
}
/* "Charging" / "Full" / "Discharging" next to the capacity file */
static int chg_read(void) {
    if (bat_path[0] == '-' && !bat_path[1]) return 0;
    char p[PATH_MAX], w[32]; const char *sl = strrchr(bat_path, '/');
    snprintf(p, sizeof p, "%.*sstatus", sl ? (int)(sl - bat_path + 1) : 0, bat_path);
    read_word(p, w, sizeof w);
    return !strcmp(w, "Charging") ? 1 : !strcmp(w, "Full") ? 2 : 0;
}
static long long read_ll(const char *p) { char w[32]; return read_word(p, w, sizeof w) ? atoll(w) : -1; }
/* USB link to a computer: the device controller says "configured"; bytes on usb0 give the speed. */
static int usb_read(double now_ms) {
    static char udc[PATH_MAX]; static long long rx0 = -1, tx0 = -1; static double t0;
    if (!udc[0]) {
        const char *e = getenv("R36_UDC");
        if (e) snprintf(udc, sizeof udc, "%s", e);
        else { DIR *d = opendir("/sys/class/udc"); struct dirent *de;
            while (d && (de = readdir(d))) if (de->d_name[0] != '.') { snprintf(udc, sizeof udc, "/sys/class/udc/%s/state", de->d_name); break; }
            if (d) closedir(d); }
    }
    char w[32] = ""; if (udc[0]) read_word(udc, w, sizeof w);
    int st = !strcmp(w, "configured"), kbs = 0, up = 0;
    if (st) {
        const char *nd = getenv("R36_NETDEV") ? getenv("R36_NETDEV") : "/sys/class/net/usb0";
        char p[PATH_MAX]; snprintf(p, sizeof p, "%s/statistics/rx_bytes", nd); long long rx = read_ll(p);
        snprintf(p, sizeof p, "%s/statistics/tx_bytes", nd); long long tx = read_ll(p);
        if (rx0 >= 0 && rx >= 0 && tx >= 0 && now_ms > t0 + 100) {
            double dt = (now_ms - t0) / 1000.0, r = (rx - rx0) / dt / 1000.0, s = (tx - tx0) / dt / 1000.0;
            if (r + s >= 100) { st = 2; up = s > r; kbs = (int)(up ? s : r); }   /* below 100 kB/s it is only background traffic */
        }
        rx0 = rx; tx0 = tx; t0 = now_ms;
    } else rx0 = tx0 = -1;
    int ch = st != usb_st || kbs / 100 != usb_kbs / 100 || up != usb_up;
    usb_st = st; usb_kbs = kbs; usb_up = up;
    return ch;
}
static int free_read(void) {
    struct statvfs v; const char *p = root2 && root2[0] && !access(root2, F_OK) ? root2 : root1;
    if (statvfs(p, &v)) return -1;
    return (int)((unsigned long long)v.f_bavail * v.f_frsize / 1000000ULL);
}

/* Poll thread: everything that touches sysfs, /tmp files or runs a command. The render thread only reads the ints.
 * It wakes the render thread only when a shown value changed, so an idle menu draws nothing. */
static void *poll_thread(void *arg) {
    (void)arg; double last_bat = -1e9, last_hw = -1e9, last_usb = -1e9, last_free = -1e9;
    for (;;) {
        double t0 = wall_ms(); int ch = 0;
        if (t0 - last_bat >= 2000) { int v = bat_read(), c = chg_read(); if (v != battery || c != bat_state) { battery = v; bat_state = c; ch = 1; } last_bat = t0; }
        if (t0 - last_usb >= 900) { ch |= usb_read(t0); last_usb = t0; }
        if (t0 - last_free >= 30000) { int v = free_read(); if (v != free_mb) { free_mb = v; ch = 1; } last_free = t0; }
        { int w = wifi_read(), b = read_state("es-bt-state"); if (w != wifi_st || b != bt_st) { wifi_st = w; bt_st = b; ch = 1; } }
        while (p_vol_steps) { int d = p_vol_steps > 0 ? 1 : -1; p_vol_steps -= d; double a = wall_ms();
            run_fg(d > 0 ? envcmd("R36_VOL_UP", "amixer -q sset Master 5%+") : envcmd("R36_VOL_DOWN", "amixer -q sset Master 5%-"));
            vol = run_get(envcmd("R36_VOL_GET", "amixer sget Master | awk -F'[][]' '/%/ {gsub(\"%\",\"\",$2); print $2; exit}'")); LOG("volume: %d (%.0fms)", vol, wall_ms() - a); ch = 1; }
        while (p_bri_steps) { int d = p_bri_steps > 0 ? 1 : -1; p_bri_steps -= d; double a = wall_ms();
            run_fg(d > 0 ? envcmd("R36_BRI_UP", "brightnessctl s 5%+") : envcmd("R36_BRI_DOWN", "brightnessctl s 5%-"));
            bri = run_get(envcmd("R36_BRI_GET", "brightnessctl -m | cut -d, -f4 | tr -d %")); LOG("brightness: %d (%.0fms)", bri, wall_ms() - a); ch = 1; }
        if (p_vol_set >= 0) { int v = p_vol_set; p_vol_set = -1; char c[1024]; snprintf(c, sizeof c, "%s %d%%", envcmd("R36_VOL_SET", "amixer -q sset Master"), v); run_fg(c);
            vol = run_get(envcmd("R36_VOL_GET", "amixer sget Master | awk -F'[][]' '/%/ {gsub(\"%\",\"\",$2); print $2; exit}'")); LOG("volume: back to %d", vol); ch = 1; }
        if (p_bri_set >= 0) { int v = p_bri_set; p_bri_set = -1; char c[1024]; snprintf(c, sizeof c, "%s %d%%", envcmd("R36_BRI_SET", "brightnessctl s"), v); run_fg(c);
            bri = run_get(envcmd("R36_BRI_GET", "brightnessctl -m | cut -d, -f4 | tr -d %")); LOG("brightness: back to %d", bri); ch = 1; }
        if (busy_row >= 0) { int rc = read_state("r36-toggle-rc");
            if (rc == 0) { LOG("toggle: %s done", set_items[busy_row]); busy_row = -1; p_refresh = 2; ch = 1; }
            else if (rc > 0 || t0 > busy_until) { LOG("toggle: %s failed (%s %d)", set_items[busy_row], rc > 0 ? "exit" : "timeout", rc); fail_row = busy_row; fail_until = t0 + 3000; busy_row = -1; ch = 1; } }
        if (fail_row >= 0 && t0 > fail_until) { fail_row = -1; ch = 1; }
        if (p_refresh) { int r = p_refresh; p_refresh = 0;
            if (r == 1) { vol = run_get(envcmd("R36_VOL_GET", "amixer sget Master | awk -F'[][]' '/%/ {gsub(\"%\",\"\",$2); print $2; exit}'")); bri = run_get(envcmd("R36_BRI_GET", "brightnessctl -m | cut -d, -f4 | tr -d %")); ch = 1; }
            else usleep(1000000); /* after a toggle: give the status daemon a moment, then re-read the state files */
            { int w = wifi_read(), b = read_state("es-bt-state"); if (w != wifi_st || b != bt_st) { wifi_st = w; bt_st = b; ch = 1; } } }
        if (on_settings && t0 - last_hw >= 1000) { /* the hardware keys change the volume outside the menu (ogage): show the real value while Settings is shown */
            int v = run_get(envcmd("R36_VOL_GET", "amixer sget Master | awk -F'[][]' '/%/ {gsub(\"%\",\"\",$2); print $2; exit}'")), b = run_get(envcmd("R36_BRI_GET", "brightnessctl -m | cut -d, -f4 | tr -d %"));
            if (v != vol || b != bri) { vol = v; bri = b; ch = 1; } last_hw = t0; }
        if (ch) push_wake();
        struct timespec ts; clock_gettime(CLOCK_REALTIME, &ts); ts.tv_sec += 1;
        pthread_mutex_lock(&pmx); if (!p_vol_steps && !p_bri_steps && p_vol_set < 0 && p_bri_set < 0 && !p_refresh && !p_stop) pthread_cond_timedwait(&pcv, &pmx, &ts); int st = p_stop; pthread_mutex_unlock(&pmx);
        if (st) break;
    }
    return NULL;
}
/* left/right in the Volume and Brightness rows: the poll thread runs the command and reads the new value back */
static void set_adjust(int row, int dir) {
    if (row == M_VOL) p_vol_steps += dir;
    else if (row == M_BRI) { if (dir < 0 && bri >= 0 && bri <= 5) return; /* never turn the screen fully dark */ p_bri_steps += dir; }
    else return;
    poll_wake();
}
static void set_pick(double now) {
    int row = lists[nsys].sel;
    if (row == M_WIFI || row == M_BT) {
        const char *cmd = toggle_cmd(row);
        if (!cmd || busy_row >= 0) return;
        char rc[PATH_MAX], c[PATH_MAX + 1100]; snprintf(rc, sizeof rc, "%s/r36-toggle-rc", tmpdir_); unlink(rc);
        snprintf(c, sizeof c, "(%s); echo $? > '%s'", cmd, rc);
        fail_row = -1; busy_until = wall_ms() + TOGGLE_MS; busy_row = row; run_bg(c);
        LOG("toggle: %s", set_items[row]); poll_wake(); return;
    }
    if (row == M_VOL || row == M_BRI) { edit = row; edit_orig = row == M_VOL ? vol : bri; LOG("edit: %s from %d", set_items[row], edit_orig); return; }
    if (row == M_OFF && !sure) { sure = 1; LOG("settings: shut down asked, press again"); return; }
    if (row == M_OFF || row == M_REBOOT) led_status(1);
    launching = 1; pend = row + 1; ainit(&launch_fade, 0); aset(&launch_fade, 1, now, row != M_SERV ? 2 * OUT_MS + OUT_HOLD : DUR_LAUNCH);
}
static void edit_end(int undo) {
    if (edit < 0) return;
    if (undo && edit_orig >= 0) {
        if (edit == M_VOL) { p_vol_steps = 0; p_vol_set = edit_orig; } else { p_bri_steps = 0; p_bri_set = edit_orig; }
        poll_wake();
    }
    LOG("edit: %s %s", set_items[edit], undo ? "undone" : "kept"); edit = -1;
}
static void do_launch(double now) {
    if (!in_games() || launching) return;
    launching = 1; pend = 0; launch_s = page; launch_g = lists[page].sel; ainit(&launch_fade, 0); aset(&launch_fade, 1, now, DUR_LAUNCH);
}

/* ---- details of the games: size, saves, plays ---- */
static long long file_size(const char *path, int depth) { /* a .cue or .m3u is a small list: add up the files it names */
    struct stat st; if (stat(path, &st)) return -1;
    const char *d = strrchr(path, '.'); long long sum = st.st_size;
    if (depth < 2 && d && (!strcasecmp(d, ".cue") || !strcasecmp(d, ".m3u")) && st.st_size < 65536) {
        FILE *f = fopen(path, "r"); char l[1024];
        while (f && fgets(l, sizeof l, f)) {
            char *a = l, *b; l[strcspn(l, "\r\n")] = 0; while (*a == ' ' || *a == '\t') a++;
            if (!strcasecmp(d, ".cue")) { if (strncasecmp(a, "FILE", 4)) continue; a = strchr(a, '"'); if (!a) continue; a++; b = strchr(a, '"'); if (!b) continue; *b = 0; }
            else if (!*a || *a == '#') continue;
            char p[PATH_MAX]; const char *sl = strrchr(path, '/'); snprintf(p, sizeof p, "%.*s%s", sl ? (int)(sl - path + 1) : 0, path, a);
            long long z = file_size(p, depth + 1); if (z > 0) sum += z;
        }
        if (f) fclose(f);
    }
    return sum;
}
/* does file name fn belong to a save of the ROM with stem (name without extension)? */
static int save_ext(const char *fn) { const char *e = strrchr(fn, '.'); return e && (!strcmp(e, ".srm") || !strcmp(e, ".sav") || !strcmp(e, ".mcr") || !strncmp(e, ".state", 6) || !strcmp(e, ".auto") || !strcmp(e, ".png")); }
static int is_save_of(const char *fn, const char *stem) {
    size_t n = strlen(stem); if (strncmp(fn, stem, n) || fn[n] != '.') return 0;
    const char *e = fn + n + 1;
    return !strcmp(e, "srm") || !strcmp(e, "sav") || !strcmp(e, "mcr") || !strncmp(e, "state", 5);
}
static void save_dir(Sys *s, const char *dir, int depth) {
    DIR *d = opendir(dir); if (!d) return; struct dirent *e;
    while ((e = readdir(d))) {
        if (e->d_name[0] == '.') continue;
        if (!strchr(e->d_name, '.') || e->d_type == DT_DIR) { if (depth > 0) { char p[PATH_MAX]; snprintf(p, sizeof p, "%s/%s", dir, e->d_name); save_dir(s, p, depth - 1); } continue; }
        if (!save_ext(e->d_name)) continue;
        for (int i = 0; i < s->ng; i++) if (!s->g[i].save && is_save_of(e->d_name, s->g[i].name)) s->g[i].save = 1;
    }
    closedir(d);
}
/* once per system, the first time it is shown. Only RetroArch saves can be matched to a ROM name; other emulators show "-". */
static void saves_scan(Sys *s) {
    if (s->saves_done) return; s->saves_done = 1;
    s->saves_known = !s->tool && (strstr(s->cmd, "retroarch") || !strncmp(s->emu, "retroarch", 9)); if (!s->saves_known) return;
    double t0 = wall_ms();
    const char *dirs = getenv("R36_SAVEDIRS") ? getenv("R36_SAVEDIRS") : "/home/ark/.config/retroarch/saves:/home/ark/.config/retroarch/states:/home/ark/.config/retroarch32/saves:/home/ark/.config/retroarch32/states";
    while (*dirs) {
        const char *c = strchr(dirs, ':'); size_t n = c ? (size_t)(c - dirs) : strlen(dirs);
        char p[PATH_MAX]; snprintf(p, sizeof p, "%.*s", (int)n, dirs); save_dir(s, p, 0); size_t l = strlen(p);
        snprintf(p + l, sizeof p - l, "/%s", s->sub); save_dir(s, p, 1);        /* sorted by content folder, then by core */
        dirs += n + (c ? 1 : 0);
    }
    { char p[PATH_MAX]; snprintf(p, sizeof p, "%s/%s", root1, s->sub); save_dir(s, p, 0); snprintf(p, sizeof p, "%s/%s", root2, s->sub); save_dir(s, p, 0); }
    LOG("saves: %s scanned in %.0fms", s->name, wall_ms() - t0);
}
/* <root>/.r36menu-state: where the user is. "page<TAB>name", "back<TAB>name" (the page under Settings), "set<TAB>row" (the Settings cursor), "sel<TAB>system<TAB>game path". */
static const char *page_key(int pg) { return pg == nsys ? "settings" : sys[pg].name; }
static int page_of(const char *k) { if (!strcmp(k, "settings")) return nsys; for (int i = 0; i < nsys; i++) if (!strcmp(sys[i].name, k)) return i; return -1; }
/* power: shutting down or rebooting from Settings. Next start shows the page under Settings, not the Shut down row. */
static void state_save(int power) {
    static char *last; char *buf = NULL; size_t len = 0; if (!lists) return;
    FILE *m = open_memstream(&buf, &len); if (!m) return;
    fprintf(m, "page\t%s\nback\t%s\n", page_key(power && page == nsys ? back_page : page), page_key(back_page));
    fprintf(m, "set\t%d\n", power ? 0 : lists[nsys].sel);
    for (int i = 0; i < nsys; i++) if (lists[i].sel > 0 && lists[i].sel < sys[i].ng) fprintf(m, "sel\t%s\t%s\n", sys[i].name, sys[i].g[lists[i].sel].path);
    fclose(m);
    if (last && !strcmp(last, buf)) { free(buf); return; }
    char pp[PATH_MAX], tp[PATH_MAX + 8]; snprintf(pp, sizeof pp, "%s/.r36menu-state", root1); snprintf(tp, sizeof tp, "%s.new", pp);
    FILE *f = fopen(tp, "w"); if (!f) { free(buf); return; }
    int ok = fputs(buf, f) >= 0; ok = !fflush(f) && !fsync(fileno(f)) && ok; fclose(f);
    if (ok && !rename(tp, pp)) { free(last); last = buf; } else free(buf);
}
static void state_load(void) {
    char pp[PATH_MAX]; snprintf(pp, sizeof pp, "%s/.r36menu-state", root1); FILE *f = fopen(pp, "r"); if (!f) return;
    char l[PATH_MAX + 128];
    while (fgets(l, sizeof l, f)) {
        l[strcspn(l, "\n")] = 0; char *a = strchr(l, '\t'); if (!a) continue; *a++ = 0;
        if (!strcmp(l, "page") || !strcmp(l, "back")) { int pg = page_of(a); if (pg >= 0) *(l[0] == 'p' ? &page : &back_page) = pg; }
        else if (!strcmp(l, "set")) { int r = atoi(a); if (r >= 0 && r < NSET) list_place(&lists[nsys], r, NSET); }
        else if (!strcmp(l, "sel")) {
            char *b = strchr(a, '\t'); if (!b) continue; *b++ = 0; int i = page_of(a); if (i < 0 || i >= nsys) continue;
            for (int g = 0; g < sys[i].ng; g++) if (!strcmp(sys[i].g[g].path, b)) { list_place(&lists[i], g, sys[i].ng); break; }
        }
    }
    fclose(f);
}
/* <root>/.r36menu-plays: one line per game "count<TAB>epoch<TAB>path" */
static void plays_path(char *o, size_t n) { snprintf(o, n, "%s/.r36menu-plays", root1); }
static void plays_load(void) {
    char pp[PATH_MAX]; plays_path(pp, sizeof pp); FILE *f = fopen(pp, "r"); if (!f) return;
    char l[PATH_MAX + 64];
    while (fgets(l, sizeof l, f)) {
        l[strcspn(l, "\n")] = 0; char *a = strchr(l, '\t'); if (!a) continue; char *b = strchr(a + 1, '\t'); if (!b) continue; b++;
        for (int i = 0; i < nsys; i++) for (int g = 0; g < sys[i].ng; g++) if (!strcmp(sys[i].g[g].path, b)) { sys[i].g[g].plays = atoi(l); sys[i].g[g].last = atol(a + 1); }
    }
    fclose(f);
}
static void plays_add(const char *path) {
    char pp[PATH_MAX], tp[PATH_MAX + 8]; plays_path(pp, sizeof pp); snprintf(tp, sizeof tp, "%s.new", pp);
    FILE *o = fopen(tp, "w"); if (!o) { LOG("plays: cannot write %s", tp); return; }
    FILE *f = fopen(pp, "r"); char l[PATH_MAX + 64]; int count = 0;
    while (f && fgets(l, sizeof l, f)) {
        char *a = strchr(l, '\t'), *b = a ? strchr(a + 1, '\t') : NULL; if (!b) continue;
        size_t n = strcspn(b + 1, "\n");
        if (strlen(path) == n && !strncmp(b + 1, path, n)) count = atoi(l); else fputs(l, o);
    }
    if (f) fclose(f);
    fprintf(o, "%d\t%ld\t%s\n", count + 1, (long)time(NULL), path);
    fflush(o); fsync(fileno(o)); fclose(o); if (rename(tp, pp)) LOG("plays: rename failed");
}

/* render thread, once per frame: request a picture, take the ready buffer, upload one chunk. Never while an animation runs, never before the selection rested 120 ms.
 * The selected game comes first, then the rows below and above it, so the next press already has its picture. */
static const char *art_want(void) {
    if (!in_games() || launching) return NULL;
    static const int near[] = {0, 1, -1};
    for (int k = 0; k < 3; k++) { int i = lists[page].sel + near[k]; if (i >= 0 && i < sys[page].ng && art_slot(sys[page].g[i].path) < 0) return sys[page].g[i].path; }
    return NULL;
}
static int art_pending(void) { return art_want() != NULL; }
static void art_step(double now, int animating) {
    const char *want = art_want();
    if (!want || animating || now - art_t_sel < 120) return;
    const char *sel = sys[page].g[lists[page].sel].path;
    if (up_px && strcmp(up_path, want)) art_drop_upload();
    if (!up_px) {
        char *rp = NULL; unsigned char *rx = NULL; int rw = 0, rh = 0, ready = 0; double rms = 0;
        pthread_mutex_lock(&amx); if (res_ready) { rp = res_path; rx = res_px; rw = res_w; rh = res_h; rms = res_ms; res_path = NULL; res_px = NULL; res_ready = 0; ready = 1; } pthread_mutex_unlock(&amx);
        if (ready) {
            free(art_req); art_req = NULL;   /* answered: a picture pushed out of the cache can be asked for again */
            if (rp && !strcmp(rp, want)) {
                if (!rx) { LOG("art: none for %s (worker %.1fms)", want, rms); art_store(rp, 0, 0, 0, sel, now); return; }
                up_px = rx; up_w = rw; up_h = rh; up_row = 0; up_chunks = 0; up_max = 0; up_path = rp; up_t0 = wall_ms();
                glGenTextures(1, &up_tex); glBindTexture(GL_TEXTURE_2D, up_tex); glPixelStorei(GL_UNPACK_ALIGNMENT, 4);
                glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, up_w, up_h, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL); make_tex_params(GL_LINEAR);
                LOG("art: worker %.1fms, upload start %dx%d", rms, up_w, up_h);
            } else { free(rp); free(rx); }
        }
    }
    if (up_px) { /* one chunk */
        double a = wall_ms(); int rows = ART_CHUNK / (up_w * 4); if (rows < 1) rows = 1; if (up_row + rows > up_h) rows = up_h - up_row;
        glBindTexture(GL_TEXTURE_2D, up_tex);
        glTexSubImage2D(GL_TEXTURE_2D, 0, 0, up_row, up_w, rows, GL_RGBA, GL_UNSIGNED_BYTE, up_px + (size_t)up_row * up_w * 4);
        up_row += rows; up_chunks++; double c = wall_ms() - a; if (c > up_max) up_max = c;
        if (up_row >= up_h) {
            LOG("art: upload done %dx%d chunks=%d max_chunk=%.2fms total=%.1fms", up_w, up_h, up_chunks, up_max, wall_ms() - up_t0);
            art_store(up_path, up_tex, up_w, up_h, sel, now); up_path = NULL; up_tex = 0; free(up_px); up_px = NULL;
        }
        return;
    }
    if (!art_req || strcmp(art_req, want)) art_submit(want);
}

/* ---------------- draw ---------------- */
static void set_clip(int on) {
    if (on) { glEnable(GL_SCISSOR_TEST); glScissor(0, (int)((H - (LY + VIS * RH)) * (float)dh / H), dw, (int)(VIS * RH * (float)dh / H)); }
    else glDisable(GL_SCISSOR_TEST);
}
/* grayscale only: v is the gray level 0..1 */
static void box(float x, float y, float w, float h, float v, float a) { rect(x, y, w, h, v, v, v, a); }
static void label(float x, float y, int sc, const char *s, int cols, float v, float a) { text(x, y, sc, s, cols, v, v, v, a); }
static void rlabel(float right, float y, int sc, const char *s, float v, float a) { text(right - textlen(s) * 8 * sc, y, sc, s, 0, v, v, v, a); }

static const char *page_name(int pg, char *o, size_t n) { /* short upper-case name for the header: "GBA", "SETTINGS" */
    const char *s = pg == nsys ? "settings" : sys[pg].name; size_t k = 0;
    for (; s[k] && k + 1 < n; k++) o[k] = s[k] >= 'a' && s[k] <= 'z' ? s[k] - 32 : s[k];
    o[k] = 0; return o;
}
static void draw_header(double now) {
    float dx = (float)aval(&hdr_x, now);
    {
        char a[40], b[48], c[48];
        page_name(page, a, sizeof a); int sc = textlen(a) <= 14 ? 3 : 2;
        rlabel(W / 2 + textlen(a) * 4 * sc + dx, sc == 3 ? 30 : 34, sc, a, 1, 1);
        if (NPAGE > 1) {
            page_name((page + NPAGE - 1) % NPAGE, a, sizeof a); snprintf(b, sizeof b, "L %.10s", a); label(8 + dx, 35, 2, b, 0, 0.4f, 1);
            page_name((page + 1) % NPAGE, a, sizeof a); snprintf(c, sizeof c, "%.10s R", a); rlabel(W - 8 + dx, 35, 2, c, 0.4f, 1);
        }
    }
    box(8, 58, W - 16, 1, 0.27f, 1);   /* the divider never moves */
    flush(atlas, GL_NEAREST);          /* before the list turns on its clip area */
}
static void ago(long t, char *o, size_t n) {
    long d = (long)time(NULL) - t;
    if (t <= 0) snprintf(o, n, "never"); else if (d < -60) snprintf(o, n, "-");   /* the console clock went back */
    else if (d < 3600) snprintf(o, n, "just now"); else if (d < 86400) snprintf(o, n, "%ld h ago", d / 3600);
    else if (d < 2 * 86400) snprintf(o, n, "yesterday"); else if (d < 365 * 86400L) snprintf(o, n, "%ld days ago", d / 86400); else snprintf(o, n, "long ago");
}
static void sizestr(long long z, char *o, size_t n) {
    if (z < 0) snprintf(o, n, "-"); else if (z >= 1000000000LL) snprintf(o, n, "%.2f GB", z / 1e9);
    else if (z >= 1000000) snprintf(o, n, "%.1f MB", z / 1e6); else snprintf(o, n, "%lld kB", (z + 999) / 1000);
}
/* bottom line: what stays the same from one page to the next does not fade; only changed text does */
static void draw_footer(double now) {
    float pa = (float)aval(&body_a, now); if (pa > 1) pa = 1;
    List *p = cl(); int r = p->sel; foot[0][0] = foot[1][0] = 0;
    if (page == nsys) {
        const char *ok = invert ? "B" : "A", *no = invert ? "A" : "B";
        if (free_mb >= 0 && edit < 0) { if (free_mb >= 10000) snprintf(foot[0], sizeof foot[0], "FREE %.1f GB", free_mb / 1000.0); else snprintf(foot[0], sizeof foot[0], "FREE %d MB", free_mb); }
        if (edit >= 0) snprintf(foot[1], sizeof foot[1], "< > change  %s keep  %s undo", ok, no);
        else if (r == M_VOL || r == M_BRI) snprintf(foot[1], sizeof foot[1], "%s change", ok);
        else if ((r == M_WIFI || r == M_BT) && busy_row >= 0) snprintf(foot[1], sizeof foot[1], "please wait");
        else if ((r == M_WIFI || r == M_BT) && toggle_cmd(r)) snprintf(foot[1], sizeof foot[1], "%s turn %s", ok, (r == M_WIFI ? wifi_st : bt_st) > 0 ? "off" : "on");
        else if (r >= M_SERV) snprintf(foot[1], sizeof foot[1], "%s select", ok);
    } else { snprintf(foot[0], sizeof foot[0], "%d/%d", r + 1, count_of()); snprintf(foot[1], sizeof foot[1], "* favorite  S save"); }
    box(8, 456, W - 16, 1, 0.27f, 1);
    if (foot[0][0]) label(8, 462, 2, foot[0], 0, page == nsys ? 0.4f : 0.8f, strcmp(foot[0], foot_prev[0]) ? pa : 1);
    if (foot[1][0]) rlabel(W - 8, 462, 2, foot[1], 0.4f, strcmp(foot[1], foot_prev[1]) ? pa : 1);
    flush(atlas, GL_NEAREST);
}
static void draw_body(double now) {
    float pa = (float)aval(&body_a, now); if (pa <= 0.003f && !keep_frame) return;
    float sa = keep_frame ? 1 : pa;   /* alpha of the parts that every games page has */
    List *p = cl(); int n = count_of(); int games = in_games();
    double scr = aval(&p->scr, now), bar = aval(&p->bar, now);
    int lw = games ? LW : W - 16;
    set_clip(1);
    box(LX, LY + (float)(bar - scr) * RH, lw, RH - 2, 1, sa);
    int i0 = (int)floor(scr) - 1; if (i0 < 0) i0 = 0;
    for (int i = i0; i < n && i <= scr + VIS + 1; i++) {
        float y = LY + (float)(i - scr) * RH + 3;
        int on = fabs(i - bar) < 0.5; float fg = on ? 0.0f : 0.67f, dim = on ? 0.0f : 0.4f;
        const char *name; char val[32] = ""; int pct = -2;   /* -2: no bar in this row */
        if (edit >= 0 && i != edit) fg = 0.25f, dim = 0.2f;
        if (page == nsys) {
            name = set_items[i];
            if (i == M_VOL || i == M_BRI) { pct = i == M_VOL ? vol : bri; if (pct >= 0) snprintf(val, sizeof val, "%4d%%", pct); else pct = -1, snprintf(val, sizeof val, "    ?"); }
            else if (i == M_WIFI || i == M_BT) { int st = i == M_WIFI ? wifi_st : bt_st;
                snprintf(val, sizeof val, "%s", busy_row == i ? (st < 0 ? "working ..." : st == 0 ? "turning on ..." : "turning off ...") : fail_row == i ? "failed" : !toggle_cmd(i) ? "not available" : st < 0 ? "?" : st == 0 ? "off" : "on"); }
            else if (i == M_OFF && sure) snprintf(val, sizeof val, "press %s again", invert ? "B" : "A");
        } else {
            const Game *g = &sys[page].g[i]; name = g->name;
            char mk[4] = {g->fav ? '*' : ' ', g->save ? 'S' : ' ', 0};
            if (g->fav || g->save) rlabel(LX + LW - 8, y, 2, mk, dim, pa);
        }
        label(LX + 8, y, 2, name, games ? (sys[page].g[i].fav || sys[page].g[i].save ? 21 : 23) : (lw - 24) / 16 - (int)strlen(val), fg, pa);
        if (val[0]) rlabel(LX + lw - 8, y, 2, val, dim, pa);
        if (pct > -2) { /* 20 segments of 5% each; the arrows show only while editing */
            float bx = LX + lw - 8 - 5 * 16 - 12 - 16 - 200;
            for (int k = 0; k < 20; k++) box(bx + k * 10, y + 1, 8, 14, k * 5 < pct ? fg : on ? 0.75f : 0.15f, pa);
            if (edit == i) { label(bx - 24, y, 2, "<", 0, fg, pa); label(bx + 206, y, 2, ">", 0, fg, pa); }
        }
    }
    flush(atlas, GL_NEAREST);
    set_clip(0);
    if (!games) {
        flush(atlas, GL_NEAREST); return;
    }
    if (n > VIS) {
        float tr = VIS * RH, th = (float)VIS / n * tr; if (th < 20) th = 20;
        float ta = keep_frame && had_sbar ? 1 : pa;
        box(414, LY, 2, tr, 0.13f, ta); box(414, LY + (float)(scr / (n - VIS)) * (tr - th), 2, th, 0.8f, ta);
    }
    /* cover box (placeholder; the picture is drawn later, on top) and the details of the selected game */
    Sys *s = &sys[page]; Game *g = &s->g[p->sel];
    if (g->size == -1) { g->size = file_size(g->path, 0); if (g->size < 0) g->size = -2; }   /* one stat per game, the first time it is selected */
    box(AX, AY, AW, AH, 0.2f, sa);
    { char L[2] = {g->name[0] ? g->name[0] : '?', 0}; if (L[0] >= 'a' && L[0] <= 'z') L[0] -= 32; letter = L[0]; label(AX + AW / 2 - 32, AY + AH / 2 - 32, 8, L, 1, 0.4f, letter == letter_prev ? sa : pa); }
    char (*v)[32] = det; static const char *k[5] = {"size", "card", "played", "last", "save"};
    sizestr(g->size, v[0], sizeof det[0]);
    snprintf(v[1], sizeof det[0], "%s", s->tool ? "-" : root2 && root2[0] && !strncmp(g->path, root2, strlen(root2)) && g->path[strlen(root2)] == '/' ? "games" : "system");
    if (g->plays) snprintf(v[2], sizeof det[0], "%d time%s", g->plays, g->plays == 1 ? "" : "s"); else snprintf(v[2], sizeof det[0], "never");
    ago(g->last, v[3], sizeof det[0]);
    snprintf(v[4], sizeof det[0], "%s", !s->saves_known ? "-" : g->save ? "yes" : "none");
    for (int i = 0; i < 5; i++) { label(AX, 282 + i * 22, 2, k[i], 0, 0.4f, sa); rlabel(W - 8, 282 + i * 22, 2, v[i], 0.8f, strcmp(v[i], det_prev[i]) ? pa : sa); }
    flush(atlas, GL_NEAREST);
}
static void draw_art(double now) {
    if (!in_games()) return;
    int k = art_slot(sys[page].g[lists[page].sel].path); if (k < 0 || !arts[k].tex) return;
    arts[k].used = ++art_tick;
    float pa = (float)aval(&body_a, now); if (pa < 0.003f) return;
    double f = k == art_fresh ? aval(&art_fade, now) : 1; float sc = 0.95f + 0.05f * (float)f;
    float w = AW, h = AH, ratio = (float)arts[k].w / arts[k].h;
    if (ratio > 1) h = AW / ratio; else w = AH * ratio;
    box(AX, AY, AW, AH, 0, pa * (float)f);   /* the letter of the placeholder must not show around a narrow picture */
    flush(atlas, GL_NEAREST);
    w *= sc; h *= sc;
    quad(AX + (AW - w) / 2, AY + (AH - h) / 2, w, h, 0, 0, 1, 1, 1, 1, 1, pa * (float)f);
    flush(arts[k].tex, GL_LINEAR);
}
/* top strip: USB link on the left, battery on the right */
static void draw_status(void) {
    char u[48];
    if (usb_st == 2) snprintf(u, sizeof u, "USB %s %.1f MB/s", usb_up ? "UP" : "DOWN", usb_kbs / 1000.0);
    else snprintf(u, sizeof u, "%s", usb_st ? "USB LINKED" : "USB -");
    label(8, 6, 2, u, 0, usb_st == 2 ? 1.0f : usb_st ? 0.67f : 0.3f, 1);
    if (battery >= 0) {
        char b[24]; int low = battery <= 15 && !bat_state;
        snprintf(b, sizeof b, bat_state == 2 ? "%d%% FULL" : bat_state == 1 ? "+ %d%%" : low ? "! %d%%" : "%d%%", battery);
        if (low) box(592 - textlen(b) * 16 - 6, 3, textlen(b) * 16 + 10, 22, 1, 1);
        rlabel(592, 6, 2, b, low ? 0.0f : 0.8f, 1);
        box(600, 7, 28, 1, 0.8f, 1); box(600, 20, 28, 1, 0.8f, 1); box(600, 7, 1, 14, 0.8f, 1); box(627, 7, 1, 14, 0.8f, 1); box(629, 11, 3, 6, 0.8f, 1);
        box(602, 9, 24 * battery / 100.0f, 10, 0.8f, 1);
    }
    flush(atlas, GL_NEAREST);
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
    if (s->tool) { /* tool: free the screen, gptokeyb for the buttons, script on tty1, then the menu comes back. /tmp/game-running is NOT set. */
        const char *tty = envcmd("R36_TTY", "/dev/tty1"), *gp = envcmd("R36_GPTOKEYB", "/opt/inttools/gptokeyb"), *gk = envcmd("R36_GPTK", "/opt/inttools/keys.gptk");
        char qt[PATH_MAX], qg[PATH_MAX], qk[PATH_MAX]; sq(qt, sizeof qt, tty); sq(qg, sizeof qg, gp); sq(qk, sizeof qk, gk);
        size_t n = strlen(q) + strlen(qt) + strlen(qg) + strlen(qk) + 900; char *r = malloc(n);
        snprintf(r, n, "export TERM=linux; T=%s; G=%s; K=%s; GP=\n"
            "sudo chmod 666 \"$T\" 2>/dev/null; printf '\\033c' > \"$T\" 2>/dev/null\n"
            "if [ -x \"$G\" ] && [ -f \"$K\" ] && [ -z \"$(pgrep -f gptokeyb)\" ]; then\n"
            "  sudo chmod 666 /dev/uinput 2>/dev/null; SDL_GAMECONTROLLERCONFIG_FILE=/opt/inttools/gamecontrollerdb.txt \"$G\" -c \"$K\" >/dev/null 2>&1 & GP=$!\n"
            "fi\n"
            "bash %s > \"$T\" 2>&1 < \"$T\"\n"
            "if [ -n \"$GP\" ]; then kill $GP 2>/dev/null; sleep 0.1; kill -9 $GP 2>/dev/null; wait $GP 2>/dev/null; fi\n"
            "printf '\\033c' > \"$T\" 2>/dev/null", qt, qg, qk, q);
        return r;
    }
    char *a = subst(s->cmd, "%ROM%", q), *b = subst(a, "%EMULATOR%", s->emu), *c = subst(b, "%CORE%", s->core), *d = subst(c, "%GOVERNOR%", s->gov);
    free(a); free(b); free(c);
    /* ES hooks: every executable in <hookdir>/game-start before the game, <hookdir>/game-end after it; arguments: event, rom path, name, name */
    const char *hd = envcmd("R36_HOOKDIR", "/home/ark/.emulationstation/scripts");
    char qh[PATH_MAX * 2], qn[PATH_MAX]; sq(qh, sizeof qh, hd); sq(qn, sizeof qn, g->name);
    size_t n = strlen(d) + 2 * strlen(qh) + 4 * (strlen(q) + strlen(qn)) + 600; char *r = malloc(n);
    snprintf(r, n, "H=%s\nfor f in \"$H\"/game-start/*; do [ -f \"$f\" ] && [ -x \"$f\" ] && \"$f\" game-start %s %s %s; done\n%s\n"
        "for f in \"$H\"/game-end/*; do [ -f \"$f\" ] && [ -x \"$f\" ] && \"$f\" game-end %s %s %s; done", qh, q, qn, qn, d, q, qn, qn);
    free(d); return r;
}

/* ---------------- sounds (synthesized, no files) ----------------
 * Short soft tones. The list tick is the most heard sound: 14 ms, very quiet, a dry click, never more than one per 45 ms.
 * The device is opened paused and runs only while a sound plays (no idle hiss from the speaker amp). R36_NOSOUND=1 turns it off. */
enum { S_TICK, S_SWITCH, S_ENTER, S_BACK, S_SELECT };
typedef struct { float f0, f1, amp, len, pos, delay, ph; int on; } Voice;
static Voice vo[8]; static SDL_AudioDeviceID adev; static double snd_until, snd_last_tick; static int snd_off;
#define SND_RATE 48000
#define SND_GRACE_MS 350  /* the tone sits in the 93 ms ALSA buffer; closing at 80 ms dropped it before the amp was up (owner 2026-12-04: single click silent). 350 ms keeps clicks audible; the amp noise after a sound lasts about this long */
static void snd_cb(void *u, Uint8 *out, int bytes) {
    (void)u; short *o = (short *)out; int n = bytes / 4;
    for (int i = 0; i < n; i++) {
        float mix = 0;
        for (int v = 0; v < 8; v++) { Voice *x = &vo[v]; if (!x->on) continue;
            if (x->delay > 0) { x->delay--; continue; }
            float t = x->pos / x->len; if (t >= 1) { x->on = 0; continue; }
            float f = x->f0 + (x->f1 - x->f0) * t; x->ph += 6.2831853f * f / SND_RATE; if (x->ph > 6.2831853f) x->ph -= 6.2831853f;
            float att = x->pos < 96 ? x->pos / 96.0f : 1.0f, dec = (1 - t) * (1 - t);  /* 2 ms attack (no click), quadratic decay */
            mix += sinf(x->ph) * x->amp * att * dec; x->pos++; }
        if (mix > 0.9f) mix = 0.9f; if (mix < -0.9f) mix = -0.9f;
        short sm = (short)(mix * 32000); o[2 * i] = sm; o[2 * i + 1] = sm; }
}
/* The device is open only while a sound plays (+80 ms): an open stream keeps the codec path, and with it the speaker
   amp, powered, and the amp makes a steady tone when idle (owner, 2026-12-03). */
static int snd_open(void) {
    SDL_AudioSpec w; SDL_zero(w); w.freq = SND_RATE; w.format = AUDIO_S16SYS; w.channels = 2; w.samples = 512; w.callback = snd_cb;
    memset(vo, 0, sizeof vo);
    adev = SDL_OpenAudioDevice(NULL, 0, &w, NULL, 0);
    if (!adev) { LOG("sound: open failed: %s", SDL_GetError()); return 0; }
    LOG("sound: device opened"); log_drain(); return 1;
}
static void snd_init(void) {
    /* menu sound is ON by default (owner 2026-12-04: wanted back; the power-on beep is not from the menu, see backup/BEEP-RESEARCH-1204.md). Opt-out: R36_NOSOUND=1 or the file <roms>/r36-sound-off. */
    if (getenv("R36_NOSOUND")) { snd_off = 1; LOG("sound: off (R36_NOSOUND)"); return; }
    { char pth[600]; const char *rt = getenv("R36_ROOT"); snprintf(pth, sizeof pth, "%s/r36-sound-off", rt ? rt : "/roms");
      if (access(pth, F_OK) == 0) { snd_off = 1; LOG("sound: off (file %s)", pth); return; } }
    if (SDL_InitSubSystem(SDL_INIT_AUDIO) < 0) { LOG("sound: %s", SDL_GetError()); snd_off = 1; return; }
    LOG("sound: ready, %d Hz, device opens per sound", SND_RATE);
}
static void snd_voice(float f0, float f1, float ms, float amp, float delay_ms) {
    for (int v = 0; v < 8; v++) if (!vo[v].on) { vo[v] = (Voice){ f0, f1, amp, ms * SND_RATE / 1000, 0, delay_ms * SND_RATE / 1000, 0, 1 }; return; }
}
static void snd(int k, double now) {
    if (snd_off) return;
    if (k == S_TICK) { if (now - snd_last_tick < 45) return; snd_last_tick = now; }
    if (!adev && !snd_open()) return;
    SDL_LockAudioDevice(adev);
    double dur = 0;
    switch (k) {
    case S_TICK: snd_voice(2300, 1800, 14, 0.07f, 0); dur = 14; break;
    case S_SWITCH: snd_voice(1100, 1350, 26, 0.09f, 0); dur = 26; break;
    case S_ENTER: snd_voice(520, 780, 120, 0.16f, 0); dur = 120; break;
    case S_BACK: snd_voice(700, 470, 100, 0.13f, 0); dur = 100; break;
    case S_SELECT: snd_voice(660, 660, 90, 0.17f, 0); snd_voice(990, 990, 170, 0.17f, 70); dur = 240; break;
    }
    SDL_UnlockAudioDevice(adev); SDL_PauseAudioDevice(adev, 0); if (now + dur > snd_until) snd_until = now + dur;  /* the device closes SND_GRACE_MS after the last tone ends (root fix: it used to stay open 1.5 s with silence) */
}

/* ---------------- Mac test script ---------------- */
enum { A_UP = 1, A_DOWN, A_LEFT, A_RIGHT, A_OK, A_BACK, A_L, A_R, A_PGUP, A_PGDN, A_START };
static const char *script; static int script_i; static double script_wait_until; static const char *shot_path; static int shot_pending;
static int script_next(double now) { /* returns action, 0 none; handles w/s/q tokens itself */
    if (!script || !script[script_i] || now < script_wait_until) return 0;
    const char *p = script + script_i; int act = 0;
    switch (*p) {
    case 'u': act = A_UP; break; case 'd': act = A_DOWN; break; case 'l': act = A_LEFT; break; case 'r': act = A_RIGHT; break;
    case 'a': act = A_OK; break; case 'b': act = A_BACK; break; case 't': act = A_START; break; case 'L': act = A_L; break; case 'R': act = A_R; break;
    case 'w': script_wait_until = now + atof(p + 1); break;
    case 's': { static char sp[PATH_MAX]; const char *e = strchr(p, ',') ? strchr(p, ',') : p + strlen(p); snprintf(sp, sizeof sp, "%.*s", (int)(e - p - 1), p + 1); shot_path = sp; shot_pending = 1; break; }
    case 'x': act = invert ? A_BACK : A_OK; break; case 'y': act = invert ? A_OK : A_BACK; break; /* physical A / B buttons (InvertButtons applies) */
    case 'k': raise(SIGUSR1); break;                                       /* test: ask the menu to restart itself */
    case 'f': { char fp[PATH_MAX]; const char *e = strchr(p, ',') ? strchr(p, ',') : p + strlen(p); snprintf(fp, sizeof fp, "%.*s", (int)(e - p - 1), p + 1); FILE *tf = fopen(fp, "w"); if (tf) fclose(tf); break; } /* test: create a file */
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
    if (adev) { SDL_CloseAudioDevice(adev); adev = 0; }
    SDL_GL_DeleteContext(ctx); SDL_DestroyWindow(win); SDL_Quit();
    LOG("launch: %s", cmd);
    log_drain(); if (lf) { fclose(lf); lf = NULL; }
    char qs[PATH_MAX * 2], qr[PATH_MAX * 2]; sq(qs, sizeof qs, self); sq(qr, sizeof qr, resume);
    size_t n = strlen(cmd) + strlen(qs) + strlen(qr) + 64; char *full = malloc(n);
    const char *vd = getenv("SDL_VIDEODRIVER"); char qv[128] = ""; if (vd) { snprintf(qv, sizeof qv, "SDL_VIDEODRIVER=%.100s ", vd); unsetenv("SDL_VIDEODRIVER"); } /* the game gets the environment EmulationStation gives it */
    n += strlen(qv); full = realloc(full, n);
    const char *gl = getenv("R36_GAMELOG"); if (!gl) gl = "/roms/r36-debug/last-game.log"; /* what the game printed, kept on the card: /tmp is lost at power off */
    char qg[PATH_MAX * 2]; sq(qg, sizeof qg, gl); n += strlen(qg) * 8 + 500; full = realloc(full, n);
    /* the start line and a sync every 2 s while the game runs: a crash that reboots the console (kernel panic reboots after
       1 s) still leaves which game ran and its last output on the card; the exit code tells a game crash (139 = SIGSEGV) */
    snprintf(full, n, "mkdir -p \"$(dirname %s)\" 2>/dev/null; echo \"== start uptime=$(cut -d' ' -f1 /proc/uptime)\" > %s; sync -f %s; "
        "( while sleep 2; do sync -f %s; done ) & r36s=$!; { %s\n} >> %s 2>&1; rc=$?; kill $r36s 2>/dev/null; "
        "(echo \"== after rc=$rc\"; sudo dmesg | tail -25; amixer sget Master; ls -l /dev/dri) >> %s 2>&1; sync -f %s\n%sR36_RESUME=%s exec %s",
        qg, qg, qg, qg, cmd, qg, qg, qg, qv, qr, qs);
    if (access("/home/ark", X_OK) == 0) { if (chdir("/home/ark")) {} } else if (chdir("/")) {}
    execl("/bin/bash", "bash", "-c", full, (char *)NULL);
    perror("exec bash"); exit(1);
}

static const char *scan_esp, *scan_cfg; static int scan_done;
static void *scan_all(void *arg) {   /* settings + game list: the slow part of a start */
    double t0 = wall_ms();
    const char *d = getenv("R36_SCANDELAY"); if (d) usleep(atoi(d) * 1000);   /* test: a slow card */
    es_settings = readfile(scan_esp, NULL);
    hidden_list = setting("HiddenSystems");
    { char *v = setting("SortSystems"); sortmode = v ? (!strcmp(v, "manufacturer") ? 2 : !strcmp(v, "alphabetical") || !strcmp(v, "alpha") ? 1 : 0) : 0; free(v); }
    { char *v = setting("InvertButtons"); invert = v && !strcmp(v, "true"); free(v); }
    LOG("settings: hidden=%s sort=%d invert=%d", hidden_list ? hidden_list : "-", sortmode, invert);
    load_systems(scan_cfg);
    LOG("startup: scan=%.0fms (%d systems)", wall_ms() - t0, nsys);
    __atomic_store_n(&scan_done, 1, __ATOMIC_RELEASE); return arg;
}

int main(int argc, char **argv) {
    signal(SIGHUP, on_sig); signal(SIGUSR1, on_sig); /* first: a re-scan signal (games card mounted late) must never kill a menu that is still starting */
    (void)argc;
    { const char *bmp = getenv("R36_SPLASH_BMP"); if (bmp) return splash_bmp(bmp); }   /* build step: write the boot picture */
    root1 = getenv("R36_ROOT") ? getenv("R36_ROOT") : "/roms";
    root2 = getenv("R36_ROOT2") ? getenv("R36_ROOT2") : "/roms2";
    const char *cfgp = getenv("R36_CFG") ? getenv("R36_CFG") : "/etc/emulationstation/es_systems.cfg";
    const char *esp = getenv("R36_ES_SETTINGS") ? getenv("R36_ES_SETTINGS") : "/home/ark/.emulationstation/es_settings.cfg";
    const char *resume = getenv("R36_RESUME");
    script = getenv("R36_SCRIPT"); script_i = getenv("R36_SCRIPT_I") ? atoi(getenv("R36_SCRIPT_I")) : 0;
    int demo = script != NULL || getenv("R36_INJECT") != NULL;
    char self[PATH_MAX]; { ssize_t k = readlink("/proc/self/exe", self, sizeof self - 1); if (k > 0) self[k] = 0; else if (!realpath(argv[0], self)) snprintf(self, sizeof self, "%s", argv[0]); }
    char logp[PATH_MAX];
    if (getenv("R36_LOG")) snprintf(logp, sizeof logp, "%s", getenv("R36_LOG"));
    else { time_t t = time(NULL); struct tm tm; localtime_r(&t, &tm); char ts[32]; strftime(ts, sizeof ts, "%Y%m%d-%H%M%S", &tm); snprintf(logp, sizeof logp, "%s/r36menu-%s.log", root1, ts); }
    setenv("R36_LOG", logp, 1);
    lf = fopen(logp, "a"); if (!lf) fprintf(stderr, "cannot open log %s\n", logp);
    { /* second log on the SD card (survives power-off): <roms>/r36menu-boot.log, append, flushed per line; truncated at start only when > 1 MB. R36_LOG2 overrides ("" = off). */
      char l2[PATH_MAX]; const char *e2 = getenv("R36_LOG2");
      if (e2) snprintf(l2, sizeof l2, "%s", e2); else if (access(root1, W_OK) == 0) snprintf(l2, sizeof l2, "%s/r36menu-boot.log", root1); else l2[0] = 0;
      if (l2[0]) { struct stat st2; const char *mode = (!stat(l2, &st2) && S_ISREG(st2.st_mode) && st2.st_size > 1024 * 1024) ? "w" : "a"; lf2 = fopen(l2, mode); }
    }
    log_start();
    LOG("---- %s pid=%d resume=%s", VERSION, (int)getpid(), resume ? resume : "(first start)");
    { struct stat st; char sha[64]; stat(self, &st); sha1_of(self, sha, sizeof sha);
      LOG("binary: path=%s size=%ld sha1=%s commit=%s", self, (long)st.st_size, sha, R36_COMMIT);
      const char *sp = getenv("R36_SCRIPT_PATH"); if (sp && !stat(sp, &st)) { sha1_of(sp, sha, sizeof sha); LOG("script: path=%s size=%ld sha1=%s", sp, (long)st.st_size, sha); } }
    LOG("roots: %s %s cfg: %s", root1, root2, cfgp);
    /* restart protocol (what the stock emulationstation.sh wrapper did around ES): flags in /tmp, written by scripts before they stop the front end */
    if (getenv("R36_TMPDIR")) tmpdir_ = getenv("R36_TMPDIR");
    { char f1[PATH_MAX], f2[PATH_MAX], f3[PATH_MAX];
      snprintf(f1, sizeof f1, "%s/es-restart", tmpdir_); snprintf(f2, sizeof f2, "%s/es-sysrestart", tmpdir_); snprintf(f3, sizeof f3, "%s/es-shutdown", tmpdir_);
      if (!access(f2, F_OK)) { unlink(f2); unlink(f1); LOG("es-sysrestart: reboot"); led_status(1); if (lf) fclose(lf); if (system(envcmd("R36_CMD_REBOOT", "sudo systemctl reboot"))) {} return 0; }
      if (!access(f3, F_OK)) { unlink(f3); unlink(f1); LOG("es-shutdown: power off"); led_status(1); if (lf) fclose(lf); if (system(envcmd("R36_CMD_OFF", "sudo systemctl poweroff"))) {} return 0; }
      unlink(f1); }

    double t_scan0 = wall_ms();
    scan_esp = esp; scan_cfg = cfgp;

    if (SDL_Init(SDL_INIT_VIDEO | SDL_INIT_JOYSTICK | SDL_INIT_TIMER) < 0) { LOG("SDL: %s", SDL_GetError()); return 1; }
    snd_init();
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
    /* buttons already held when the menu opens (Start+Select that quit a port, the A that started a game) must not act: they stay stale until released */
    SDL_JoystickUpdate();
    for (int i = 0; i < SDL_NumJoysticks(); i++) { SDL_Joystick *j = SDL_JoystickOpen(i); if (!j) continue;
        for (int b = 0; b < SDL_JoystickNumButtons(j) && b < 64; b++) if (SDL_JoystickGetButton(j, b)) jb_stale |= 1ULL << b; }
    { const char *hs = getenv("R36_HELD"); while (hs && *hs) { int b = atoi(hs); if (b >= 0 && b < 64) jb_stale |= 1ULL << b; hs = strchr(hs, ','); if (hs) hs++; } }   /* test: pretend these are held */
    if (jb_stale) LOG("held at start: mask 0x%llx (ignored until released)", (unsigned long long)jb_stale);
    init_gl();
    init_dither();
    /* power-on dissolve: the first menu of this boot only (/tmp is empty after a boot), never on the way back from a game */
    int intro = 0; double intro_t0 = -1;
    if (!resume && !getenv("R36_NOINTRO")) {
        char mp[PATH_MAX]; snprintf(mp, sizeof mp, "%s/r36menu-intro", tmpdir_);
        if (access(mp, F_OK)) { intro = 1; FILE *f = fopen(mp, "w"); if (f) fclose(f); LOG("intro: power-on dissolve"); }
    }
    /* game list: on a power-on start FAKA is already on screen and shimmers until the list is ready */
    double load0 = wall_ms();
    pthread_t sth;
    if (!intro || pthread_create(&sth, NULL, scan_all, NULL)) scan_all(NULL);
    else {
        const char *shot = getenv("R36_SPLASH_SHOT"); int shots = 0, frames = 0;
        while (!__atomic_load_n(&scan_done, __ATOMIC_ACQUIRE)) {
            double e = wall_ms() - load0;
            SDL_PumpEvents(); shine = shine_at(e);
            glViewport(0, 0, dw, dh); dither(0, 1, 1);
            if (shot && (shots == 0 || (shots == 1 && e >= SHINE_MS * 0.4))) { char f[PATH_MAX]; snprintf(f, sizeof f, "%s_%s.ppm", shot, shots ? "mid" : "first"); save_ppm(f); shots++; }
            SDL_GL_SwapWindow(win); frames++;
        }
        pthread_join(sth, NULL);
        SDL_FlushEvents(SDL_KEYDOWN, SDL_KEYUP); SDL_FlushEvents(SDL_JOYAXISMOTION, SDL_JOYBUTTONUP);   /* presses made while loading do nothing */
        LOG("intro: loading shimmer %.0fms, %d frames", wall_ms() - load0, frames);
    }
    if (!pthread_create(&pth, NULL, poll_thread, NULL)) { pth_on = 1; pthread_detach(pth); }
    if (!pthread_create(&ath, NULL, art_thread, NULL)) { ath_on = 1; pthread_detach(ath); }
    LOG("startup: gl ready at %.0fms, threads poll=%d art=%d", wall_ms() - t_scan0, pth_on, ath_on);

    Uint64 freq = SDL_GetPerformanceFrequency(), start = SDL_GetPerformanceCounter();
    g_start = start; g_freq = freq; double now = 0;
    if ((inj_s = getenv("R36_INJECT"))) pthread_create(&inj_th, NULL, inj_thread, NULL);
    lists = calloc(NPAGE, sizeof *lists);
    plays_load();
    for (int i = 0; i < nsys; i++) list_place(&lists[i], 0, sys[i].ng);
    list_place(&lists[nsys], 0, NSET);
    page = 0; back_page = 0;          /* with no systems, page 0 is Settings */
    state_load();
    if (page < nsys) saves_scan(&sys[page]); else on_settings = 1, p_refresh = 1;
    ainit(&hdr_x, 0); ainit(&body_a, 1);
    if (resume) { /* "sysname\tgamepath": back on the game the user came from */
        char *tb = strchr(resume, '\t');
        for (int i = 0; i < nsys; i++) if (tb && !strncmp(sys[i].name, resume, tb - resume) && strlen(sys[i].name) == (size_t)(tb - resume)) {
            int rg = 0; for (int g = 0; g < sys[i].ng; g++) if (!strcmp(sys[i].g[g].path, tb + 1)) rg = g;
            list_place(&lists[i], rg, sys[i].ng); saves_scan(&sys[i]); go("in", i, 0, "resume", 0); }
    }
    ainit(&art_fade, 1); boot_fade.from = 0; boot_fade.to = 1; boot_fade.t0 = 0; boot_fade.dur = intro ? 1 : 150;
    ainit(&launch_fade, 0);
    art_t_sel = 0;

    int sl_frames = 0; double sl_max = 0, sl_t0 = 0, sl_work = 0;
    static double ms[4096]; int nms = 0, nslide = 0;
    Uint64 last = start, lastlog = start; int was_idle = 1;
    int running = 1, held_start = 0, held_sel = 0; int quit_combo = getenv("R36_QUIT_COMBO") != NULL; int hold_dir = 0, dir_down = 0; double hold_next = 0; int axis_x = 0, axis_y = 0;
    char exitreason[64] = "";
    if (nsys == 0) LOG("no systems with games found");

    while (running) {
        if (want_restart) { /* SIGHUP/SIGUSR1: start again (re-scan the roms), keep the place */
            char rsm[PATH_MAX + 64]; snprintf(rsm, sizeof rsm, "%s\t%s", in_games() ? sys[page].name : "", in_games() ? sys[page].g[lists[page].sel].path : "");
            LOG("restart: signal received, re-exec"); state_save(0);
            teardown_and_exec(win, ctx, ":", self, rsm);
        }
        now = (SDL_GetPerformanceCounter() - start) * 1000.0 / freq;
        double tf0 = wall_ms(), tf1, tf2, tf3, tf4; struct rusage ru0, ru1; getrusage(RUSAGE_SELF, &ru0);
        int act = 0, got = 0; int batch = 0;
        SDL_Event e;
        /* idle: wait for input (no frames, no power); busy: just poll */
        int busy = !adone(&body_a, now) || !adone(&hdr_x, now) || !adone(&cl()->scr, now) || !adone(&cl()->bar, now) ||
                   !adone(&boot_fade, now) || intro || launching || !adone(&art_fade, now) || art_pending();
        busy = busy || hold_dir || (script && script[script_i]) || shot_pending;
        { static int settle; int b0 = busy; busy = busy || settle; settle = b0; } /* one more frame after the last busy one: draws the final resting position and ends the slide line on time */
        int have_ev = busy ? SDL_PollEvent(&e) : SDL_WaitEventTimeout(&e, 500);
        tf1 = wall_ms();
        now = now_real(); /* root fix: the event wait above can last up to 500 ms; 'now' from before the wait made every animation start in the past */
        if (!have_ev && !busy && !batch) { /* woke up by timeout: log idle stats occasionally, keep waiting */
            state_save(0);   /* writes only when the place changed; the console can be switched off at any moment */
            Uint64 t = SDL_GetPerformanceCounter(); if ((t - lastlog) / (double)freq >= 5.0) { log_stats(ms, nms, nslide); nms = 0; nslide = 0; lastlog = t; }
            if (adev && snd_until && now > snd_until + SND_GRACE_MS) { SDL_CloseAudioDevice(adev); adev = 0; snd_until = 0; LOG("sound: device closed (idle)"); log_drain(); }   /* root fix: the close check below was skipped by this continue, so the device stayed open while idle (console boot-info: menu holds pcm0p RUNNING 10 s after the last sound) */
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
                case SDLK_TAB: a = A_START; break; case SDLK_PAGEUP: a = A_PGUP; break; case SDLK_PAGEDOWN: a = A_PGDN; break;
                } break;
            case SDL_KEYUP: if (e.key.keysym.sym == SDLK_UP || e.key.keysym.sym == SDLK_DOWN) hold_dir = dir_down = 0; break;
            case SDL_JOYBUTTONDOWN: {
                int bt = e.jbutton.button; EV("joybtn down %d", bt);
                if (bt >= 0 && bt < 64 && now < 250 && !(jb_stale >> bt & 1)) { jb_stale |= 1ULL << bt; LOG("joybtn %d down within 250 ms of start: treated as held", bt); }   /* SDL reports a held button as a fresh press when the pad is opened */
                if (bt >= 0 && bt < 64 && (jb_stale >> bt & 1)) { EV("joybtn %d ignored (held before the menu was up)", bt); break; }
                switch (bt) { /* GO-Super Gamepad: dpad = buttons 8 up, 9 down, 10 left, 11 right */
                case 8: a = A_UP; break; case 9: a = A_DOWN; break; case 10: a = A_LEFT; break; case 11: a = A_RIGHT; break;
                case 1: a = A_OK; break; case 0: a = A_BACK; break; case 4: a = A_L; break; case 5: a = A_R; break;
                case 6: a = A_PGUP; break; case 7: a = A_PGDN; break;
                case 12: held_sel = 1; break; case 13: held_start = 1; if (!held_sel || !quit_combo) a = A_START; break;
                } break; }
            case SDL_JOYBUTTONUP: {
                int bt = e.jbutton.button; EV("joybtn up %d", bt); if (bt >= 0 && bt < 64) jb_stale &= ~(1ULL << bt);
                if (bt == 12) held_sel = 0; else if (bt == 13) held_start = 0; else if (bt == 8 || bt == 9) hold_dir = dir_down = 0; break; }
            case SDL_JOYHATMOTION: EV("joyhat %d %d", e.jhat.hat, e.jhat.value);
                if (e.jhat.value & SDL_HAT_UP) a = A_UP; else if (e.jhat.value & SDL_HAT_DOWN) a = A_DOWN;
                else if (e.jhat.value & SDL_HAT_LEFT) a = A_LEFT; else if (e.jhat.value & SDL_HAT_RIGHT) a = A_RIGHT; else hold_dir = dir_down = 0;
                break;
            case SDL_JOYAXISMOTION: {
                EV("joyaxis %d %d", e.jaxis.axis, e.jaxis.value);
                int z = e.jaxis.value > 16000 ? 1 : e.jaxis.value < -16000 ? -1 : 0;
                if (e.jaxis.axis == 0) { if (z && z != axis_x) a = z > 0 ? A_RIGHT : A_LEFT; axis_x = z; }
                else if (e.jaxis.axis == 1) { if (z && z != axis_y) a = z > 0 ? A_DOWN : A_UP; if (!z) hold_dir = dir_down = 0; axis_y = z; }
                break; }
            default: break;
            }
            if (a == A_UP || a == A_DOWN) dir_down = 1;
            if (a && !act) act = a;
            have_ev = SDL_PollEvent(&e);
        }
        if (invert && (act == A_OK || act == A_BACK)) act = act == A_OK ? A_BACK : A_OK;
        if (quit_combo && held_start && held_sel) { running = 0; strcpy(exitreason, "Start+Select"); }
        int scripted = 0;
        if (!act) { int s = script_next(now); if (s < 0) { running = 0; strcpy(exitreason, "script end"); } else if (s) { act = s; scripted = 1; } }
        (void)got;
        if (!scripted && dir_down && (act == A_UP || act == A_DOWN)) { hold_dir = act == A_UP ? -1 : 1; hold_next = now + 350; }
        else if (hold_dir && now >= hold_next) { act = hold_dir < 0 ? A_UP : A_DOWN; hold_next = now + 70; }
        int sd_sel = cl()->sel, sd_pg = page, sd_l = launching, sd_sure = sure, sd_edit = edit;
        if (act && launching) { if (act == A_OK || act == A_BACK || act == A_LEFT || act == A_RIGHT || act == A_L || act == A_R) trans_log(act == A_OK ? "in" : act == A_BACK ? "back" : "lr", page, "skipped", "launching", now); }
        else if (act && edit >= 0 && act != A_L && act != A_R && act != A_START) { /* editing a value: only left/right, A and B do something */
            if (act == A_LEFT || act == A_RIGHT) set_adjust(edit, act == A_LEFT ? -1 : 1);
            else if (act == A_OK || act == A_BACK) edit_end(act == A_BACK);
        }
        else if (act) {
            int sel = cl()->sel; int on_set = page == nsys;
            edit_end(0);
            switch (act) {
            case A_UP: case A_DOWN: { int n = count_of(); if (n > 0) list_select((sel + (act == A_UP ? n - 1 : 1)) % n, now); break; }   /* wraps round */
            case A_PGUP: list_select(sel - 10, now); break;
            case A_PGDN: list_select(sel + 10, now); break;
            case A_LEFT: case A_RIGHT: /* owner 2026-12-13: left/right switch page like L/R; on Settings they change a value only after A */
            case A_L: case A_R: { int d = act == A_L || act == A_LEFT ? -1 : 1;
                int n = NPAGE;
                if (n > 1) { int to = (page + d + n) % n; if (to < nsys) saves_scan(&sys[to]); if (to == nsys) back_page = page; go("lr", to, d, d < 0 ? "prev-page" : "next-page", now); }
                break; }
            case A_START: settings_toggle(now); break;
            case A_OK:
                if (on_set) set_pick(now);
                else do_launch(now);
                break;
            case A_BACK:
                if (on_set) settings_toggle(now);
                else trans_log("back", page, "skipped", "already-top-level", now);
                break;
            }
        }
        if (act) { /* sound: from what the action changed */
            if ((launching && !sd_l) || sure != sd_sure) snd(S_SELECT, now);
            else if (page != sd_pg) snd(act == A_BACK || (act == A_START && sd_pg == nsys) ? S_BACK : act == A_START ? S_ENTER : S_SWITCH, now);
            else if (edit != sd_edit) snd(act == A_BACK ? S_BACK : S_ENTER, now);
            else if (cl()->sel != sd_sel || (edit >= 0 && (act == A_LEFT || act == A_RIGHT))) snd(S_TICK, now);
        }
        if (adev && snd_until && now > snd_until + SND_GRACE_MS) { SDL_CloseAudioDevice(adev); adev = 0; snd_until = 0; LOG("sound: device closed (idle)"); log_drain(); }
        /* picture of the selected game: worker decodes, this thread uploads small chunks; nothing while an animation runs */
        { int animating = !adone(&body_a, now) || !adone(&hdr_x, now) || !adone(&cl()->scr, now) || !adone(&cl()->bar, now);
          art_step(now, animating); }
        tf2 = wall_ms();

        /* ---- draw ---- */
        glViewport(0, 0, dw, dh); glClearColor(0, 0, 0, 1); glClear(GL_COLOR_BUFFER_BIT);
        draw_header(now);
        draw_body(now);
        draw_footer(now);
        draw_art(now);
        draw_status();
        if (nsys == 0) { char m[200]; snprintf(m, sizeof m, "No games in %s/<system>", root1); label(16, 300, 2, m, 38, 0.67f, 1); flush(atlas, GL_NEAREST); }
        int power = launching && (pend == M_OFF + 1 || pend == M_REBOOT + 1);
        float fa = 1.0f - (float)aval(&boot_fade, now); if (launching) fa = power ? 0 : (float)aval(&launch_fade, now);
        if (fa > 0.003f) { box(0, 0, W, H, 0, fa); flush(atlas, GL_NEAREST); }
        if (intro) {   /* splash on top, leaving cell by cell */
            double e = intro_t0 < 0 ? 0 : now - intro_t0; float t = e <= 0 ? 0 : e >= IN_MS ? 1 : (float)(e / IN_MS);
            shine = shine_at(wall_ms() - load0); dither(t, 1, 1); shine = -1; scan_line(t);
            if (t >= 1) { intro = 0; LOG("intro: done"); }
        }
        if (power) {   /* menu -> splash -> black */
            double e = now - launch_fade.t0, o = e - OUT_MS - OUT_HOLD;
            float t = e >= OUT_MS ? 1 : (float)(e / OUT_MS), t2 = o <= 0 ? 0 : o >= OUT_MS ? 1 : (float)(o / OUT_MS);
            dither(t, 0, 1); scan_line(t);
            if (t2 > 0) { dither(t2, 0, 0); scan_line(t2); }
        }
        tf3 = wall_ms();
        if (shot_pending && shot_path && now >= 0) { save_ppm(shot_path); shot_pending = 0; }
        SDL_GL_SwapWindow(win);
        if (intro && intro_t0 < 0) intro_t0 = now_real();   /* the clock starts when the first frame is on screen, so a slow first frame does not eat the dissolve */
        tf4 = wall_ms();
        if (tf4 - tf1 > 80) LOG("slowframe: total=%.0fms draw=%.0fms swap=%.0fms (swap waits for the GPU/display)", tf4 - tf1, tf3 - tf1, tf4 - tf3);

        Uint64 t = SDL_GetPerformanceCounter();
        double dt = (t - last) * 1000.0 / freq; last = t;
        double dts = busy ? dt : tf4 - tf1; /* a frame that woke from idle: dt would include the idle wait, so count from the event */
        if (!was_idle && nms < 4096) ms[nms++] = dt;
        was_idle = !busy;
        nslide += !adone(&cl()->scr, now) || !adone(&body_a, now);
        { int sl = !adone(&body_a, now) || !adone(&hdr_x, now);
          if (sl) { if (!sl_frames) sl_t0 = now; sl_frames++; if (dts > sl_max) sl_max = dts; if (tf3 - tf1 > sl_work) sl_work = tf3 - tf1; }
          else if (sl_frames) { LOG("slide: frames=%d max_frame=%.2fms elapsed=%.0fms max_work=%.2fms", sl_frames, sl_max, now - sl_t0, sl_work); sl_frames = 0; sl_max = 0; sl_work = 0; } }
        if ((t - lastlog) / (double)freq >= 5.0) { log_stats(ms, nms, nslide); nms = 0; nslide = 0; lastlog = t; }
        { double tot = wall_ms() - tf0; /* where the time of a slow frame went (wait = event wait, in = input+art step, draw = CPU side of drawing, swap = SwapWindow); cpu = CPU time of this process, blocked = tot - cpu */
          if (busy && tot > 40) { getrusage(RUSAGE_SELF, &ru1);
            double cpu = (ru1.ru_utime.tv_sec - ru0.ru_utime.tv_sec + ru1.ru_stime.tv_sec - ru0.ru_stime.tv_sec) * 1000.0 + (ru1.ru_utime.tv_usec - ru0.ru_utime.tv_usec + ru1.ru_stime.tv_usec - ru0.ru_stime.tv_usec) / 1000.0;
            LOG("stall: total=%.0fms wait=%.0f in=%.0f draw=%.0f swap=%.0f post=%.0f cpu=%.0f majflt=%ld minflt=%ld sliding=%d", tot, tf1 - tf0, tf2 - tf1, tf3 - tf2, tf4 - tf3, wall_ms() - tf4, cpu,
                ru1.ru_majflt - ru0.ru_majflt, ru1.ru_minflt - ru0.ru_minflt, !adone(&body_a, now) || !adone(&cl()->scr, now)); } }

        if (launching && adone(&launch_fade, now) && pend) {
            const char *ce = getenv("R36_CMD_OFF"), *cr = getenv("R36_CMD_REBOOT"), *cs = getenv("R36_SERVICES");
            const char *cmd = pend == M_OFF + 1 ? (ce ? ce : "sudo systemctl poweroff && sleep 30") : pend == M_REBOOT + 1 ? (cr ? cr : "sudo systemctl reboot && sleep 30")
                              : (cs ? cs : "bash /opt/r36tools/Services.sh");
            state_save(pend != M_SERV + 1);   /* Services comes back to the menu */
            char rsm[PATH_MAX + 64]; snprintf(rsm, sizeof rsm, "%s\t%s", "", "");
            LOG("settings action: %s", set_items[pend - 1]);
            teardown_and_exec(win, ctx, cmd, self, rsm);
        } else if (launching && adone(&launch_fade, now)) {
            Sys *s = &sys[launch_s]; Game *g = &s->g[launch_g];
            char *cmd = build_cmd(s, g);
            if (!s->tool) plays_add(g->path);
            state_save(0);
            char rsm[PATH_MAX + 64]; snprintf(rsm, sizeof rsm, "%s\t%s", s->name, g->path);
            LOG("game: system=%s emu=%s core=%s gov=%s rom=%s", s->name, s->emu, s->core, s->gov, g->path);
            teardown_and_exec(win, ctx, cmd, self, rsm);
        }
    }
    if (nms > 1) log_stats(ms, nms, nslide);
    state_save(0);
    LOG("exit: %s", exitreason[0] ? exitreason : "loop end");
    art_free(); SDL_GL_DeleteContext(ctx); SDL_DestroyWindow(win); SDL_Quit();
    log_drain(); if (lf) fclose(lf);
    return 0;
}
