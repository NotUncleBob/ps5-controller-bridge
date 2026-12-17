#include <errno.h>
#include <fcntl.h>
#include <sys/stat.h>
#ifdef _WIN32
#include <io.h>
#include <process.h>
#include <windows.h>
#else
#include <unistd.h>
#endif

// Keep one full frame associated with the active search. A confirmed target name outranks an artwork-only candidate,
// and either outranks unrelated navigation frames. Persist it only if the title-opening action fails to confirm.
#define RP_REJECTION_CAPTURE_MAX_SIZE (16u * 1024u * 1024u)
static Image rp_rejection_image = {0};
static unsigned rp_rejection_capture_priority;

static void rp_clear_rejection_capture(void) {
  free(rp_rejection_image.rgb);
  memset(&rp_rejection_image, 0, sizeof(rp_rejection_image));
  rp_rejection_capture_priority = 0;
}

static void rp_remember_rejection_capture_at(const Image *im, unsigned priority) {
  if (rp_rejection_image.rgb && priority < rp_rejection_capture_priority) return;
  if (!im || !im->rgb || im->w <= 0 || im->h <= 0 ||
      (size_t)im->w > SIZE_MAX / (size_t)im->h / 3) {
    RP_TRACE_EVENT("rejection_capture", "invalid_frame", 0);
    return;
  }
  size_t bytes = (size_t)im->w * (size_t)im->h * 3;
  uint8_t *copy = malloc(bytes);
  if (!copy) {
    RP_TRACE_EVENT("rejection_capture", "memory_error", 0);
    return;
  }
  memcpy(copy, im->rgb, bytes);
  free(rp_rejection_image.rgb);
  rp_rejection_image.w = im->w;
  rp_rejection_image.h = im->h;
  rp_rejection_image.rgb = copy;
  rp_rejection_capture_priority = priority;
}

static void rp_remember_rejection_capture(const Image *im) {
  rp_remember_rejection_capture_at(im, 1);
}

static void rp_remember_rejected_candidate(const Image *im) {
  rp_remember_rejection_capture_at(im, 2);
}

static void rp_remember_exact_target(const Image *im) {
  rp_remember_rejection_capture_at(im, 3);
}

static int rp_capture_open_exclusive(const char *path) {
#ifdef _WIN32
  return _open(path, _O_WRONLY | _O_CREAT | _O_EXCL | _O_BINARY, _S_IREAD | _S_IWRITE);
#else
  return open(path, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, S_IRUSR | S_IWUSR);
#endif
}

static int rp_capture_close(int fd) {
#ifdef _WIN32
  return _close(fd);
#else
  return close(fd);
#endif
}

static int rp_capture_unlink(const char *path) {
#ifdef _WIN32
  return _unlink(path);
#else
  return unlink(path);
#endif
}

static long rp_capture_process_id(void) {
#ifdef _WIN32
  return (long)_getpid();
#else
  return (long)getpid();
#endif
}

static int rp_capture_lstat(const char *path, struct stat *info) {
#ifdef _WIN32
  return _stat(path, info);
#else
  return lstat(path, info);
#endif
}

static int rp_capture_replace(const char *source, const char *target) {
#ifdef _WIN32
  return MoveFileExA(source, target, MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH) ? 0 : -1;
#else
  return rename(source, target);
#endif
}

static int rp_write_rejection_png_atomic(const Image *im, const char *path) {
  static unsigned serial;
  if (!path || !*path) return -1;
  size_t path_size = strlen(path);
  if (path_size > SIZE_MAX - 64) return -1;
  char *temporary = malloc(path_size + 64);
  if (!temporary) return -1;

  int fd = -1;
  for (unsigned attempt = 0; attempt < 32; attempt++) {
    unsigned id = serial++;
    int n = snprintf(temporary, path_size + 64, "%s.tmp.%ld.%u", path, rp_capture_process_id(), id);
    if (n < 0 || (size_t)n >= path_size + 64) break;
    fd = rp_capture_open_exclusive(temporary);
    if (fd >= 0 || errno != EEXIST) break;
  }
  if (fd < 0) {
    free(temporary);
    return -1;
  }
  char err[160] = {0};
  struct stat opened, info;
  if (fstat(fd, &opened) || !S_ISREG(opened.st_mode) || opened.st_nlink != 1) {
    rp_capture_close(fd);
    rp_capture_unlink(temporary);
    free(temporary);
    return -1;
  }
  int rc = frame_write_png_fd(im, fd, err, sizeof(err));
  fd = -1;  // frame_write_png_fd consumes and closes the exclusively created descriptor.
  if (rc || rp_capture_lstat(temporary, &info) || !S_ISREG(info.st_mode) || info.st_nlink != 1 ||
      info.st_dev != opened.st_dev || info.st_ino != opened.st_ino ||
      info.st_size <= 0 || (uint64_t)info.st_size > RP_REJECTION_CAPTURE_MAX_SIZE ||
      rp_capture_replace(temporary, path)) {
    rp_capture_unlink(temporary);
    free(temporary);
    return -1;
  }
  free(temporary);
  return 0;
}

static int rp_save_rejection_capture(const char *path) {
  if (!path || !*path || !rp_rejection_image.rgb) {
    RP_TRACE_EVENT("rejection_capture", "unavailable", 0);
    rp_clear_rejection_capture();
    return 0;
  }
  if (rp_write_rejection_png_atomic(&rp_rejection_image, path)) {
    RP_TRACE_EVENT("rejection_capture", "write_failed", 0);
    rp_clear_rejection_capture();
    return -1;
  }
  RP_TRACE_EVENT("rejection_capture", "saved", 1);
  rp_clear_rejection_capture();
  return 1;
}

static int rp_finish_rejection_capture(bool action_failed, const char *path) {
  if (action_failed) return rp_save_rejection_capture(path);
  rp_clear_rejection_capture();
  return 0;
}

static int rp_finish_title_capture(bool is_open_action, bool action_failed, const char *path) {
  if (!is_open_action) {
    rp_clear_rejection_capture();
    return 0;
  }
  return rp_finish_rejection_capture(action_failed, path);
}
