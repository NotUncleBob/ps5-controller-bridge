// Exercise the production home tab selection with a simulated PS5 that starts in Games.
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>
#include "parse.h"

#define MATCH_MIN 0.80
#define TEST_W 560
#define TEST_H 100
#define PLAN(...) ((void)0)
#define ESTOY(...) ((void)0)
#define say(...) ((void)0)
typedef struct { int w, h; unsigned char *rgb; } Image;
static unsigned char test_rgb[TEST_W * TEST_H * 3];
static int current_category, starting_category, dropped_presses, fail_capture;
static bool drop_early_tab, ambiguous_highlight;
static uint32_t early_tab_seen;
static int home_calls, taps;
static struct { bool quit; } S;
static bool interrupted;

static double title_score(const char *title, const char *text) {
  if (!title || !text) return 0;
  for (const char *p = text; *p; p++) {
    size_t i = 0;
    while (title[i] && p[i] && tolower((unsigned char)title[i]) == tolower((unsigned char)p[i])) i++;
    if (!title[i]) return 1;
  }
  return 0;
}
static void paint_label(int x1, int x2, unsigned char level) {
  for (int y = 42; y < 62; y++) {
    for (int x = x1; x < x2; x++) {
      if ((x / 5 + y / 4) % 3 == 0) continue;
      size_t at = ((size_t)y * TEST_W + x) * 3;
      test_rgb[at] = test_rgb[at + 1] = test_rgb[at + 2] = level;
    }
  }
}
static int nav_capture(Image *im) {
  memset(test_rgb, 0, sizeof(test_rgb));
  unsigned char game = ambiguous_highlight ? 180 : current_category == RP_CAT_GAME ? 240 : 145;
  unsigned char media = ambiguous_highlight ? 180 : current_category == RP_CAT_MEDIA ? 240 : 145;
  paint_label(90, 220, game);
  paint_label(330, 500, media);
  im->w = TEST_W;
  im->h = TEST_H;
  im->rgb = test_rgb;
  return fail_capture ? -1 : 0;
}
static char *ocr_ref(const Image *im, int x1, int y1, int x2, int y2) {
  const char *text = x1 >= 300 ? "Multimedia" : x2 <= 300 ? "Juegos" : "Juegos Multimedia";
  char *copy = malloc(strlen(text) + 1);
  if (copy) strcpy(copy, text);
  return copy;
}
static void frame_free(Image *im) {}
static void sleep_ms(int ms) {}
static void activate(uint32_t button) {
  if (button == RP_R1 && current_category == RP_CAT_GAME) current_category = RP_CAT_MEDIA;
  else if (button == RP_L1 && current_category == RP_CAT_MEDIA) current_category = RP_CAT_GAME;
}
static void tap(int button, int count) {
  taps += count;
  for (int i = 0; i < count; i++) {
    if (dropped_presses) { dropped_presses--; continue; }
    activate((uint32_t)button);
  }
}
static int go_home_then(uint32_t early_tab);

#include "../home_tab.inc"

static int go_home_then(uint32_t early_tab) {
  home_calls++;
  early_tab_seen = early_tab;
  current_category = starting_category;  // PS returns to home with its prior tab selected.
  if (early_tab && !drop_early_tab) activate(early_tab);
  return 0;
}

static int failed;
#define CHECK(c) do { if (!(c)) { fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #c); failed++; } } while (0)
static void reset(int start) {
  current_category = starting_category = start;
  dropped_presses = fail_capture = 0;
  drop_early_tab = false;
  ambiguous_highlight = false;
  early_tab_seen = 0;
  home_calls = taps = 0;
  S.quit = interrupted = false;
}

int main(void) {
  CHECK(home_category_from_text("Juegos") == RP_CAT_GAME);
  CHECK(home_category_from_text("Multimedia") == RP_CAT_MEDIA);
  CHECK(home_category_from_text("Games") == RP_CAT_GAME);
  CHECK(home_category_from_text("Media") == RP_CAT_MEDIA);
  CHECK(home_category_from_text("Juegos Multimedia") == 0);
  CHECK(home_category_from_labels("Juegos", "Multimedia", 240, 145) == RP_CAT_GAME);
  CHECK(home_category_from_labels("Juegos", "Multimedia", 145, 240) == RP_CAT_MEDIA);
  CHECK(home_category_from_labels("Juegos", "Multimedia", 180, 180) == 0);
  reset(RP_CAT_GAME);  // The console normally starts on Games; the fast R1 press lands.
  CHECK(home_and_tab(RP_CAT_MEDIA) == 0 && current_category == RP_CAT_MEDIA &&
        early_tab_seen == RP_R1 && home_calls == 1);
  reset(RP_CAT_GAME); drop_early_tab = true;  // The fast R1 was lost; home_and_tab sends and verifies another.
  CHECK(home_and_tab(RP_CAT_MEDIA) == 0 && current_category == RP_CAT_MEDIA &&
        early_tab_seen == RP_R1 && taps == 1);
  reset(RP_CAT_MEDIA);
  CHECK(home_and_tab(RP_CAT_GAME) == 0 && current_category == RP_CAT_GAME && early_tab_seen == RP_L1);
  reset(RP_CAT_GAME); drop_early_tab = true; dropped_presses = 3;  // No early or corrective press switches to Media.
  CHECK(home_and_tab(RP_CAT_MEDIA) == -1 && current_category == RP_CAT_GAME && taps == 3);
  reset(RP_CAT_GAME); ambiguous_highlight = true;
  CHECK(home_and_tab(RP_CAT_MEDIA) == -1);  // Both labels are visible, but focus is indeterminate.
  reset(RP_CAT_GAME); fail_capture = 1;
  CHECK(home_and_tab(RP_CAT_MEDIA) == -1);  // Unknown view never counts as the requested tab.
  printf("home tab selection from Games and transition recovery: %d failed\n", failed);
  return failed ? 1 : 0;
}
