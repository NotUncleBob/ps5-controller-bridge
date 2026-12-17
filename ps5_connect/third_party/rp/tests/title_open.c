// The production opening state machine, with simulated UI responses. No console, credentials or network.
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "parse.h"
#ifdef _WIN32
#define setenv(k,v,o) _putenv_s(k,v)
#endif

#define TEST_TAB_W 560
#define TEST_TAB_H 100
#define MATCH_MIN 0.80
typedef struct { int w, h; unsigned char *rgb; } Image;
static unsigned char test_tab_rgb[TEST_TAB_W * TEST_TAB_H * 3];
static struct { bool quit; } S;
static bool interrupted;
static int row_result, row_name_result, hint_result, search_result, reference, fail_home;
static int homes, hints, searches, crosses, row_reference, row_names;
static int active_category, categories[4], category_count;
static int current_category, starting_category, dropped_tab_presses;
static bool drop_early_tab;
static int media_row_result, game_row_result, media_row_name_result, game_row_name_result;
static int media_search_result, game_search_result;
static int youtube_row_match_signature, youtube_library_match_signature;
static bool media_row_candidate_seen, media_row_candidate;
static char trace_log[4096];
static void test_trace_event(const char *stage, const char *reason, unsigned count) {
  char line[160];
  snprintf(line, sizeof(line), "PS5_CONNECT_TRACE stage=%s reason=%s count=%u\n", stage, reason, count);
  strncat(trace_log, line, sizeof(trace_log) - strlen(trace_log) - 1);
}
#define RP_TRACE_EVENT(stage, reason, count) test_trace_event(stage, reason, count)
static void rp_clear_rejection_capture(void) {}
static void rp_remember_rejection_capture(const Image *im) { (void)im; }
static void rp_remember_rejected_candidate(const Image *im) { (void)im; }
static void rp_remember_exact_target(const Image *im) { (void)im; }
#define PLAN(...) ((void)0)
#define ESTOY(...) ((void)0)
#define say(...) ((void)0)
static int row_place_by_name(const char *d, const char *c, const char *t) { return reference; }
static void paint_test_tab(int x1, int x2, unsigned char level) {
  for (int y = 42; y < 62; y++) {
    for (int x = x1; x < x2; x++) {
      if ((x / 5 + y / 4) % 3 == 0) continue;
      size_t at = ((size_t)y * TEST_TAB_W + x) * 3;
      test_tab_rgb[at] = test_tab_rgb[at + 1] = test_tab_rgb[at + 2] = level;
    }
  }
}
static int nav_capture(Image *im) {
  memset(test_tab_rgb, 0, sizeof(test_tab_rgb));
  paint_test_tab(90, 220, current_category == RP_CAT_GAME ? 240 : 145);
  paint_test_tab(330, 500, current_category == RP_CAT_MEDIA ? 240 : 145);
  im->w = TEST_TAB_W;
  im->h = TEST_TAB_H;
  im->rgb = test_tab_rgb;
  return 0;
}
static char *ocr_ref(const Image *im, int x1, int y1, int x2, int y2) {
  const char *text = x1 < 300 && x2 > 300 ? "Juegos Multimedia" : x2 <= 300 ? "Juegos" : "Multimedia";
  char *copy = malloc(strlen(text) + 1);
  if (copy) strcpy(copy, text);
  return copy;
}
static double title_score(const char *title, const char *text) {
  if (!title || !text) return 0;
  for (const char *p = text; *p; p++) {
    size_t i = 0;
    while (title[i] && p[i] && title[i] == p[i]) i++;
    if (!title[i]) return 1;
  }
  return 0;
}
static int go_home_then(uint32_t early_tab);
static void activate_category(uint32_t button) {
  if (button == RP_R1 && current_category == RP_CAT_GAME) current_category = RP_CAT_MEDIA;
  else if (button == RP_L1 && current_category == RP_CAT_MEDIA) current_category = RP_CAT_GAME;
  active_category = current_category;
}
static int row_by_picture(const Action *a) {
  row_reference = a->index;
  media_row_candidate_seen = active_category == RP_CAT_MEDIA && media_row_candidate;
  int specific = active_category == RP_CAT_MEDIA ? media_row_result : game_row_result;
  return specific == -2 ? row_result : specific;
}
static int find_on_row(const Action *a) {
  row_names++;
  int specific = active_category == RP_CAT_MEDIA ? media_row_name_result : game_row_name_result;
  return specific == -2 ? row_name_result : specific;
}
static int goto_library_place(const Action *a, bool *confirmed_by_index) {
  (void)a;
  hints++;
  if (confirmed_by_index) *confirmed_by_index = hint_result == RP_SEARCH_CONFIRMED;
  return hint_result;
}
static int find_in_library(const Action *a) {
  searches++;
  int specific = active_category == RP_CAT_MEDIA ? media_search_result : game_search_result;
  return specific == -2 ? search_result : specific;
}
static double home_name_deadline(int category, const char *name) { (void)category; (void)name; return 0; }
static int home_name_capture(Image *im, int category, const char *name, double deadline) {
  (void)category; (void)name; (void)deadline; return nav_capture(im);
}
static bool home_name_is(Image *im, const char *name, int category, uint64_t baseline, bool moved, double deadline,
                         char *seen, size_t n) {
  (void)im; (void)name; (void)category; (void)baseline; (void)moved; (void)deadline; (void)seen; (void)n;
  return true;
}
static void frame_free(Image *im) {}
static bool find_focus(const Image *im, int *c, int *t) { return false; }
static void tap(int button, int count) {
  if (button == RP_CROSS) crosses += count;
  else for (int i = 0; i < count; i++) {
    if (dropped_tab_presses) { dropped_tab_presses--; continue; }
    activate_category((uint32_t)button);
  }
}
static void sleep_ms(int ms) {}

