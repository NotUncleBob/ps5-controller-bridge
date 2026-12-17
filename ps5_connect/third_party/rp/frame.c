#include "frame.h"

#ifndef _WIN32
#include <dlfcn.h>
#endif
#include <libavcodec/avcodec.h>
#include <libavutil/imgutils.h>
#include <libswscale/swscale.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#ifdef _WIN32
#include <io.h>
#define rp_frame_fdopen _fdopen
#define rp_frame_close _close
#else
#include <unistd.h>
#define rp_frame_fdopen fdopen
#define rp_frame_close close
#endif

NalInfo nal_scan(const uint8_t *b, size_t n, bool hevc) {
  NalInfo r = {0};
  for (size_t i = 0; i + 3 < n; i++) {
    if (b[i] || b[i + 1] || b[i + 2] != 1) continue;
    uint8_t h = b[i + 3];
    if (h == 0x40 && i + 4 < n && b[i + 4] == 0x01) r.hevc_vps = true;  // HEVC VPS: type 32, layer 0, tid 1
    if (hevc || r.hevc_vps) {
      int t = (h >> 1) & 0x3f;
      if (t >= 19 && t <= 21) r.idr = true;
      if (t >= 32 && t <= 34) r.params = true;
    } else {
      int t = h & 0x1f;
      if (t == 5) r.idr = true;
      if (t == 7 || t == 8) r.params = true;
    }
    i += 3;
  }
  return r;
}

int frame_decode(const uint8_t *data, size_t n, bool hevc, Image *img, char *err, size_t err_size) {
  memset(img, 0, sizeof(*img));
  // A PNG too (rp's own screenshots), for the offline tests and the OCR benchmark.
  bool png = n > 8 && !memcmp(data, "\x89PNG\r\n\x1a\n", 8);
  const AVCodec *codec = avcodec_find_decoder(png ? AV_CODEC_ID_PNG : hevc ? AV_CODEC_ID_HEVC : AV_CODEC_ID_H264);
  if (!codec) { snprintf(err, err_size, "este FFmpeg no trae decodificador %s", png ? "PNG" : hevc ? "HEVC" : "H.264"); return -1; }
  AVCodecContext *ctx = avcodec_alloc_context3(codec);
  AVPacket *pkt = av_packet_alloc();
  AVFrame *fr = av_frame_alloc();
  int rc = -1;
  if (!ctx || !pkt || !fr || avcodec_open2(ctx, codec, NULL) < 0) { snprintf(err, err_size, "no pude abrir el decodificador"); goto out; }
  if (av_new_packet(pkt, (int)n) < 0) { snprintf(err, err_size, "sin memoria"); goto out; }
  memcpy(pkt->data, data, n);
  if (avcodec_send_packet(ctx, pkt) < 0) { snprintf(err, err_size, "el decodificador rechazó el cuadro"); goto out; }
  avcodec_send_packet(ctx, NULL);  // flush: one picture in, one out
  if (avcodec_receive_frame(ctx, fr) < 0) { snprintf(err, err_size, "el cuadro no se pudo decodificar"); goto out; }
  img->w = fr->width;
  img->h = fr->height;
  img->rgb = malloc((size_t)img->w * img->h * 3);
  struct SwsContext *sws = sws_getContext(fr->width, fr->height, fr->format, fr->width, fr->height, AV_PIX_FMT_RGB24,
                                          SWS_BILINEAR, NULL, NULL, NULL);
  if (!img->rgb || !sws) { snprintf(err, err_size, "no pude convertir el cuadro a RGB"); free(img->rgb); img->rgb = NULL; goto out; }
  uint8_t *dst[4] = {img->rgb, NULL, NULL, NULL};
  int dst_stride[4] = {img->w * 3, 0, 0, 0};
  sws_scale(sws, (const uint8_t *const *)fr->data, fr->linesize, 0, fr->height, dst, dst_stride);
  sws_freeContext(sws);
  rc = 0;
out:
  av_frame_free(&fr);
  av_packet_free(&pkt);
  avcodec_free_context(&ctx);
  return rc;
}

struct Decoder {
  AVCodecContext *ctx;
  AVPacket *pkt;
  AVFrame *work, *latest;
  pthread_mutex_t mutex;
  uint64_t seq;
};

