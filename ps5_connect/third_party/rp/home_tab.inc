// The PS5 tab visible at the top left. 0 means OCR did not identify exactly one category.
static void home_category_scores(const char *text, double *game, double *media) {
  static const char *const game_names[] = {"Juegos", "Games", "Spiele", "Jeux", "Giochi"};
  static const char *const media_names[] = {"Multimedia", "Media", "Medien"};
  *game = *media = 0;
  for (size_t i = 0; i < sizeof(game_names) / sizeof(game_names[0]); i++) {
    double score = title_score(game_names[i], text);
    if (score > *game) *game = score;
  }
  for (size_t i = 0; i < sizeof(media_names) / sizeof(media_names[0]); i++) {
    double score = title_score(media_names[i], text);
    if (score > *media) *media = score;
  }
}

static int home_category_from_text(const char *text) {
  double game, media;
  home_category_scores(text, &game, &media);
  if (game >= MATCH_MIN && media < MATCH_MIN) return RP_CAT_GAME;
  if (media >= MATCH_MIN && game < MATCH_MIN) return RP_CAT_MEDIA;
  if (game >= MATCH_MIN && game > media + 0.05) return RP_CAT_GAME;
  if (media >= MATCH_MIN && media > game + 0.05) return RP_CAT_MEDIA;
  return 0;
}

// Both PS5 tabs remain visible. The active label is rendered brighter; OCR alone cannot tell which one is selected.
static double home_tab_focus_score(const Image *im, int x1, int x2) {
  if (!im || !im->rgb || im->w < 560 || im->h < 90) return 0;
  double total = 0;
  int pixels = 0;
  for (int y = 28; y < 90; y++) {
    for (int x = x1; x < x2; x++) {
      const unsigned char *p = im->rgb + ((size_t)y * im->w + x) * 3;
      int r = p[0], g = p[1], b = p[2];
      int high = r > g ? (r > b ? r : b) : (g > b ? g : b);
      int low = r < g ? (r < b ? r : b) : (g < b ? g : b);
      int luminance = (299 * r + 587 * g + 114 * b) / 1000;
      // Ignore the dark background and strongly colored art; score the neutral tab lettering.
      if (luminance < 90 || high - low > 90) continue;
      total += luminance;
      pixels++;
    }
  }
  return pixels < 12 ? 0 : total / pixels;
}

static int home_category_from_labels(const char *game_text, const char *media_text,
                                     double game_focus, double media_focus) {
  double game, game_media, media_game, media;
  home_category_scores(game_text, &game, &game_media);
  home_category_scores(media_text, &media_game, &media);
  if (game < MATCH_MIN || media < MATCH_MIN) return 0;
  if (game_focus >= media_focus + 24.0) return RP_CAT_GAME;
  if (media_focus >= game_focus + 24.0) return RP_CAT_MEDIA;
  return 0;
}

static bool home_in_view(void) {
  Image im;
  if (nav_capture(&im)) return false;
  char *text = ocr_ref(&im, 60, 28, 560, 100);
  double game, media;
  home_category_scores(text, &game, &media);
  bool found = game >= MATCH_MIN || media >= MATCH_MIN;
  say("inicio: «%s»%s", text ? text : "", found ? "" : " (no es el inicio)");
  free(text);
  frame_free(&im);
  return found;
}

static int home_category_in_view(void) {
  Image im;
  if (nav_capture(&im)) return 0;
  char *game_text = ocr_ref(&im, 60, 28, 300, 100);
  char *media_text = ocr_ref(&im, 300, 28, 560, 100);
  double game_focus = home_tab_focus_score(&im, 60, 300);
  double media_focus = home_tab_focus_score(&im, 300, 560);
  int category = home_category_from_labels(game_text, media_text, game_focus, media_focus);
  say("pestañas del inicio: «%s» brillo %.0f / «%s» brillo %.0f (%s)",
      game_text ? game_text : "", game_focus, media_text ? media_text : "", media_focus,
      category == RP_CAT_GAME ? "Juegos" : category == RP_CAT_MEDIA ? "Multimedia" : "indeterminada");
  free(game_text);
  free(media_text);
  frame_free(&im);
  return category;
}

static int go_home_then(uint32_t early_tab);

// First make the home screen visible, then confirm its selected tab before searching or pressing ✕.
static int home_and_tab(int category) {
  if (category != RP_CAT_GAME && category != RP_CAT_MEDIA) return -1;
  const bool media = category == RP_CAT_MEDIA;
  const uint32_t button = media ? RP_R1 : RP_L1;
  if (go_home_then(button)) return -1;
  for (int attempt = 0; attempt < 3 && !S.quit && !interrupted; attempt++) {
    int current = home_category_in_view();
    if (current == category) {
      ESTOY("en el inicio, pestaña %s confirmada", media ? "Multimedia" : "Juegos");
      return 0;
    }
    PLAN("la pestaña %s aún no está confirmada; %s y vuelvo a leerla", media ? "Multimedia" : "Juegos",
         media ? "R1" : "L1");
    tap((int)button, 1);
    sleep_ms(250);
  }
  if (!S.quit && !interrupted && home_category_in_view() == category) return 0;
  fprintf(stderr, "rp: no pude confirmar la pestaña %s del inicio\n", media ? "Multimedia" : "Juegos");
  return -1;
}
