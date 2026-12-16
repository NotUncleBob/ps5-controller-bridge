// The production opening state machine, with simulated UI responses. No console, credentials or network.
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "parse.h"
#ifdef _WIN32
#define setenv(k,v,o) _putenv_s(k,v)
#endif

typedef struct { int unused; } Image;
static struct { bool quit; } S;
static bool interrupted;
static int row_result, row_name_result, hint_result, search_result, reference, fail_home;
static int homes, hints, searches, crosses, row_reference, row_names;
static int active_category, categories[4], category_count;
static int media_row_result, game_row_result, media_row_name_result, game_row_name_result;
static int media_search_result, game_search_result;
#define PLAN(...) ((void)0)
#define ESTOY(...) ((void)0)
#define say(...) ((void)0)
static int row_place_by_name(const char *d, const char *c, const char *t) { return reference; }
static int home_and_tab(int c) {
  active_category = c;
  if (category_count < 4) categories[category_count++] = c;
  return ++homes == fail_home ? -1 : 0;
}
static int row_by_picture(const Action *a) {
  row_reference = a->index;
  int specific = active_category == RP_CAT_MEDIA ? media_row_result : game_row_result;
  return specific == -2 ? row_result : specific;
}
static int find_on_row(const Action *a) {
  row_names++;
  int specific = active_category == RP_CAT_MEDIA ? media_row_name_result : game_row_name_result;
  return specific == -2 ? row_name_result : specific;
}
static int goto_library_place(const Action *a) { hints++; return hint_result; }
static int find_in_library(const Action *a) {
  searches++;
  int specific = active_category == RP_CAT_MEDIA ? media_search_result : game_search_result;
  return specific == -2 ? search_result : specific;
}
static int nav_capture(Image *im) { return 0; }
static bool home_name_is(const Image *im, const char *name, char *seen, size_t n) { return true; }
static void frame_free(Image *im) {}
static bool find_focus(const Image *im, int *c, int *t) { return false; }
static void tap(int button, int count) { if (button == RP_CROSS) crosses += count; }
static void sleep_ms(int ms) {}

#include "../title_open.inc"

static int failed;
#define CHECK(c) do { if (!(c)) { fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #c); failed++; } } while (0)
static void reset(void) {
  S.quit = interrupted = false;
  homes = hints = searches = crosses = row_reference = fail_home = row_names = 0;
  active_category = category_count = 0;
  media_row_result = game_row_result = media_row_name_result = game_row_name_result = -2;
  media_search_result = game_search_result = -2;
  row_result = row_name_result = hint_result = 0;
  search_result = 1;
  reference = 12;
}

int main(void) {
  Action a = {.category = RP_CAT_MEDIA, .index = 12, .open = 1};
  strcpy(a.title, "YouTube");
  setenv("RP_COVERS", "fake-catalog", 1);

  reset(); row_result = 1;
  CHECK(goto_title(&a) == 0 && hints == 0 && searches == 0 && crosses == 1);
  reset(); hint_result = 1;
  CHECK(goto_title(&a) == 0 && homes == 1 && searches == 0 && crosses == 2);
  reset();  // New app inserted: the old position contains another app. Search recovers in the same request.
  CHECK(goto_title(&a) == 0 && homes == 2 && hints == 1 && searches == 1 && crosses == 2);
  reset(); hint_result = -1;  // Failed confirmation also gets one recovery attempt.
  CHECK(goto_title(&a) == 0 && searches == 1 && crosses == 2);
  reset(); search_result = 0;  // Removed target: never launch the app that occupies its old position.
  CHECK(goto_title(&a) == -1 && searches == 1 && crosses == 0);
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
  printf("title opening recovery: 16 scenarios, %d failed\n", failed);
  return failed ? 1 : 0;
}
