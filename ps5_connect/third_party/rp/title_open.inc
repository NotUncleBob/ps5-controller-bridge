// Title opening orchestration; included by nav.inc and the offline navigation tests.
static int goto_title(const Action *a) {
  const Action requested = *a;
  Action target = requested;
  bool automatic = a->category == RP_CAT_AUTO;
  const int categories[] = {RP_CAT_MEDIA, RP_CAT_GAME};
  int category_count = automatic ? 2 : 1;
  int where = 0;  // 1 row, 2 library
  bool by_picture = false;
  const char *dir = getenv("RP_COVERS");
  for (int attempt = 0; attempt < category_count && !where; attempt++) {
    target = requested;
    target.category = automatic ? categories[attempt] : requested.category;
    // A place number is category-specific, so an application search never reuses a stale game/media position.
    if (automatic) target.index = 0;
    const char *key = target.category == RP_CAT_GAME ? "game" : "media";
    // Resolve the reference by name, even when HA supplies an index from an older scan.
    if (dir && *dir) target.index = row_place_by_name(dir, key, target.title);
    a = &target;
    const char *cat = a->category == RP_CAT_GAME ? "Juegos" : "Multimedia";
    say("buscando «%s» en %s", a->title, cat);
    if (a->index)
      PLAN("ir al inicio, pasar a %s y directo al lugar %d de la biblioteca, donde el escaneo vio «%s»%s", cat,
           a->index, a->title, a->open ? "; al tenerlo seguro, abrirlo" : "; al tenerlo seguro, dejarlo seleccionado");
    else
      PLAN("ir al inicio, pasar a %s, buscar «%s» en la fila y, si no está, en la biblioteca%s", cat, a->title,
           a->open ? "; al tenerlo seguro, abrirlo con ✕" : "; al tenerlo seguro, dejarlo seleccionado");
    if (home_and_tab(a->category)) return -1;
    // First the row by picture, before any OCR (the user's rule, 2026-11-11): the title asked for is often on it.
    int r = row_by_picture(a);
    if (r < 0) return -1;
    by_picture = r == 1;
    // A scan index says nothing about visibility or the current appearance of a home-row icon. If image matching
    // misses (or the target is off the visible part), reset/search the row by exact name before using the library.
    if (!by_picture) r = find_on_row(a);
    if (r < 0) return -1;
    if (r == 1) where = 1;
    else if (a->index) {
      r = goto_library_place(a);
      if (r != 1 && !S.quit && !interrupted) {
        PLAN("el índice guardado no permitió confirmar «%s»: recuperar desde el inicio y buscar su identidad", a->title);
        if (home_and_tab(a->category)) return -1;
        r = find_in_library(a);
      }
      if (r < 0) return -1;
      if (r == 1) where = 2;
    } else {
      r = find_in_library(a);
      if (r < 0) return -1;
      if (r == 1) where = 2;
    }
    if (!where && automatic && attempt + 1 < category_count)
      PLAN("no encontré «%s» en Multimedia; vuelvo al inicio y cambio a Juegos antes de buscarlo allí", a->title);
  }
  if (!where) {
    fprintf(stderr, "rp: no encontré «%s» en %s\n", a->title,
            a->category == RP_CAT_GAME ? "Juegos" : "Multimedia");
    return -1;
  }
  printf("%s: «%s» seleccionado (%s)\n", a->open ? "abrir" : "ir", a->title, where == 1 ? "fila" : "biblioteca");
  if (!a->open) return 0;

  if (where == 1 && by_picture) {
    // Told by pictures a moment ago, with nothing pressed since: ✕ starts it.
    PLAN("«%s» seleccionado en la fila (por imagen): ✕ para abrirlo", a->title);
    tap(RP_CROSS, 1);
    sleep_ms(500);
  } else if (where == 1) {
    // On the row ✕ starts the title: one more fresh picture right before it, with the exact name.
    Image im;
    if (nav_capture(&im)) return -1;
    char seen[256];
    bool ok = home_name_is(&im, a->title, seen, sizeof(seen));
    frame_free(&im);
    if (!ok) {
      fprintf(stderr, "rp: justo antes de abrir, la selección dice «%s» y no «%s»; no lo inicio\n", seen, a->title);
      return -1;
    }
    PLAN("el nombre sigue siendo «%s» en una captura nueva: ✕ para abrirlo", a->title);
    tap(RP_CROSS, 1);
    sleep_ms(500);
  } else {
    // In the library ✕ opens the title's page; its name is checked once more, exact, then ✕ on «Jugar» / «Iniciar».
    // The title is already sure (by picture, or by name and neighbors), as sure as on the row, where one ✕ starts it.
    // So no second check of the name on its page: reading it over the game's art stopped Devil May Cry 5 before
    // «Jugar» (2026-11-12; the user's call). Only that the page opened: the library's selection border is gone.
    PLAN("✕ abre la página de «%s» y, cuando se abra, ✕ en «Jugar»", a->title);
    tap(RP_CROSS, 1);
    bool opened = false;
    for (int t = 0; t < 15 && !opened && !S.quit && !interrupted; t++) {
      sleep_ms(200);
      Image im;
      int c = -1, top = 0;
      if (nav_capture(&im)) return -1;
      opened = !find_focus(&im, &c, &top);
      frame_free(&im);
    }
    if (!opened) {
      fprintf(stderr, "rp: la página de «%s» no se abrió; no lo inicio\n", a->title);
      return -1;
    }
    sleep_ms(1200);  // the page fades in and its «Jugar» takes the focus
    tap(RP_CROSS, 1);
    sleep_ms(500);
  }
  printf("abierto: «%s»\n", a->title);
  return 0;
}
