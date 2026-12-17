// The home-row name is OCR'd only after two consecutive video frames agree in its text strip.
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#include <direct.h>
#include <io.h>
#define unlink _unlink
#define rmdir _rmdir
#define test_fdopen _fdopen
#define test_close _close
static char *temp_dir(char *path) { return _mktemp_s(path, strlen(path) + 1) || _mkdir(path) ? NULL : path; }
#else
#include <sys/stat.h>
#include <unistd.h>
static char *temp_dir(char *path) { return mkdtemp(path); }
#define test_fdopen fdopen
#define test_close close
#endif
#include "../parse.h"

#define REF_W 1920
#define REF_H 1080

typedef struct { int w, h; uint8_t *rgb; } Image;
typedef struct { int x1, y1, x2, y2; } Box;

enum { TEST_W = 192, TEST_H = 108, TEST_PIXELS = TEST_W * TEST_H * 3, MAX_FRAMES = 64 };
static struct { bool quit; } S;
static bool interrupted;
static uint8_t source[MAX_FRAMES][TEST_PIXELS];
static uint64_t source_seq[MAX_FRAMES], nav_capture_frame_seq;
static int source_kind[MAX_FRAMES], nav_capture_frame_kind;
static int source_count, source_at, captures, waits, ocr_calls, box_calls, legacy_ocr_calls, fail_capture;
static const char *label_text[8] = {"", "YouTube", "ProsperoSunshine", "joined the party", "YouTube Max'd", "YouTube"};
static bool truncate_narrow_youtube, partial_notice_on_wide_box;
static int ocr_advance_ms;
static char trace_log[4096];
static Image saved_frame;
static int saved_writes;
static bool png_write_error;

static void test_trace_event(const char *stage, const char *reason, unsigned count) {
  char line[160];
  snprintf(line, sizeof(line), "PS5_CONNECT_TRACE stage=%s reason=%s count=%u\n", stage, reason, count);
  strncat(trace_log, line, sizeof(trace_log) - strlen(trace_log) - 1);
}
#define RP_TRACE_EVENT(stage, reason, count) test_trace_event(stage, reason, count)

static void set_box(uint8_t *rgb, int x1, int y1, int x2, int y2, uint8_t value) {
  for (int y = y1; y < y2; y++)
    for (int x = x1; x < x2; x++)
      memset(rgb + ((size_t)y * TEST_W + x) * 3, value, 3);
}

static void make_frame(int index, int label, uint8_t animation) {
  uint8_t *rgb = source[index];
  memset(rgb, 0, TEST_PIXELS);
  set_box(rgb, 35, 23, 130, 31, (uint8_t)label);
  set_box(rgb, 18, 34, 36, 55, animation);  // Animated artwork lies outside the text strip.
}

static void append_right_label(int label, uint8_t animation, int right_label) {
  source_seq[source_count] = (uint64_t)source_count + 1;
  source_kind[source_count] = 1;
  make_frame(source_count, label, animation);
  set_box(source[source_count], 65, 23, 90, 31, (uint8_t)right_label);
  source_count++;
}

static int nav_capture(Image *im) {
  if (++captures == fail_capture || source_at >= source_count) return -1;
  im->w = TEST_W;
  im->h = TEST_H;
  im->rgb = malloc(TEST_PIXELS);
  if (!im->rgb) return -1;
  memcpy(im->rgb, source[source_at++], TEST_PIXELS);
  nav_capture_frame_seq = source_seq[source_at - 1];
  nav_capture_frame_kind = source_kind[source_at - 1];
  return 0;
}

static int nav_capture_fresh(Image *im, double deadline) { (void)deadline; return nav_capture(im); }

