// Exercise the production home-row navigation with simulated icon recognition and changing/unknown neighbors.
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "parse.h"
#ifdef _WIN32
#include <direct.h>
#define setenv(k,v,o) _putenv_s(k,v)
static char *temp_dir(char *path) { return _mktemp_s(path, strlen(path) + 1) || _mkdir(path) ? NULL : path; }
#else
static char *temp_dir(char *path) { return mkdtemp(path); }
#endif

#define ROW_SLOTS 16
#define ROW_MOVES 18
#define PLAN(...) ((void)0)
#define ESTOY(...) ((void)0)
#define say(...) ((void)0)
typedef struct { uint8_t *rgb; } Image;
static uint8_t fake_image_pixel;
static struct { bool quit; } S;
static bool interrupted, name_ok;
static int frames[4][ROW_SLOTS], captures, reads, moves, name_checks, fail_capture, alt_slot;
static int alt_sequence[8], alt_sequence_len, alt_reads;
static int alt_signature, youtube_row_match_signature;
static bool media_row_candidate_seen, home_name_unavailable, confirm_unavailable;
static int remembered_frames;
static void rp_remember_rejection_capture(const Image *im) { if (im && im->rgb) remembered_frames++; }
static void rp_remember_rejected_candidate(const Image *im) { if (im && im->rgb) remembered_frames++; }
static bool home_name_uses_stability(int category, const char *title) {
  return category == RP_CAT_MEDIA && title && !strcmp(title, "YouTube");
}
static double home_name_deadline(int category, const char *title) { (void)category; (void)title; return 3; }
static int row_place_by_name(const char *d, const char *c, const char *t) { return 12; }
static int row_capture(Image *im) {
  im->rgb = &fake_image_pixel;
  return ++captures == fail_capture ? -1 : 0;
}
static int nav_capture(Image *im) { im->rgb = &fake_image_pixel; return 0; }
static int nav_capture_fresh(Image *im, double deadline) { (void)deadline; return nav_capture(im); }
static void row_identify(const Image *im, const char *d, const char *c, int *who, double *diff, int target) {
  memcpy(who, frames[reads < 4 ? reads : 3], sizeof(frames[0]));
  memset(diff, 0, ROW_SLOTS * sizeof(*diff));
  reads++;
}
static int row_identify_alternate(const Image *im, const char *covers, int *signature) {
  int i = alt_reads++;
  if (signature) *signature = alt_signature;
  return i < alt_sequence_len ? alt_sequence[i] : alt_slot;
}
static void frame_free(Image *im) {}
static double elapsed(void) { return 0; }
static void row_say(const int *who, const double *diff) {}
static void tap(int button, int count) { moves++; }
static void sleep_ms(int ms) {}
static uint64_t home_name_roi_hash(const Image *im) { (void)im; return 42; }
static bool confirm_name_context(const char *title, int where, int col, bool first, int category,
                                uint64_t baseline, bool moved, double deadline) {
  (void)title; (void)where; (void)col; (void)first; (void)category; (void)baseline; (void)moved; (void)deadline;
  name_checks++;
  home_name_unavailable = confirm_unavailable;
  return name_ok;
}

#include "../home_row.inc"

static int failed;
#define CHECK(c) do { if (!(c)) { fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #c); failed++; } } while (0)
static void reset(void) {
  memset(frames, 0, sizeof(frames));
  captures = reads = moves = name_checks = fail_capture = 0;
  remembered_frames = 0;
  alt_sequence_len = alt_reads = 0;
  alt_signature = youtube_row_match_signature = 0;
  media_row_candidate_seen = false;
  confirm_unavailable = false;
  memset(alt_sequence, 0, sizeof(alt_sequence));
  alt_slot = -1;
  S.quit = interrupted = name_ok = false;
}

