// Home-row selection; shared by nav.inc and the offline UI tests.
static int row_by_picture(const Action *a) {
  const char *dir = getenv("RP_COVERS"), *cat = a->category == RP_CAT_GAME ? "game" : "media";
  if (!dir || !*dir) return 0;
  int place = a->index ? a->index : row_place_by_name(dir, cat, a->title);
  if (place <= 0) return 0;
  char path[700];
  snprintf(path, sizeof(path), "%s/%s-%03d.png", dir, cat, place);
  FILE *f = fopen(path, "rb");
  if (!f) return 0;
  fclose(f);
  PLAN("buscar «%s» (lugar %d del escaneo) en la fila por imagen: una captura y todos los mosaicos a la vez", a->title,
       place);
  Image im;
  int who[ROW_SLOTS];
  double d[ROW_SLOTS];
  int at = -1;
  for (int view = 0; view < 2; view++) {
    if (row_capture(&im)) return -1;
    double t0 = elapsed();
    row_identify(&im, dir, cat, who, d, place);
    frame_free(&im);
    say("fila por imagen: %.0f ms", (elapsed() - t0) * 1000);
    row_say(who, d);
    for (int k = 0; k < ROW_SLOTS; k++)
      if (who[k] == place) at = k;
    if (at >= 0) break;
    if (S.quit || interrupted) return -1;
    if (view == 0) {
      // Home remembers its selected title: a new app may leave the target offscreen to the left. Look from the
      // beginning once before concluding that it is absent. No reliance on the old row position or neighbors.
      PLAN("«%s» no está en la parte visible: volver al principio de la fila y buscar por imagen otra vez", a->title);
      tap(RP_DPAD_LEFT, ROW_MOVES);
      sleep_ms(400);
      tap(RP_DPAD_RIGHT, 1);
      sleep_ms(600);
    }
  }
  if (at < 0) {
    PLAN("no veo «%s» en la fila por imagen: sigo como antes", a->title);
    return 0;
  }
  if (at == 0) {
    ESTOY("«%s» ya está seleccionado en la fila (por imagen)", a->title);
    return 1;
  }
  // Move to it; then look again: a press can get lost (7×→ to GTA III left it one short, 2026-11-12). While it is
  // still in view beside the selection, the way is worked out anew from where things are, up to 3 moves in all.
  for (int move = 0; move < 3 && !S.quit && !interrupted; move++) {
    int moves = at == 1 ? -1 : at - 1;
    PLAN("«%s» está en la fila, %d lugar(es) a la %s: moverme y confirmarlo por imagen", a->title, abs(moves),
         moves < 0 ? "izquierda" : "derecha");
    tap(moves < 0 ? RP_DPAD_LEFT : RP_DPAD_RIGHT, abs(moves));
    sleep_ms(500);
    if (row_capture(&im)) return -1;
    row_identify(&im, dir, cat, who, d, place);
    frame_free(&im);
    row_say(who, d);
    at = -1;
    for (int k = 0; k < ROW_SLOTS; k++)
      if (who[k] == place) at = k;
    // Neighbors are observations, not proof of the selected title. New/unknown apps and selection backgrounds
    // must not veto a clear target match, or authorize a launch when the target itself cannot be confirmed.
    if (at == 0) {
      ESTOY("sobre «%s» en la fila (su propio icono coincide)", a->title);
      return 1;
    }
    if (at <= 0) break;  // not in view beside it any more (or selected but not confirmed): no new way to try
    PLAN("no quedé sobre «%s»: sigue a la vista en la fila, otro camino desde aquí", a->title);
  }
  if (at <= 0) {
    // Probably on it, but the picture does not say (a see-through icon gets a colored background when selected): its
    // name beside the selection, exact on two pictures (the user's idea, 2026-11-12; the row shows it out of the art).
    PLAN("la imagen no confirma «%s», pero ya no lo veo al lado: leo el nombre junto a la selección", a->title);
    if (confirm_name(a->title, 1, 0, false)) {
      ESTOY("sobre «%s» en la fila (su nombre, exacto en dos capturas)", a->title);
      return 1;
    }
  }
  PLAN("no pude confirmar «%s» en la fila: sigo como antes", a->title);
  return 0;
}