static void sleep_ms(int ms) { waits += ms; }
static void frame_free(Image *im) { free(im->rgb); memset(im, 0, sizeof(*im)); }
static int frame_write_png_fd(const Image *im, int fd, char *err, size_t err_size) {
  (void)err; (void)err_size;
  FILE *file = test_fdopen(fd, "wb");
  if (!file) { test_close(fd); return -1; }
  frame_free(&saved_frame);
  saved_frame.w = im->w; saved_frame.h = im->h;
  saved_frame.rgb = malloc((size_t)im->w * im->h * 3);
  if (!saved_frame.rgb) { fclose(file); return -1; }
  memcpy(saved_frame.rgb, im->rgb, (size_t)im->w * im->h * 3);
  saved_writes++;
  fputs(png_write_error ? "partial" : "test-png", file);
  return fclose(file) || png_write_error ? -1 : 0;
}
static void say(const char *fmt, ...) { (void)fmt; }
#include "../rejection_capture.inc"
static double elapsed(void) { return waits / 1000.0; }
static bool youtube_title_name(const char *title) { return title && !strcmp(title, "YouTube"); }
static void norm_title(const char *in, char *out, size_t size) {
  size_t n = 0;
  for (const unsigned char *p = (const unsigned char *)in; *p && n + 1 < size; p++)
    if ((*p >= 'A' && *p <= 'Z') || (*p >= 'a' && *p <= 'z') || (*p >= '0' && *p <= '9'))
      out[n++] = (char)(*p >= 'A' && *p <= 'Z' ? *p + ('a' - 'A') : *p);
  out[n] = 0;
}

static bool read_exact_ex(const Image *im, const Box *boxes, int count, const char *title, char *seen, size_t size,
                          bool *notice_found) {
  if (notice_found) *notice_found = false;
  if (count == 3 && boxes[0].x1 == 350 && boxes[0].x2 == 650 && boxes[0].y1 == 240 && boxes[0].y2 == 330 &&
      boxes[1].x1 == 350 && boxes[1].x2 == 750 && boxes[1].y1 == 240 && boxes[1].y2 == 330 &&
      boxes[2].x1 == 350 && boxes[2].x2 == 900 && boxes[2].y1 == 240 && boxes[2].y2 == 330) {
    ocr_calls++;
    int x = boxes[0].x1 * im->w / REF_W;
    int y = boxes[0].y1 * im->h / REF_H;
    unsigned label = im->rgb[((size_t)y * im->w + x) * 3];
    bool exact = false, longer = false;
    size_t longest = 0;
    const char *display = "";
    for (int i = 0; i < count; i++) {
      box_calls++;
      const char *text = label < 8 ? label_text[label] : "";
      int right_x = boxes[i].x2 * im->w / REF_W - 1;
      unsigned box_label = im->rgb[((size_t)y * im->w + right_x) * 3];
      if (truncate_narrow_youtube && label == 1 && i == 0) text = "YouTube";
      if (truncate_narrow_youtube && label == 1 && i > 0) text = "YouTube Max'd";
      if (partial_notice_on_wide_box && label == 1 && i == 0) text = "YouTube";
      if (partial_notice_on_wide_box && label == 1 && box_label == 3 && i == 1) text = "ne party";
      if (partial_notice_on_wide_box && label == 1 && box_label == 3 && i == 2) text = "";
      char normalized[128];
      norm_title(text, normalized, sizeof(normalized));
      if (notice_found && (strstr(normalized, "joined") || strstr(normalized, "party"))) *notice_found = true;
      if (!strcmp(text, title)) exact = true;
      if (!strcmp(title, "YouTube") && !strcmp(text, "YouTube Max'd")) longer = true;
      if (strlen(text) > longest) { longest = strlen(text); display = text; }
      if (!strcmp(text, title) && !longer) display = text;
    }
    snprintf(seen, size, "%s", display);
    waits += ocr_advance_ms;
    return exact && !longer;
  }
  if (count != 3 || boxes[0].x1 != 166 || boxes[0].y1 != 690) return false;
  legacy_ocr_calls++;
  snprintf(seen, size, "Example Game");
  return !strcmp(seen, title);
}

static bool read_exact(const Image *im, const Box *boxes, int count, const char *title, char *seen, size_t size) {
  return read_exact_ex(im, boxes, count, title, seen, size, NULL);
}

#include "../home_name_stability.inc"

static int failed;
#define CHECK(c) do { if (!(c)) { fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #c); failed++; } } while (0)

static void reset(void) {
  rp_clear_rejection_capture();
  frame_free(&saved_frame);
  saved_writes = 0;
  png_write_error = false;
  memset(trace_log, 0, sizeof(trace_log));
  memset(source, 0, sizeof(source));
  memset(source_seq, 0, sizeof(source_seq));
  memset(source_kind, 0, sizeof(source_kind));
  source_count = source_at = captures = waits = ocr_calls = box_calls = legacy_ocr_calls = fail_capture = 0;
  nav_capture_frame_seq = 0;
  nav_capture_frame_kind = 0;
  truncate_narrow_youtube = false;
  partial_notice_on_wide_box = false;
  ocr_advance_ms = 0;
  S.quit = interrupted = false;
}