Decoder *decoder_new(bool hevc) {
  // Quiet: the PS5 sends more H.264 slices than FFmpeg's MAX_SLICES warns about, and the samples before the first
  // IDR make "no frame!" errors that mean nothing here.
  av_log_set_level(AV_LOG_QUIET);
  const AVCodec *codec = avcodec_find_decoder(hevc ? AV_CODEC_ID_HEVC : AV_CODEC_ID_H264);
  Decoder *d = calloc(1, sizeof(*d));
  if (!codec || !d) { free(d); return NULL; }
  d->ctx = avcodec_alloc_context3(codec);
  d->pkt = av_packet_alloc();
  d->work = av_frame_alloc();
  d->latest = av_frame_alloc();
  if (!d->ctx || !d->pkt || !d->work || !d->latest) { decoder_free(d); return NULL; }
  d->ctx->thread_count = 0;              // as many as there are cores
  d->ctx->thread_type = FF_THREAD_SLICE;  // slice threads add no delay; frame threads would
  d->ctx->flags |= AV_CODEC_FLAG_LOW_DELAY;
  if (avcodec_open2(d->ctx, codec, NULL) < 0) { decoder_free(d); return NULL; }
  pthread_mutex_init(&d->mutex, NULL);
  return d;
}

void decoder_free(Decoder *d) {
  if (!d) return;
  av_frame_free(&d->work);
  av_frame_free(&d->latest);
  av_packet_free(&d->pkt);
  avcodec_free_context(&d->ctx);
  free(d);
}

int decoder_feed(Decoder *d, const uint8_t *data, size_t n) {
  if (av_new_packet(d->pkt, (int)n) < 0) return 0;
  memcpy(d->pkt->data, data, n);
  int out = 0;
  if (avcodec_send_packet(d->ctx, d->pkt) >= 0) {
    while (avcodec_receive_frame(d->ctx, d->work) >= 0) {
      pthread_mutex_lock(&d->mutex);
      av_frame_unref(d->latest);
      av_frame_move_ref(d->latest, d->work);
      d->seq++;
      pthread_mutex_unlock(&d->mutex);
      out++;
    }
  }
  av_packet_unref(d->pkt);
  return out;
}

uint64_t decoder_seq(Decoder *d) {
  pthread_mutex_lock(&d->mutex);
  uint64_t s = d->seq;
  pthread_mutex_unlock(&d->mutex);
  return s;
}

int decoder_latest(Decoder *d, Image *img, uint64_t *seq) {
  memset(img, 0, sizeof(*img));
  AVFrame *f = av_frame_alloc();
  if (!f) return -1;
  pthread_mutex_lock(&d->mutex);
  int ok = d->seq && av_frame_ref(f, d->latest) == 0;
  if (seq) *seq = d->seq;
  pthread_mutex_unlock(&d->mutex);
  int rc = -1;
  if (ok) {
    img->w = f->width;
    img->h = f->height;
    img->rgb = malloc((size_t)img->w * img->h * 3);
    struct SwsContext *sws = sws_getContext(f->width, f->height, f->format, f->width, f->height, AV_PIX_FMT_RGB24,
                                            SWS_BILINEAR, NULL, NULL, NULL);
    if (img->rgb && sws) {
      uint8_t *dst[4] = {img->rgb, NULL, NULL, NULL};
      int dst_stride[4] = {img->w * 3, 0, 0, 0};
      sws_scale(sws, (const uint8_t *const *)f->data, f->linesize, 0, f->height, dst, dst_stride);
      rc = 0;
    } else {
      free(img->rgb);
      img->rgb = NULL;
    }
    sws_freeContext(sws);
  }
  av_frame_free(&f);
  return rc;
}

int frame_resize(Image *img, int w, int h) {
  if (!img->rgb || w <= 0 || h <= 0) return -1;
  if (img->w == w && img->h == h) return 0;
  uint8_t *out = malloc((size_t)w * h * 3);
  struct SwsContext *sws = sws_getContext(img->w, img->h, AV_PIX_FMT_RGB24, w, h, AV_PIX_FMT_RGB24, SWS_BICUBIC, NULL,
                                          NULL, NULL);
  if (!out || !sws) { free(out); sws_freeContext(sws); return -1; }
  const uint8_t *src[4] = {img->rgb, NULL, NULL, NULL};
  int src_stride[4] = {img->w * 3, 0, 0, 0};
  uint8_t *dst[4] = {out, NULL, NULL, NULL};
  int dst_stride[4] = {w * 3, 0, 0, 0};
  sws_scale(sws, src, src_stride, 0, img->h, dst, dst_stride);
  sws_freeContext(sws);
  free(img->rgb);
  img->rgb = out;
  img->w = w;
  img->h = h;
  return 0;
}

