/* librga.so.2 on the CPU, for kernel 7 (no /dev/rga there).
 * RetroArch (dArkOS build) copies every frame from the GL buffer to the
 * screen buffer with c_RkRgaBlit and paints borders with c_RkRgaColorFill.
 * The old stub returned -1, so nothing reached the screen (black games).
 * Here both calls do the same work with plain CPU copies: dma-buf fds are
 * mmapped once and kept, formats are converted, rotation and nearest
 * scaling are done per pixel; the common case (same size and format) is
 * one memcpy per row. Every other librga function stays a -1 stub. */
#include <stdint.h>
#include <string.h>
#include <unistd.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/ioctl.h>
#include <pthread.h>

typedef struct rga_rect {
   int xoffset, yoffset, width, height, wstride, hstride, format, size;
} rga_rect_t;

typedef struct rga_info {
   int fd;
   void *virAddr;
   void *phyAddr;
   unsigned hnd;
   int format;
   rga_rect_t rect;
   unsigned int blend;
   int bufferSize;
   int rotation;
   int color;
   int testLog;
   int mmuFlag;
} rga_info_t;

enum { FLIP_H = 1, FLIP_V = 2, ROT_90 = 4, ROT_180 = 3, ROT_270 = 7 };
enum { F_RGBA = 0, F_RGBX = 1, F_RGB888 = 2, F_BGRA = 3, F_RGB565 = 4,
       F_RGBA5551 = 5, F_RGBA4444 = 6, F_BGR888 = 7 };

struct dma_buf_sync { uint64_t flags; };
#define DMA_BUF_SYNC_READ  (1 << 0)
#define DMA_BUF_SYNC_WRITE (2 << 0)
#define DMA_BUF_SYNC_START (0 << 2)
#define DMA_BUF_SYNC_END   (1 << 2)
#define DMA_BUF_IOCTL_SYNC _IOW('b', 0, struct dma_buf_sync)

/* ---- fd -> mapping, kept for the life of the process ---- */
#define NMAP 32
static struct { dev_t dev; ino_t ino; uint8_t *p; size_t len; } maps[NMAP];
static pthread_mutex_t map_lock = PTHREAD_MUTEX_INITIALIZER;