#include "../home_tab.inc"
#include "../youtube_status.inc"
#include "../title_open.inc"

static int go_home_then(uint32_t early_tab) {
  homes++;
  if (category_count < 4) categories[category_count++] = early_tab == RP_R1 ? RP_CAT_MEDIA : RP_CAT_GAME;
  current_category = starting_category;
  active_category = current_category;
  if (early_tab && !drop_early_tab) activate_category(early_tab);
  return homes == fail_home ? -1 : 0;
}

static int failed;
#define CHECK(c) do { if (!(c)) { fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #c); failed++; } } while (0)
static void reset(void) {
  memset(trace_log, 0, sizeof(trace_log));
  S.quit = interrupted = false;
  homes = hints = searches = crosses = row_reference = fail_home = row_names = 0;
  active_category = category_count = 0;
  current_category = starting_category = RP_CAT_GAME;
  dropped_tab_presses = 0;
  drop_early_tab = false;
  media_row_result = game_row_result = media_row_name_result = game_row_name_result = -2;
  media_search_result = game_search_result = -2;
  youtube_row_match_signature = youtube_library_match_signature = 0;
  media_row_candidate_seen = media_row_candidate = false;
  row_result = row_name_result = hint_result = 0;
  search_result = 1;
  reference = 12;
}