static int frame_encode_png(const Image *img, AVPacket **encoded, char *err, size_t err_size) {
  *encoded = NULL;
  if (!img || !img->rgb || img->w <= 0 || img->h <= 0) {
    snprintf(err, err_size, "la imagen RGB no es válida");
    return -1;
  }
  const AVCodec *codec = avcodec_find_encoder(AV_CODEC_ID_PNG);
  if (!codec) { snprintf(err, err_size, "este FFmpeg no trae el codificador PNG"); return -1; }
  AVCodecContext *ctx = avcodec_alloc_context3(codec);
  AVFrame *fr = av_frame_alloc();
  AVPacket *pkt = av_packet_alloc();
  int rc = -1;
  if (!ctx || !fr || !pkt) { snprintf(err, err_size, "sin memoria"); goto out; }
  ctx->width = img->w;
  ctx->height = img->h;
  ctx->pix_fmt = AV_PIX_FMT_RGB24;
  ctx->time_base = (AVRational){1, 25};
  if (avcodec_open2(ctx, codec, NULL) < 0) { snprintf(err, err_size, "no pude abrir el codificador PNG"); goto out; }
  fr->width = img->w;
  fr->height = img->h;
  fr->format = AV_PIX_FMT_RGB24;
  if (av_image_fill_arrays(fr->data, fr->linesize, img->rgb, AV_PIX_FMT_RGB24, img->w, img->h, 1) < 0) {
    snprintf(err, err_size, "no pude preparar la imagen RGB");
    goto out;
  }
  if (avcodec_send_frame(ctx, fr) < 0 || avcodec_receive_packet(ctx, pkt) < 0) { snprintf(err, err_size, "no pude codificar el PNG"); goto out; }
  *encoded = pkt;
  pkt = NULL;
  rc = 0;
out:
  av_packet_free(&pkt);
  av_frame_free(&fr);
  avcodec_free_context(&ctx);
  return rc;
}

static int frame_write_png_packet(const AVPacket *pkt, FILE *f, char *err, size_t err_size) {
  if (fwrite(pkt->data, 1, pkt->size, f) != (size_t)pkt->size || ferror(f)) {
    snprintf(err, err_size, "no pude escribir el PNG");
    return -1;
  }
  return 0;
}

int frame_write_png_fd(const Image *img, int fd, char *err, size_t err_size) {
  AVPacket *pkt = NULL;
  if (frame_encode_png(img, &pkt, err, err_size)) {
    rp_frame_close(fd);
    return -1;
  }
  FILE *f = rp_frame_fdopen(fd, "wb");
  if (!f) {
    rp_frame_close(fd);
    av_packet_free(&pkt);
    snprintf(err, err_size, "no pude abrir el descriptor del PNG");
    return -1;
  }
  int rc = frame_write_png_packet(pkt, f, err, err_size);
  if (fclose(f)) {
    if (!rc) snprintf(err, err_size, "no pude cerrar el descriptor del PNG");
    rc = -1;
  }
  av_packet_free(&pkt);
  return rc;
}

int frame_write_png(const Image *img, const char *path, char *err, size_t err_size) {
  AVPacket *pkt = NULL;
  if (frame_encode_png(img, &pkt, err, err_size)) return -1;
  FILE *f = fopen(path, "wb");
  if (!f) {
    av_packet_free(&pkt);
    snprintf(err, err_size, "no pude abrir %s", path);
    return -1;
  }
  int rc = frame_write_png_packet(pkt, f, err, err_size);
  if (fclose(f)) {
    if (!rc) snprintf(err, err_size, "no pude cerrar %s", path);
    rc = -1;
  }
  av_packet_free(&pkt);
  return rc;
}

#ifndef _WIN32  // Windows uses its own OCR (win/ocr_win.c)
// Tesseract's C API (tesseract/capi.h), loaded at run time.
typedef void TessAPI;
static struct {
  void *lib;
  TessAPI *(*create)(void);
  int (*init3)(TessAPI *, const char *, const char *);
  void (*set_image)(TessAPI *, const unsigned char *, int, int, int, int);
  void (*set_resolution)(TessAPI *, int);
  void (*set_rect)(TessAPI *, int, int, int, int);
  char *(*text)(TessAPI *);
  void (*del_text)(char *);
  void (*end)(TessAPI *);
  void (*del)(TessAPI *);
} T;