static uint8_t *map_fd(int fd, size_t need)
{
   struct stat st;
   off_t end;
   int i, freei = -1;
   uint8_t *p;
   if (fd < 0 || fstat(fd, &st))
      return NULL;
   pthread_mutex_lock(&map_lock);
   for (i = 0; i < NMAP; i++)
   {
      if (maps[i].p && maps[i].dev == st.st_dev && maps[i].ino == st.st_ino
            && maps[i].len >= need)
      {
         p = maps[i].p;
         pthread_mutex_unlock(&map_lock);
         return p;
      }
      if (!maps[i].p && freei < 0)
         freei = i;
   }
   end = lseek(fd, 0, SEEK_END);
   lseek(fd, 0, SEEK_SET);
   if (end <= 0 || (size_t)end < need)
      end = (off_t)need;
   p = mmap(NULL, (size_t)end, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
   if (p == MAP_FAILED)
      p = mmap(NULL, (size_t)end, PROT_READ, MAP_SHARED, fd, 0);
   if (p == MAP_FAILED)
   {
      pthread_mutex_unlock(&map_lock);
      return NULL;
   }
   if (freei < 0)
   {  /* table full: drop slot 0 (oldest) */
      munmap(maps[0].p, maps[0].len);
      memmove(&maps[0], &maps[1], sizeof(maps[0]) * (NMAP - 1));
      freei = NMAP - 1;
   }
   maps[freei].dev = st.st_dev;
   maps[freei].ino = st.st_ino;
   maps[freei].p   = p;
   maps[freei].len = (size_t)end;
   pthread_mutex_unlock(&map_lock);
   return p;
}

static void dsync(int fd, uint64_t flags)
{
   struct dma_buf_sync s = { flags };
   if (fd >= 0)
      ioctl(fd, DMA_BUF_IOCTL_SYNC, &s);
}

/* ---- formats ---- */
static int fmt_of(const rga_info_t *i)
{
   int f = i->rect.format;
   if (f == 0 && i->format > 0)
      f = i->format;
   if (f >= 0x100 && (f & 0xff) == 0)
      f >>= 8;  /* librga 2.x encodes formats as (n << 8) */
   return f;
}

static int bpp_of(int f)
{
   switch (f)
   {
      case F_RGBA: case F_RGBX: case F_BGRA: return 4;
      case F_RGB888: case F_BGR888:          return 3;
      case F_RGB565: case F_RGBA5551: case F_RGBA4444: return 2;
   }
   return 0;
}

/* pixel <-> 0xAARRGGBB */
static inline uint32_t rd(const uint8_t *p, int f)
{
   uint32_t v, r, g, b, a;
   switch (f)
   {
      case F_BGRA:
         memcpy(&v, p, 4); return v;
      case F_RGBA:
         return (uint32_t)p[3] << 24 | (uint32_t)p[0] << 16 | (uint32_t)p[1] << 8 | p[2];
      case F_RGBX:
         return 0xff000000u | (uint32_t)p[0] << 16 | (uint32_t)p[1] << 8 | p[2];
      case F_RGB888:
         return 0xff000000u | (uint32_t)p[0] << 16 | (uint32_t)p[1] << 8 | p[2];
      case F_BGR888:
         return 0xff000000u | (uint32_t)p[2] << 16 | (uint32_t)p[1] << 8 | p[0];
      case F_RGB565:
         v = (uint32_t)p[0] | (uint32_t)p[1] << 8;
         r = (v >> 11) & 31; g = (v >> 5) & 63; b = v & 31;
         return 0xff000000u | ((r << 3) | (r >> 2)) << 16
            | ((g << 2) | (g >> 4)) << 8 | ((b << 3) | (b >> 2));
      case F_RGBA5551:
         v = (uint32_t)p[0] | (uint32_t)p[1] << 8;
         r = v & 31; g = (v >> 5) & 31; b = (v >> 10) & 31; a = (v >> 15) ? 255 : 0;
         return a << 24 | ((r << 3) | (r >> 2)) << 16 | ((g << 3) | (g >> 2)) << 8
            | ((b << 3) | (b >> 2));
      case F_RGBA4444:
         v = (uint32_t)p[0] | (uint32_t)p[1] << 8;
         r = v & 15; g = (v >> 4) & 15; b = (v >> 8) & 15; a = (v >> 12) & 15;
         return (a * 17) << 24 | (r * 17) << 16 | (g * 17) << 8 | (b * 17);
   }
   return 0;
}

static inline void wr(uint8_t *p, int f, uint32_t c)
{
   uint32_t r = (c >> 16) & 255, g = (c >> 8) & 255, b = c & 255, a = c >> 24, v;
   switch (f)
   {
      case F_BGRA: memcpy(p, &c, 4); return;
      case F_RGBA: p[0] = r; p[1] = g; p[2] = b; p[3] = a; return;
      case F_RGBX: p[0] = r; p[1] = g; p[2] = b; p[3] = 255; return;
      case F_RGB888: p[0] = r; p[1] = g; p[2] = b; return;
      case F_BGR888: p[0] = b; p[1] = g; p[2] = r; return;
      case F_RGB565:
         v = (r >> 3) << 11 | (g >> 2) << 5 | (b >> 3);
         p[0] = v; p[1] = v >> 8; return;
      case F_RGBA5551:
         v = (r >> 3) | (g >> 3) << 5 | (b >> 3) << 10 | (a >= 128) << 15;
         p[0] = v; p[1] = v >> 8; return;
      case F_RGBA4444:
         v = (r >> 4) | (g >> 4) << 4 | (b >> 4) << 8 | (a >> 4) << 12;
         p[0] = v; p[1] = v >> 8; return;
   }
}

static inline uint32_t over(uint32_t s, uint32_t d)
{
   uint32_t a = s >> 24, ia = 255 - a, rb, g;
   if (a == 255) return s;
   if (a == 0)   return d;
   rb = ((s & 0xff00ff) * a + (d & 0xff00ff) * ia) >> 8 & 0xff00ff;
   g  = ((s & 0x00ff00) * a + (d & 0x00ff00) * ia) >> 8 & 0x00ff00;
   return 0xff000000u | rb | g;
}

/* ---- buffer address ---- */
static uint8_t *base_of(const rga_info_t *i, int bpp)
{
   size_t need;
   if (i->virAddr)
      return (uint8_t*)i->virAddr;
   need = (size_t)i->rect.wstride * (size_t)(i->rect.hstride > 0 ? i->rect.hstride
         : i->rect.yoffset + i->rect.height) * (size_t)bpp;
   return map_fd(i->fd, need);
}

int c_RkRgaInit(void) { return 0; }
void c_RkRgaDeInit(void) { }

int c_RkRgaColorFill(rga_info_t *dst)
{
   int f = fmt_of(dst), bpp = bpp_of(f), x, y;
   uint8_t *d, *row, px[4];
   uint32_t c = (uint32_t)dst->color;
   if (!bpp || dst->rect.width <= 0 || dst->rect.height <= 0 || dst->rect.wstride <= 0)
      return -1;
   if (!(d = base_of(dst, bpp)))
      return -1;
   /* color is given in the buffer's own byte order */
   memcpy(px, &c, 4);
   dsync(dst->virAddr ? -1 : dst->fd, DMA_BUF_SYNC_START | DMA_BUF_SYNC_WRITE);
   for (y = 0; y < dst->rect.height; y++)
   {
      row = d + ((size_t)(dst->rect.yoffset + y) * dst->rect.wstride + dst->rect.xoffset) * bpp;
      if (bpp == 4 && c == 0)
         memset(row, 0, (size_t)dst->rect.width * 4);
      else
         for (x = 0; x < dst->rect.width; x++)
            memcpy(row + (size_t)x * bpp, px, bpp);
   }
   dsync(dst->virAddr ? -1 : dst->fd, DMA_BUF_SYNC_END | DMA_BUF_SYNC_WRITE);
   return 0;
}

int c_RkRgaBlit(rga_info_t *src, rga_info_t *dst, rga_info_t *src1)
{
   int sf, df, sb, db, sw, sh, dw, dh, rw, rh, rot, x, y, swap, blend;
   uint8_t *s, *d;
   (void)src1;
   if (!src || !dst)
      return -1;
   sf = fmt_of(src); df = fmt_of(dst);
   sb = bpp_of(sf);  db = bpp_of(df);
   sw = src->rect.width; sh = src->rect.height;
   dw = dst->rect.width; dh = dst->rect.height;
   if (!sb || !db || sw <= 0 || sh <= 0 || dw <= 0 || dh <= 0
         || src->rect.wstride <= 0 || dst->rect.wstride <= 0)
      return -1;
   if (!(s = base_of(src, sb)) || !(d = base_of(dst, db)))
      return -1;
   s += ((size_t)src->rect.yoffset * src->rect.wstride + src->rect.xoffset) * sb;
   d += ((size_t)dst->rect.yoffset * dst->rect.wstride + dst->rect.xoffset) * db;

   rot   = src->rotation & 7;
   swap  = (rot == ROT_90 || rot == ROT_270);
   rw    = swap ? sh : sw;  /* source size after rotation */
   rh    = swap ? sw : sh;
   blend = src->blend != 0 && (sf == F_RGBA || sf == F_BGRA);

   dsync(src->virAddr ? -1 : src->fd, DMA_BUF_SYNC_START | DMA_BUF_SYNC_READ);
   dsync(dst->virAddr ? -1 : dst->fd, DMA_BUF_SYNC_START | DMA_BUF_SYNC_WRITE);

   if (rot == 0 && !blend && sw == dw && sh == dh && sf == df)
   {  /* the usual frame: one row copy each */
      size_t n = (size_t)sw * sb;
      for (y = 0; y < sh; y++)
         memcpy(d + (size_t)y * dst->rect.wstride * db,
                s + (size_t)y * src->rect.wstride * sb, n);
   }
   else
   {
      for (y = 0; y < dh; y++)
      {
         int ry = (int)((int64_t)y * rh / dh);
         uint8_t *drow = d + (size_t)y * dst->rect.wstride * db;
         for (x = 0; x < dw; x++)
         {
            int rx = (int)((int64_t)x * rw / dw), sx, sy;
            uint32_t c;
            switch (rot)
            {  /* (rx, ry) in the rotated picture -> (sx, sy) in the source */
               case ROT_90:  sx = ry;          sy = sh - 1 - rx; break;
               case ROT_180: sx = sw - 1 - rx; sy = sh - 1 - ry; break;
               case ROT_270: sx = sw - 1 - ry; sy = rx;          break;
               case FLIP_H:  sx = sw - 1 - rx; sy = ry;          break;
               case FLIP_V:  sx = rx;          sy = sh - 1 - ry; break;
               default:      sx = rx;          sy = ry;          break;
            }
            c = rd(s + ((size_t)sy * src->rect.wstride + sx) * sb, sf);
            if (blend)
               c = over(c, rd(drow + (size_t)x * db, df));
            wr(drow + (size_t)x * db, df, c);
         }
      }
   }

   dsync(dst->virAddr ? -1 : dst->fd, DMA_BUF_SYNC_END | DMA_BUF_SYNC_WRITE);
   dsync(src->virAddr ? -1 : src->fd, DMA_BUF_SYNC_END | DMA_BUF_SYNC_READ);
   return 0;
}
