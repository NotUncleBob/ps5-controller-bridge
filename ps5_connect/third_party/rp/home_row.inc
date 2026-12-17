// Home-row selection; shared by nav.inc and the offline UI tests.
static int row_unique_place(const int who[ROW_SLOTS], int place) {
  int at = -1;
  for (int k = 0; k < ROW_SLOTS; k++) {
    if (who[k] != place) continue;
    if (at >= 0) return -2;  // both known artwork variants are visible; let exact-name search disambiguate
    at = k;
  }
  return at;
}

static bool row_is_youtube(const char *title) {
  static const char want[] = "youtube";
  if (!title || strlen(title) != sizeof(want) - 1) return false;
  for (size_t i = 0; i < sizeof(want) - 1; i++) {
    char c = title[i];
    if (c >= 'A' && c <= 'Z') c = (char)(c + ('a' - 'A'));
    if (c != want[i]) return false;
  }
  return true;
}

static bool row_confirm_name(const Action *a, uint64_t baseline, bool moved) {
  return confirm_name_context(a->title, 1, 0, false, a->category, baseline, moved,
                              home_name_deadline(a->category, a->title));
}

static int row_by_alternate_picture(const Action *a, const char *cover) {
  youtube_row_match_signature = 0;
  media_row_candidate_seen = false;
  if (a->category != RP_CAT_MEDIA || !row_is_youtube(a->title) || !cover || !*cover) return 0;
  PLAN("sin escaneo previo: buscar la carátula alternativa de «%s» y confirmar su nombre exacto", a->title);
  Image im;
  int at = -1;
  int signature = 0;
  uint64_t baseline = 0;
  bool moved = false;
  for (int view = 0; view < 2; view++) {
    if (row_capture(&im)) return -1;
    rp_remember_rejection_capture(&im);
    at = row_identify_alternate(&im, cover, &signature);
    if (at >= 0 || at == -2) rp_remember_rejected_candidate(&im);
    if (at >= 0 || at == -2) break;
    frame_free(&im);
    if (S.quit || interrupted) return -1;
    if (view == 0) {
      PLAN("la carátula no está visible: volver al principio de Multimedia y volver a buscarla");
      tap(RP_DPAD_LEFT, ROW_MOVES);
      sleep_ms(400);
      if (home_name_uses_stability(a->category, a->title)) {
        Image before;
        double deadline = home_name_deadline(a->category, a->title);
        if (nav_capture_fresh(&before, deadline)) return -1;
        baseline = home_name_roi_hash(&before);
        frame_free(&before);
      }
      moved = true;
      tap(RP_DPAD_RIGHT, 1);
      sleep_ms(600);
    }
  }
  if (at == -2) {
    frame_free(&im);
    PLAN("la carátula alternativa aparece en más de un mosaico: seguir por el nombre exacto");
    media_row_candidate_seen = true;
    return 0;
  }
  if (at < 0) return 0;
  media_row_candidate_seen = true;
  for (int move = 0; move < 3 && !S.quit && !interrupted; move++) {
    if (at == 0) {
      frame_free(&im);
      if (row_confirm_name(a, baseline, moved)) {
        youtube_row_match_signature = signature;
        media_row_candidate_seen = false;
        return 1;
      }
      return home_name_unavailable ? -1 : 0;
    }
    int moves = at == 1 ? -1 : at - 1;
    PLAN("la carátula alternativa de «%s» está a %d lugar(es); moverme y verificarla", a->title, abs(moves));
    baseline = home_name_roi_hash(&im);
    moved = true;
    frame_free(&im);
    tap(moves < 0 ? RP_DPAD_LEFT : RP_DPAD_RIGHT, abs(moves));
    sleep_ms(500);
    if (row_capture(&im)) return -1;
    rp_remember_rejection_capture(&im);
    at = row_identify_alternate(&im, cover, &signature);
    if (at >= 0 || at == -2) rp_remember_rejected_candidate(&im);
    if (at == -2 || at < 0) { frame_free(&im); break; }
  }
  // After moving, only the same unique artwork at the selected tile plus the repeated exact label can confirm it.
  if (at == 0) {
    frame_free(&im);
    if (row_confirm_name(a, baseline, moved)) {
      youtube_row_match_signature = signature;
      media_row_candidate_seen = false;
      return 1;
    }
  }
  if (at >= 0 && im.rgb) frame_free(&im);
  return home_name_unavailable ? -1 : 0;
}