int main(void) {
  Action a = {.category = RP_CAT_MEDIA, .index = 12, .open = 1};
  strcpy(a.title, "YouTube");
  setenv("RP_COVERS", "fake-catalog", 1);

  CHECK(indexed_picture_is_confirmed(1, true));
  CHECK(!indexed_picture_is_confirmed(1, false));
  CHECK(!indexed_picture_is_confirmed(0, true));
  CHECK(!indexed_picture_is_confirmed(-1, true));

  CHECK(youtube_candidate_unconfirmed(RP_CAT_MEDIA, "YouTube", 1, false, RP_SEARCH_ABSENT));
  CHECK(youtube_candidate_unconfirmed(RP_CAT_MEDIA, "YouTube", 0, true, RP_SEARCH_ABSENT));
  CHECK(!youtube_candidate_unconfirmed(RP_CAT_MEDIA, "YouTube", 1, false, RP_SEARCH_CONFIRMED));
  CHECK(!youtube_candidate_unconfirmed(RP_CAT_GAME, "YouTube", 1, false, RP_SEARCH_ABSENT));
  CHECK(!youtube_candidate_unconfirmed(RP_CAT_MEDIA, "Netflix", 1, false, RP_SEARCH_ABSENT));

  char trace[96];
  format_youtube_match(1, 1, true, trace, sizeof(trace));
  CHECK(!strcmp(trace, "PS5_CONNECT_MATCH route=fila signature=alt1"));
  format_youtube_match(2, 2, true, trace, sizeof(trace));
  CHECK(!strcmp(trace, "PS5_CONNECT_MATCH route=biblioteca signature=alt2"));
  format_youtube_match(1, 0, true, trace, sizeof(trace));
  CHECK(!strcmp(trace, "PS5_CONNECT_MATCH route=fila signature=scan"));
  format_youtube_match(2, -1, false, trace, sizeof(trace));
  CHECK(!strcmp(trace, "PS5_CONNECT_MATCH route=biblioteca signature=ocr"));

  reset(); row_result = 1;
  CHECK(goto_title(&a) == 0 && hints == 0 && searches == 0 && crosses == 1);
  CHECK(strstr(trace_log, "stage=selection_row reason=confirmed_art count=1") != NULL);
  CHECK(strstr(trace_log, "stage=open_row reason=tap_requested count=1") != NULL);
  CHECK(strstr(trace_log, "stage=open_row reason=tap_returned count=1") != NULL);
  CHECK(strstr(trace_log, "stage=open_row reason=launch_unverified count=0") != NULL);
  reset(); hint_result = 1;
  CHECK(goto_title(&a) == 0 && homes == 1 && searches == 0 && crosses == 2);
  CHECK(strstr(trace_log, "stage=selection_library reason=confirmed_index count=1") != NULL);
  reset();  // New app inserted: the old position contains another app. Search recovers in the same request.
  CHECK(goto_title(&a) == 0 && homes == 2 && hints == 1 && searches == 1 && crosses == 2);
  reset(); hint_result = 0; search_result = 1;  // Installed app moved: stale slot fails, live library search finds it.
  CHECK(goto_title(&a) == 0 && hints == 1 && searches == 1 && crosses == 2);
  reset(); hint_result = -1;  // Failed confirmation also gets one recovery attempt.
  CHECK(goto_title(&a) == 0 && searches == 1 && crosses == 2);
  CHECK(strstr(trace_log, "stage=selection_library reason=confirmed count=1") != NULL);
  CHECK(strstr(trace_log, "stage=selection_library reason=confirmed_index") == NULL);
  reset(); search_result = 0;  // Removed target: never launch the app that occupies its old position.
  CHECK(goto_title(&a) == -1 && searches == 1 && crosses == 0);
  reset(); hint_result = 0; search_result = 0;  // Stale index now points at another app; exact search refuses it.
  CHECK(goto_title(&a) == -1 && hints == 1 && searches == 1 && crosses == 0);
  reset(); search_result = -1;  // Ambiguous images/OCR: no blind launch or retry loop.
  CHECK(goto_title(&a) == -1 && searches == 1 && crosses == 0);
  reset(); fail_home = 2;
  CHECK(goto_title(&a) == -1 && searches == 0 && crosses == 0);
  reset(); interrupted = true;
  CHECK(goto_title(&a) == -1 && searches == 0 && crosses == 0);
  reset(); reference = 15;  // A stale HA button still identifies its requested title by name.
  CHECK(goto_title(&a) == 0 && row_reference == 15 && searches == 1);
  reset(); reference = 0;  // No unambiguous reference: use the existing exact-name search.
  CHECK(goto_title(&a) == 0 && hints == 0 && searches == 1);
  reset(); a.open = 0;
  CHECK(goto_title(&a) == 0 && searches == 1 && crosses == 0);
  reset(); a.open = 1; row_name_result = 1;  // Image misses, index exists: still find YouTube on the home row.
  CHECK(goto_title(&a) == 0 && row_names == 1 && hints == 0 && searches == 0 && crosses == 1);
  reset(); row_name_result = -1;  // Row search failed: do not launch blindly.
  CHECK(goto_title(&a) == -1 && row_names == 1 && hints == 0 && crosses == 0);
  CHECK(strstr(trace_log, "stage=title_search reason=row_unavailable count=0") != NULL);
  CHECK(strstr(trace_log, "stage=open_row reason=tap_requested") == NULL);
  reset(); row_result = 0; row_name_result = 0; search_result = 0;  // Ambiguous artwork is not enough to open.
  CHECK(goto_title(&a) == -1 && row_names == 1 && searches == 1 && crosses == 0);
  reset(); a.category = RP_CAT_AUTO; a.index = 0; // An application checks Multimedia first, using R1, then Games only if absent.
  reference = 0;
  media_row_result = 1;
  CHECK(goto_title(&a) == 0 && homes == 1 && categories[0] == RP_CAT_MEDIA && searches == 0 && crosses == 1);
  reset(); media_row_result = 0; media_row_name_result = 0; media_search_result = 0;
  reference = 0;
  game_row_result = 0; game_row_name_result = 1; a.category = RP_CAT_AUTO; a.index = 0;
  CHECK(goto_title(&a) == 0 && homes == 2 && categories[0] == RP_CAT_MEDIA &&
        categories[1] == RP_CAT_GAME && searches == 1 && crosses == 1);
  reset(); a.category = RP_CAT_AUTO; a.index = 0; row_result = 0; search_result = 1;
  reference = 0;
  media_row_result = 0; media_row_name_result = RP_SEARCH_UNCONFIRMED; media_search_result = RP_SEARCH_ABSENT;
  CHECK(goto_title(&a) == -1 && homes == 1 && categories[0] == RP_CAT_MEDIA &&
        searches == 1 && crosses == 0);
  reset(); a.category = RP_CAT_AUTO; a.index = 0; row_result = 0; search_result = 1;
  reference = 0;
  media_row_result = 0; media_row_name_result = RP_SEARCH_ABSENT; media_search_result = RP_SEARCH_UNCONFIRMED;
  CHECK(goto_title(&a) == -1 && homes == 1 && categories[0] == RP_CAT_MEDIA &&
        searches == 1 && crosses == 0);
  reset(); a.category = RP_CAT_AUTO; a.index = 0; reference = 0;
  media_row_result = 0; media_row_name_result = RP_SEARCH_ABSENT;
  media_search_result = RP_SEARCH_ABSENT; media_row_candidate = true;
  game_row_name_result = RP_SEARCH_CONFIRMED;
  CHECK(goto_title(&a) == -1 && homes == 1 && categories[0] == RP_CAT_MEDIA &&
        searches == 1 && crosses == 0);
  reset(); a.category = RP_CAT_AUTO; a.index = 12; reference = 12;
  hint_result = RP_SEARCH_UNCONFIRMED; media_search_result = RP_SEARCH_ABSENT;
  game_row_name_result = RP_SEARCH_CONFIRMED;
  CHECK(goto_title(&a) == -1 && homes == 2 && categories[0] == RP_CAT_MEDIA &&
        categories[1] == RP_CAT_MEDIA &&
        hints == 1 && searches == 1 && crosses == 0);
  printf("title opening recovery and match traces: %d failed assertions\n", failed);
  return failed ? 1 : 0;
}
