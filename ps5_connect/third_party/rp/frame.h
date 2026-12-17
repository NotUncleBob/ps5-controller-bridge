// rp: a picture from the stream. chiaki hands over the stream header (H.264 SPS+PPS, HEVC VPS+SPS+PPS) as its own
// sample after each profile switch (lib/src/videoreceiver.c:172), so a frame decodes from that header plus an IDR.
// Decoding is FFmpeg's libavcodec; the PNG is libavcodec's encoder; OCR is Tesseract, loaded at run time so rp works
// without it.
#ifndef RP_FRAME_H
#define RP_FRAME_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef struct {
  bool idr;     // H.264 type 5; HEVC types 19-21
  bool params;  // H.264 SPS/PPS; HEVC VPS/SPS/PPS
  bool hevc_vps;
} NalInfo;

NalInfo nal_scan(const uint8_t *buf, size_t n, bool hevc);

typedef struct {
  int w, h;
  uint8_t *rgb;  // w*h*3
} Image;

// Decodes header+idr (Annex B) into RGB. Returns 0, or -1 with a message.
int frame_decode(const uint8_t *data, size_t n, bool hevc, Image *img, char *err, size_t err_size);
int frame_write_png(const Image *img, const char *path, char *err, size_t err_size);
// Consumes fd, including on failure; used for exclusive temporary files before atomic rename.
int frame_write_png_fd(const Image *img, int fd, char *err, size_t err_size);
// The text inside the box (in image pixels). Returns a malloc'd string, or NULL with a message.
char *frame_ocr(const Image *img, int x1, int y1, int x2, int y2, char *err, size_t err_size);
void frame_free(Image *img);
// Closes the calling thread's OCR engine (a thread that read with frame_ocr, before it ends). Nothing on Windows.
void frame_ocr_end(void);
// Scales the picture in place to w x h (bicubic). Returns 0, or -1 leaving it untouched.
int frame_resize(Image *img, int w, int h);

// A decoder fed with every video sample, so a picture of the screen is at hand without waiting for an IDR.
typedef struct Decoder Decoder;
Decoder *decoder_new(bool hevc);
void decoder_free(Decoder *d);
// Feeds one sample (Annex B); keeps the last decoded picture. Returns how many pictures came out.
int decoder_feed(Decoder *d, const uint8_t *data, size_t n);
// The last picture in RGB and its sequence number (1, 2, ...); -1 when none yet. Safe from another thread.
int decoder_latest(Decoder *d, Image *img, uint64_t *seq);
uint64_t decoder_seq(Decoder *d);

#endif