int main(void) {
  char folder[] = "rp-row-XXXXXX", path[128], altpath[128];
  if (!temp_dir(folder)) return 2;
  snprintf(path, sizeof(path), "%s/media-012.png", folder);
  snprintf(altpath, sizeof(altpath), "%s/youtube.png", folder);
  FILE *f = fopen(path, "wb");
  if (!f) return 2;
  fclose(f);
  f = fopen(altpath, "wb");
  if (!f) return 2;
  fclose(f);
  setenv("RP_COVERS", folder, 1);
  Action a = {.category = RP_CAT_MEDIA, .index = 12};
  strcpy(a.title, "YouTube");

  reset(); frames[0][0] = 12; name_ok = true;  // The old index's image still needs the selected app's exact name.
  CHECK(row_by_picture(&a) == 1 && moves == 0 && name_checks == 1);
  CHECK(remembered_frames > 0);  // Keep the complete home-row frame until this title-opening action resolves.
  reset(); frames[0][0] = 12; confirm_unavailable = true;
  CHECK(row_by_picture(&a) == -1 && moves == 0 && name_checks == 1);  // A failed confirmation aborts before more input.
  reset(); frames[0][0] = 12; frames[0][2] = 12;
  CHECK(row_by_picture(&a) == 0 && moves == 0 && name_checks == 0);  // Two logos for one place are ambiguous.
  reset(); frames[0][2] = 12; frames[0][0] = 6; frames[1][0] = 12; frames[1][1] = 8; name_ok = true;
  CHECK(row_by_picture(&a) == 1 && moves == 1 && name_checks == 1);  // Target matches; neighbor changed.
  reset(); frames[0][3] = 12; frames[0][2] = 6; frames[0][4] = 8;
  frames[1][1] = 6; frames[1][2] = 8;
  CHECK(row_by_picture(&a) == 0 && name_checks == 1);  // Neighbors alone cannot prove YouTube is selected.
  reset(); frames[0][2] = 12; name_ok = true;
  CHECK(row_by_picture(&a) == 1 && name_checks == 1);  // Selected icon appearance changed, exact name confirms.
  reset(); frames[0][2] = 12;
  CHECK(row_by_picture(&a) == 0 && name_checks == 1);  // Neither icon nor name confirms: recover elsewhere.
  reset(); frames[0][4] = 12; frames[1][3] = 12; frames[2][0] = 12; name_ok = true;
  CHECK(row_by_picture(&a) == 1 && moves == 2 && name_checks == 1);  // Dropped movement: recompute and read name.
  reset(); fail_capture = 1;
  CHECK(row_by_picture(&a) == -1 && moves == 0);
  reset();
  CHECK(row_by_picture(&a) == 0 && moves == 2 && name_checks == 0);  // Not visible after reanchoring: name fallback.
  reset(); frames[1][3] = 12; frames[2][0] = 12; name_ok = true;
  CHECK(row_by_picture(&a) == 1 && moves == 3 && captures == 3 && name_checks == 1);  // Reanchor then read name.

  setenv("RP_COVERS", "", 1);
  setenv("RP_ROW_ALT_COVER", altpath, 1);
  reset(); alt_slot = 0; alt_signature = 1; name_ok = true;
  CHECK(row_by_picture(&a) == 1 && captures == 1 && moves == 0 && name_checks == 1 &&
        youtube_row_match_signature == 1);
  reset(); alt_slot = 0; alt_signature = 2; name_ok = false;
  CHECK(row_by_picture(&a) == 0 && media_row_candidate_seen &&
        youtube_row_match_signature == 0 && name_checks == 1);
  reset(); alt_slot = 0; alt_signature = 2; name_ok = true;
  CHECK(row_by_picture(&a) == 1 && youtube_row_match_signature == 2);
  reset(); alt_slot = -2;
  CHECK(row_by_picture(&a) == 0 && captures == 1 && moves == 0 && name_checks == 0);
  reset(); alt_sequence[0] = 3; alt_sequence[1] = -2; alt_sequence_len = 2; name_ok = true;
  CHECK(row_by_picture(&a) == 0 && captures == 2 && moves == 1 && name_checks == 0);
  reset(); alt_sequence[0] = 3; alt_sequence[1] = -1; alt_sequence_len = 2; name_ok = true;
  CHECK(row_by_picture(&a) == 0 && captures == 2 && moves == 1 && name_checks == 0);
  reset(); alt_sequence[0] = 3; alt_sequence[1] = 2; alt_sequence[2] = -1;
  alt_sequence_len = 3; name_ok = true;
  CHECK(row_by_picture(&a) == 0 && captures == 3 && moves == 2 && name_checks == 0);
  reset(); alt_slot = 0; name_ok = true; a.category = RP_CAT_GAME;
  CHECK(row_by_picture(&a) == 0 && captures == 0);
  a.category = RP_CAT_MEDIA;
  setenv("RP_COVERS", folder, 1);
  reset(); frames[0][2] = 12; name_ok = true;  // OCR confirms the selected tile after image navigation loses its signature.
  CHECK(row_by_picture(&a) == 1 && youtube_row_match_signature == -1);
  setenv("RP_COVERS", folder, 1);
  setenv("RP_ROW_ALT_COVER", "", 1);

  remove(altpath);
  remove(path);
  rmdir(folder);
  printf("home row recovery and signature identification: %d failed assertions\n", failed);
  return failed ? 1 : 0;
}