static bool tess_load(char *err, size_t err_size) {
  if (T.lib) return true;
  const char *names[] = {"libtesseract.so.5", "libtesseract.so.5.5", "libtesseract.so.5.4", "libtesseract.so.5.3",
                         "libtesseract.so", "libtesseract.5.dylib", "libtesseract.dylib"};
  for (size_t i = 0; i < sizeof(names) / sizeof(names[0]) && !T.lib; i++) T.lib = dlopen(names[i], RTLD_NOW);
  if (!T.lib) { snprintf(err, err_size, "el OCR necesita Tesseract 5 (p. ej. dnf install tesseract / apt install tesseract-ocr)"); return false; }
  *(void **)&T.create = dlsym(T.lib, "TessBaseAPICreate");
  *(void **)&T.init3 = dlsym(T.lib, "TessBaseAPIInit3");
  *(void **)&T.set_image = dlsym(T.lib, "TessBaseAPISetImage");
  *(void **)&T.set_resolution = dlsym(T.lib, "TessBaseAPISetSourceResolution");
  *(void **)&T.set_rect = dlsym(T.lib, "TessBaseAPISetRectangle");
  *(void **)&T.text = dlsym(T.lib, "TessBaseAPIGetUTF8Text");
  *(void **)&T.del_text = dlsym(T.lib, "TessDeleteText");
  *(void **)&T.end = dlsym(T.lib, "TessBaseAPIEnd");
  *(void **)&T.del = dlsym(T.lib, "TessBaseAPIDelete");
  if (!T.create || !T.init3 || !T.set_image || !T.set_rect || !T.text || !T.del_text || !T.end || !T.del) {
    snprintf(err, err_size, "la biblioteca de Tesseract no trae la API de C esperada");
    dlclose(T.lib);
    T.lib = NULL;
    return false;
  }
  return true;
}

// One engine per thread: the scan reads in a thread of its own while the main one moves around the console.
static _Thread_local TessAPI *tess_api;

static void tess_close(void) {
  if (!tess_api) return;
  T.end(tess_api);
  T.del(tess_api);
  tess_api = NULL;
}

void frame_ocr_end(void) { tess_close(); }

char *frame_ocr(const Image *img, int x1, int y1, int x2, int y2, char *err, size_t err_size) {
  if (x1 < 0) x1 = 0;
  if (y1 < 0) y1 = 0;
  if (x2 > img->w) x2 = img->w;
  if (y2 > img->h) y2 = img->h;
  if (x2 - x1 < 2 || y2 - y1 < 2) { snprintf(err, err_size, "la caja queda fuera de la imagen (%dx%d)", img->w, img->h); return NULL; }
  if (!tess_load(err, err_size)) return NULL;
  // One engine for the whole run: loading the languages is the slow part (a scan reads hundreds of boxes; on a
  // Raspberry Pi each load would cost about as much as the reading). Only rp's main thread reads.
  if (!tess_api) {
    TessAPI *fresh = T.create();
    // English, or $RP_OCR_LANG ("eng+spa"...). English alone reads the console's names, tabs and counts as well as
    // English plus Spanish and takes half the time (measured 2026-11-11 with the add-on's Tesseract: ~40 against
    // ~80 ms a box on masterrace; a Raspberry Pi 4 took ~540 ms a box with both).
    const char *env = getenv("RP_OCR_LANG");
    const char *lang = env && *env ? env : "eng";
    if (T.init3(fresh, NULL, lang)) {
      snprintf(err, err_size, "Tesseract no encontró los datos del idioma (tessdata)");
      T.del(fresh);
      return NULL;
    }
    tess_api = fresh;
    static bool registered;  // the main thread's engine closes at exit; another thread's with frame_ocr_end()
    if (!registered) { registered = true; atexit(tess_close); }
  }
  TessAPI *api = tess_api;
  // The crop, scaled 2x: console text is small for Tesseract at 1080p and smaller at 720p (RP_OCR_SCALE, to measure).
  const char *sc = getenv("RP_OCR_SCALE");
  int cw = x2 - x1, ch = y2 - y1, s = sc && atoi(sc) >= 1 && atoi(sc) <= 4 ? atoi(sc) : 2;
  uint8_t *crop = malloc((size_t)cw * s * ch * s * 3);
  if (!crop) { snprintf(err, err_size, "sin memoria"); return NULL; }
  for (int y = 0; y < ch * s; y++)
    for (int x = 0; x < cw * s; x++)
      memcpy(crop + ((size_t)y * cw * s + x) * 3, img->rgb + ((size_t)(y1 + y / s) * img->w + (x1 + x / s)) * 3, 3);
  T.set_image(api, crop, cw * s, ch * s, 3, cw * s * 3);
  if (T.set_resolution) T.set_resolution(api, 300);
  char *t = T.text(api);
  char *res = strdup(t ? t : "");
  if (t) T.del_text(t);
  free(crop);
  return res;
}
#endif

void frame_free(Image *img) {
  free(img->rgb);
  img->rgb = NULL;
}