static int row_by_picture(const Action *a) {
  youtube_row_match_signature = 0;
  media_row_candidate_seen = false;
  const char *dir = getenv("RP_COVERS"), *cat = a->category == RP_CAT_GAME ? "game" : "media";
  const char *alt = getenv("RP_ROW_ALT_COVER");
  if (!dir || !*dir) return row_by_alternate_picture(a, alt);
  int place = a->index ? a->index : row_place_by_name(dir, cat, a->title);
  if (place <= 0) return row_by_alternate_picture(a, alt);
  char path[700];
  snprintf(path, sizeof(path), "%s/%s-%03d.png", dir, cat, place);
  FILE *f = fopen(path, "rb");
  if (!f) return row_by_alternate_picture(a, alt);
  fclose(f);
  PLAN("buscar «%s» (lugar %d del escaneo) en la fila por imagen: una captura y todos los mosaicos a la vez", a->title,
       place);
  Image im;
  int who[ROW_SLOTS];
  double d[ROW_SLOTS];
  int at = -1;
  uint64_t baseline = 0;
  bool moved = false;
  for (int view = 0; view < 2; view++) {
    if (row_capture(&im)) return -1;
    rp_remember_rejection_capture(&im);
    double t0 = elapsed();
    row_identify(&im, dir, cat, who, d, place);
    say("fila por imagen: %.0f ms", (elapsed() - t0) * 1000);
    row_say(who, d);
    at = row_unique_place(who, place);
    if (at >= 0 || at == -2) rp_remember_rejected_candidate(&im);
    if (at == -2) {
      frame_free(&im);
      PLAN("veo más de una versión del icono de «%s»: sigo por el nombre exacto", a->title);
      media_row_candidate_seen = true;
      return 0;
    }
    if (at >= 0) break;
    baseline = home_name_roi_hash(&im);
    frame_free(&im);
    if (S.quit || interrupted) return -1;
    if (view == 0) {
      // Home remembers its selected title: a new app may leave the target offscreen to the left. Look from the
      // beginning once before concluding that it is absent. No reliance on the old row position or neighbors.
      PLAN("«%s» no está en la parte visible: volver al principio de la fila y buscar por imagen otra vez", a->title);
      tap(RP_DPAD_LEFT, ROW_MOVES);
      sleep_ms(400);
      if (home_name_uses_stability(a->category, a->title)) {
        Image before;
        double deadline = home_name_deadline(a->category, a->title);
        if (nav_capture_fresh(&before, deadline)) return -1;
        baseline = home_name_roi_hash(&before);
        frame_free(&before);
      }
      moved = true;
      tap(RP_DPAD_RIGHT, 1);
      sleep_ms(600);
    }
  }
  if (at < 0) {
    PLAN("no veo «%s» en la fila por imagen: sigo como antes", a->title);
    return 0;
  }
  if (at == 0) {
    if (a->category == RP_CAT_MEDIA) {
      media_row_candidate_seen = true;
      PLAN("el icono coincide en la fila; confirmar también el nombre visible para evitar usar una posición guardada vieja");
      frame_free(&im);
      if (!row_confirm_name(a, baseline, moved)) return home_name_unavailable ? -1 : 0;
      media_row_candidate_seen = false;
    } else {
      frame_free(&im);
    }
    ESTOY("«%s» ya está seleccionado en la fila (por imagen)", a->title);
    return 1;
  }
  media_row_candidate_seen = a->category == RP_CAT_MEDIA;
  // Move to it; then look again: a press can get lost (7×→ to GTA III left it one short, 2026-11-12). While it is
  // still in view beside the selection, the way is worked out anew from where things are, up to 3 moves in all.
  for (int move = 0; move < 3 && !S.quit && !interrupted; move++) {
    int moves = at == 1 ? -1 : at - 1;
    PLAN("«%s» está en la fila, %d lugar(es) a la %s: moverme y confirmarlo por imagen", a->title, abs(moves),
         moves < 0 ? "izquierda" : "derecha");
    baseline = home_name_roi_hash(&im);
    moved = true;
    frame_free(&im);
    tap(moves < 0 ? RP_DPAD_LEFT : RP_DPAD_RIGHT, abs(moves));
    sleep_ms(500);
    if (row_capture(&im)) return -1;
    rp_remember_rejection_capture(&im);
    row_identify(&im, dir, cat, who, d, place);
    row_say(who, d);
    at = -1;
    at = row_unique_place(who, place);
    if (at >= 0 || at == -2) rp_remember_rejected_candidate(&im);
    // Neighbors are observations, not proof of the selected title. New/unknown apps and selection backgrounds
    // must not veto a clear target match, or authorize a launch when the target itself cannot be confirmed.
    if (at == 0) {
      if (a->category == RP_CAT_MEDIA) {
        media_row_candidate_seen = true;
        frame_free(&im);
        if (!row_confirm_name(a, baseline, moved)) {
          if (home_name_unavailable) return -1;
          break;
        }
      }
      if (im.rgb) frame_free(&im);
      ESTOY("sobre «%s» en la fila (su propio icono coincide)", a->title);
      media_row_candidate_seen = false;
      return 1;
    }
    if (at <= 0) break;  // not in view beside it any more (or selected but not confirmed): no new way to try
    PLAN("no quedé sobre «%s»: sigue a la vista en la fila, otro camino desde aquí", a->title);
  }
  if (at <= 0) {
    // Probably on it, but the picture does not say (a see-through icon gets a colored background when selected): its
    // name beside the selection, exact on two pictures (the user's idea, 2026-11-12; the row shows it out of the art).
    PLAN("la imagen no confirma «%s», pero ya no lo veo al lado: leo el nombre junto a la selección", a->title);
    if (im.rgb) frame_free(&im);
    if (row_confirm_name(a, baseline, moved)) {
      ESTOY("sobre «%s» en la fila (su nombre, exacto en dos capturas)", a->title);
      // The selected tile was confirmed by its exact visible label, not by a picture signature.
      if (a->category == RP_CAT_MEDIA && row_is_youtube(a->title)) youtube_row_match_signature = -1;
      media_row_candidate_seen = false;
      return 1;
    }
  }
  if (im.rgb) frame_free(&im);
  PLAN("no pude confirmar «%s» en la fila: sigo como antes", a->title);
  return home_name_unavailable ? -1 : 0;
}
