// Check PNG output without Remote Play: encoder failure must not truncate an existing destination.
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../frame.h"
#ifdef _WIN32
#include <direct.h>
#include <fcntl.h>
#include <io.h>
#include <sys/stat.h>
#define open _open
#define close _close
#define unlink _unlink
#define rmdir _rmdir
#define O_BINARY _O_BINARY
static char *temp_dir(char *path) { return _mktemp_s(path, strlen(path) + 1) || _mkdir(path) ? NULL : path; }
#else
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
static char *temp_dir(char *path) { return mkdtemp(path); }
#define O_BINARY 0
#endif

static int failed;
#define CHECK(condition) do { if (!(condition)) { fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #condition); failed++; } } while (0)

static bool file_equals(const char *path, const char *expected) {
  char contents[64] = {0};
  FILE *file = fopen(path, "rb");
  if (!file) return false;
  size_t length = fread(contents, 1, sizeof(contents) - 1, file);
  bool read_ok = !ferror(file);
  int close_rc = fclose(file);
  return read_ok && !close_rc && length == strlen(expected) && !memcmp(contents, expected, length);
}

static bool has_png_header(const char *path, int width, int height) {
  unsigned char header[24] = {0};
  FILE *file = fopen(path, "rb");
  if (!file) return false;
  size_t length = fread(header, 1, sizeof(header), file);
  fclose(file);
  static const unsigned char signature[8] = {0x89, 'P', 'N', 'G', '\r', '\n', 0x1a, '\n'};
  return length == sizeof(header) && !memcmp(header, signature, sizeof(signature)) &&
         header[12] == 'I' && header[13] == 'H' && header[14] == 'D' && header[15] == 'R' &&
         header[16] == (unsigned char)(width >> 24) && header[17] == (unsigned char)(width >> 16) &&
         header[18] == (unsigned char)(width >> 8) && header[19] == (unsigned char)width &&
         header[20] == (unsigned char)(height >> 24) && header[21] == (unsigned char)(height >> 16) &&
         header[22] == (unsigned char)(height >> 8) && header[23] == (unsigned char)height;
}

int main(void) {
  char folder[128] = "rp-frame-XXXXXX";
  if (!temp_dir(folder)) return 2;
  char path[192], fd_path[192];
  int length = snprintf(path, sizeof(path), "%s/conventional.png", folder);
  int fd_length = snprintf(fd_path, sizeof(fd_path), "%s/exclusive.png", folder);
  if (length < 0 || (size_t)length >= sizeof(path) || fd_length < 0 || (size_t)fd_length >= sizeof(fd_path)) {
    rmdir(folder);
    return 2;
  }

  FILE *existing = fopen(path, "wb");
  CHECK(existing != NULL);
  if (existing) { fputs("previous", existing); fclose(existing); }

  Image invalid = {0};
  char err[160] = {0};
  CHECK(frame_write_png(&invalid, path, err, sizeof(err)) != 0);
  CHECK(file_equals(path, "previous"));

  uint8_t pixels[18] = {0, 40, 80, 120, 160, 200, 240, 200, 160,
                        120, 80, 40, 10, 30, 50, 70, 90, 110};
  Image image = {3, 2, pixels};
  CHECK(frame_write_png(&image, path, err, sizeof(err)) == 0);
  CHECK(has_png_header(path, image.w, image.h));

  int fd = open(fd_path, O_WRONLY | O_CREAT | O_EXCL | O_BINARY, 0600);
  CHECK(fd >= 0);
  if (fd >= 0) CHECK(frame_write_png_fd(&image, fd, err, sizeof(err)) == 0);
  CHECK(has_png_header(fd_path, image.w, image.h));

  unlink(path);
  unlink(fd_path);
  rmdir(folder);
  printf("PNG writer preserves existing output on encoder failure: %d failed assertions\n", failed);
  return failed ? 1 : 0;
}