static void append(int label, uint8_t animation) {
  source_seq[source_count] = (uint64_t)source_count + 1;
  source_kind[source_count] = 1;
  make_frame(source_count++, label, animation);
}

static void append_seq(int label, uint8_t animation, uint64_t seq) {
  source_seq[source_count] = seq;
  source_kind[source_count] = 1;
  make_frame(source_count++, label, animation);
}

int main(void) {
  Image im = {0};
  char seen[128];

  reset();
  append(1, 10); append(1, 20);  // The Prospero gloss changes the art, but not the label.
  CHECK(home_name_uses_stability(RP_CAT_MEDIA, "YouTube"));
  CHECK(!home_name_uses_stability(RP_CAT_GAME, "YouTube"));
  double deadline = home_name_deadline(RP_CAT_MEDIA, "YouTube");
  CHECK(deadline > elapsed());
  CHECK(home_name_capture(&im, RP_CAT_MEDIA, "YouTube", deadline) == 0);
  CHECK(home_name_is(&im, "YouTube", RP_CAT_MEDIA, 0, false, 0, seen, sizeof(seen)));
  CHECK(captures == 2 && waits == 150 && ocr_calls == 1 && box_calls == 3 && !strcmp(seen, "YouTube"));
  CHECK(strstr(trace_log, "stage=frame_stability reason=stable count=1") != NULL);
  CHECK(strstr(trace_log, "stage=name_read reason=ocr_exact count=1") != NULL);
  frame_free(&im);

  reset();
  append(4, 10); append(4, 20);  // The longer product name must not pass as YouTube.
  CHECK(nav_capture(&im) == 0);
  CHECK(!home_name_is(&im, "YouTube", RP_CAT_MEDIA, 0, false, 0, seen, sizeof(seen)));
  CHECK(captures == 2 && ocr_calls == 1 && box_calls == 3 && !strcmp(seen, "YouTube Max'd"));
  CHECK(strstr(trace_log, "stage=name_read reason=ocr_mismatch count=1") != NULL);
  frame_free(&im);

  reset();
  truncate_narrow_youtube = true;
  append(1, 10); append(1, 20);
  CHECK(nav_capture(&im) == 0);
  CHECK(!home_name_is(&im, "YouTube", RP_CAT_MEDIA, 0, false, 0, seen, sizeof(seen)));
  CHECK(ocr_calls == 1 && box_calls == 3 && !strcmp(seen, "YouTube Max'd"));
  frame_free(&im);

  reset();
  append(2, 10); append(2, 20); append(1, 30); append(1, 40);  // OCR may see old title but cannot accept it after movement.
  CHECK(nav_capture(&im) == 0);
  uint64_t baseline = home_name_roi_hash(&im);
  CHECK(home_name_is(&im, "YouTube", RP_CAT_MEDIA, baseline, true, 0, seen, sizeof(seen)));
  CHECK(captures == 4 && waits == 450 && ocr_calls == 2 && !strcmp(seen, "YouTube"));
  frame_free(&im);

  reset();
  for (int i = 0; i < 15; i++) append(3, (uint8_t)i);  // The join notice stays visible for more than two seconds.
  append(1, 30); append(1, 40);  // Wait without pressing anything; then recognize the clean label.
  CHECK(nav_capture(&im) == 0);
  CHECK(home_name_is(&im, "YouTube", RP_CAT_MEDIA, 0, false, 0, seen, sizeof(seen)));
  CHECK(captures == 17 && waits == 2400 && ocr_calls == 2 && !strcmp(seen, "YouTube") && !home_name_unavailable);
  frame_free(&im);

  reset();
  partial_notice_on_wide_box = true;
  append_right_label(1, 1, 3); append_right_label(1, 2, 3);
  append_right_label(1, 3, 1); append_right_label(1, 4, 1);
  CHECK(nav_capture(&im) == 0);
  baseline = home_name_roi_hash(&im);
  CHECK(home_name_is(&im, "YouTube", RP_CAT_MEDIA, 0, false, 0, seen, sizeof(seen)));
  CHECK(captures == 4 && ocr_calls == 2 && !home_name_unavailable && !strcmp(seen, "YouTube") &&
        home_name_roi_hash(&im) == baseline);
  CHECK(strstr(trace_log, "stage=frame_stability reason=roi_changed count=") != NULL);
  frame_free(&im);

  reset();
  append(3, 1); append(3, 2); append(3, 3); append(1, 4); append(1, 5);
  CHECK(nav_capture(&im) == 0);
  baseline = home_name_roi_hash(&im);  // The toast was already present before movement.
  CHECK(home_name_is(&im, "YouTube", RP_CAT_MEDIA, baseline, true, 0, seen, sizeof(seen)));
  CHECK(captures == 5 && ocr_calls == 2 && !home_name_unavailable && !strcmp(seen, "YouTube"));
  frame_free(&im);

  reset();
  for (int i = 0; i < MAX_FRAMES; i++) append(3, (uint8_t)i);  // A permanent overlay must stop before navigation.
  CHECK(nav_capture(&im) == 0);
  CHECK(!home_name_is(&im, "YouTube", RP_CAT_MEDIA, 0, false, 0, seen, sizeof(seen)));
  CHECK(home_name_unavailable && ocr_calls == 1 && elapsed() <= HOME_NAME_BUDGET_SEC && !strcmp(seen, "joined the party"));
  frame_free(&im);

  reset();
  for (int i = 0; i <= HOME_NAME_STABLE_PAIRS; i++) append((i & 1) ? 2 : 1, (uint8_t)i);
  CHECK(nav_capture(&im) == 0);
  strcpy(seen, "dirty");
  CHECK(!home_name_is(&im, "YouTube", RP_CAT_MEDIA, 0, false, 0, seen, sizeof(seen)));
  CHECK(captures == HOME_NAME_STABLE_PAIRS + 1 && ocr_calls == 0 && waits == HOME_NAME_STABLE_PAIRS * 150 &&
        home_name_unavailable && !seen[0]);
  CHECK(strstr(trace_log, "stage=frame_stability reason=stable_pairs_exhausted count=8") != NULL);
  CHECK(rp_rejection_image.rgb && rp_rejection_image.w == TEST_W && rp_rejection_image.h == TEST_H);
  CHECK(rp_finish_rejection_capture(false, "/data/remote_play/last-visual-rejection.png") == 0);
  CHECK(saved_writes == 0);
  frame_free(&im);

  reset();
  append(1, 10); append(1, 20);
  CHECK(nav_capture(&im) == 0);
  fail_capture = captures + 1;
  strcpy(seen, "dirty");
  CHECK(!home_name_is(&im, "YouTube", RP_CAT_MEDIA, 0, false, 0, seen, sizeof(seen)));
  CHECK(ocr_calls == 0 && home_name_unavailable && !seen[0]);
  CHECK(strstr(trace_log, "stage=frame_stability reason=fresh_frame_timeout count=0") != NULL);
  CHECK(rp_rejection_image.rgb && rp_rejection_image.w == TEST_W && rp_rejection_image.h == TEST_H);
  char capture_dir[128] = "rp-capture-XXXXXX", capture_path[192];
  if (!temp_dir(capture_dir)) return 2;
  int capture_path_len = snprintf(capture_path, sizeof(capture_path), "%s/latest.png", capture_dir);
  if (capture_path_len < 0 || (size_t)capture_path_len >= sizeof(capture_path)) return 2;
  FILE *old = fopen(capture_path, "wb");
  CHECK(old != NULL);
  if (old) { fputs("previous", old); fclose(old); }
  png_write_error = true;
  CHECK(rp_finish_rejection_capture(true, capture_path) == -1);
  char file_data[32] = {0};
  old = fopen(capture_path, "rb");
  CHECK(old != NULL);
  if (old) { fread(file_data, 1, sizeof(file_data) - 1, old); fclose(old); }
  CHECK(!strcmp(file_data, "previous"));
  png_write_error = false;
  rp_remember_rejection_capture(&im);
  CHECK(rp_finish_title_capture(true, false, capture_path) == 0);
  CHECK(saved_writes == 1);  // A recovered open discards its intermediate rejection frame.
  rp_remember_rejection_capture(&im);
  CHECK(rp_finish_title_capture(false, true, capture_path) == 0);
  CHECK(saved_writes == 1);  // A later unrelated failure cannot persist that frame.
  rp_remember_rejection_capture(&im);
  CHECK(rp_finish_title_capture(true, true, capture_path) == 1);
  CHECK(saved_writes == 2);
  CHECK(strstr(trace_log, "stage=rejection_capture reason=saved count=1") != NULL);
  memset(file_data, 0, sizeof(file_data));
  old = fopen(capture_path, "rb");
  CHECK(old != NULL);
  if (old) { fread(file_data, 1, sizeof(file_data) - 1, old); fclose(old); }
  CHECK(!strcmp(file_data, "test-png"));
  Image row_frame = {TEST_W, TEST_H, malloc(TEST_PIXELS)};
  Image library_frame = {TEST_W, TEST_H, malloc(TEST_PIXELS)};
  Image unrelated_frame = {TEST_W, TEST_H, malloc(TEST_PIXELS)};
  CHECK(row_frame.rgb != NULL && library_frame.rgb != NULL && unrelated_frame.rgb != NULL);
  if (row_frame.rgb && library_frame.rgb && unrelated_frame.rgb) {
    memset(row_frame.rgb, 0x11, TEST_PIXELS);
    memset(library_frame.rgb, 0x42, TEST_PIXELS);
    memset(unrelated_frame.rgb, 0x73, TEST_PIXELS);
    rp_remember_rejection_capture(&row_frame);
    CHECK(rp_finish_title_capture(true, true, capture_path) == 1);
    CHECK(saved_frame.w == TEST_W && saved_frame.h == TEST_H && saved_frame.rgb[0] == 0x11);
    rp_remember_rejection_capture(&row_frame);  // Earlier row context.
    rp_remember_rejected_candidate(&row_frame);  // Artwork-only YouTube candidate.
    rp_remember_exact_target(&library_frame);  // Exact YouTube title before a later confirmation capture fails.
    rp_remember_rejection_capture(&unrelated_frame);  // A transition without focus is lower priority.
    rp_remember_rejected_candidate(&unrelated_frame);  // Max'd may share artwork, but its name is not exact.
    CHECK(rp_finish_title_capture(true, true, capture_path) == 1);
    CHECK(saved_frame.w == TEST_W && saved_frame.h == TEST_H && saved_frame.rgb[0] == 0x42);
    CHECK(saved_writes == 4);
  }
  frame_free(&row_frame);
  frame_free(&library_frame);
  frame_free(&unrelated_frame);
  unlink(capture_path);
  rmdir(capture_dir);
  frame_free(&im);

  reset();
  append_seq(1, 10, 50); append_seq(1, 10, 50); append_seq(1, 10, 51);
  CHECK(nav_capture(&im) == 0);
  CHECK(home_name_is(&im, "YouTube", RP_CAT_MEDIA, 0, false, 0, seen, sizeof(seen)));
  CHECK(captures == 3 && waits == 300 && ocr_calls == 1);
  frame_free(&im);

  reset();
  for (int i = 0; i < MAX_FRAMES; i++) append_seq(1, 10, 77);  // Frozen decoder sequence: copies are not fresh frames.
  CHECK(nav_capture(&im) == 0);
  CHECK(!home_name_is(&im, "YouTube", RP_CAT_MEDIA, 0, false, elapsed() + 0.45, seen, sizeof(seen)));
  CHECK(home_name_unavailable && ocr_calls == 0 && elapsed() <= 0.45 && captures <= 5);
  frame_free(&im);

  reset();
  append(1, 10); append(1, 20);
  CHECK(nav_capture(&im) == 0);
  ocr_advance_ms = 400;  // The capture fits, but OCR itself finishes after the shared deadline.
  CHECK(!home_name_is(&im, "YouTube", RP_CAT_MEDIA, 0, false, elapsed() + 0.35, seen, sizeof(seen)));
  CHECK(home_name_unavailable && ocr_calls == 1 && elapsed() > 0.35);
  frame_free(&im);

  reset();
  append(1, 10);
  CHECK(nav_capture(&im) == 0);
  CHECK(home_name_is(&im, "Example Game", RP_CAT_GAME, 0, false, 0, seen, sizeof(seen)));
  CHECK(captures == 1 && waits == 0 && ocr_calls == 0 && legacy_ocr_calls == 1);
  frame_free(&im);

  printf("home-name stability before OCR: %d failed assertions\n", failed);
  return failed ? 1 : 0;
}
