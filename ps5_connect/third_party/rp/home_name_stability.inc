// YouTube's home-row name is in a separate label from its animated cover. Wait for the calibrated label pixels to
// repeat before OCR; never let a stable toast or an old selected label authorize a move or launch.
#define HOME_NAME_STABLE_PAIRS 8
#define HOME_NAME_OVERLAY_READS 20
#define HOME_NAME_BUDGET_SEC 3.0

static bool home_name_unavailable;
static bool home_name_uses_stability(int category, const char *title) {
  return category == RP_CAT_MEDIA && youtube_title_name(title);
}

static double home_name_deadline(int category, const char *title) {
  return home_name_uses_stability(category, title) ? elapsed() + HOME_NAME_BUDGET_SEC : 0;
}

static int home_name_capture(Image *im, int category, const char *title, double deadline) {
  return home_name_uses_stability(category, title) ? nav_capture_fresh(im, deadline) : nav_capture(im);
}

// This is the exact 300x90 px OCR crop calibrated with live Home-screen frames (x=350..650, y=240..330 at 1080p).
static void home_name_roi(const Image *im, int *x1, int *y1, int *x2, int *y2) {
  *x1 = 350 * im->w / REF_W;
  *y1 = 240 * im->h / REF_H;
  *x2 = 650 * im->w / REF_W;
  *y2 = 330 * im->h / REF_H;
}

static bool home_name_frames_equal(const Image *a, const Image *b) {
  if (!a || !b || !a->rgb || !b->rgb || a->w != b->w || a->h != b->h || a->w <= 0 || a->h <= 0) return false;
  int x1, y1, x2, y2;
  home_name_roi(a, &x1, &y1, &x2, &y2);
  if (x1 < 0 || y1 < 0 || x2 > a->w || y2 > a->h || x1 >= x2 || y1 >= y2) return false;
  size_t row_bytes = (size_t)(x2 - x1) * 3;
  for (int y = y1; y < y2; y++) {
    const uint8_t *arow = a->rgb + ((size_t)y * a->w + x1) * 3;
    const uint8_t *brow = b->rgb + ((size_t)y * b->w + x1) * 3;
    if (memcmp(arow, brow, row_bytes)) return false;
  }
  return true;
}

static uint64_t home_name_roi_hash(const Image *im) {
  if (!im || !im->rgb || im->w <= 0 || im->h <= 0) return 0;
  int x1, y1, x2, y2;
  home_name_roi(im, &x1, &y1, &x2, &y2);
  if (x1 < 0 || y1 < 0 || x2 > im->w || y2 > im->h || x1 >= x2 || y1 >= y2) return 0;
  uint64_t hash = UINT64_C(14695981039346656037);
  for (int y = y1; y < y2; y++) {
    const uint8_t *row = im->rgb + ((size_t)y * im->w + x1) * 3;
    for (size_t i = 0; i < (size_t)(x2 - x1) * 3; i++) {
      hash ^= row[i];
      hash *= UINT64_C(1099511628211);
    }
  }
  return hash;
}

// A notice can reach only the right-hand extension of the three OCR boxes. Keep the stability/movement ROI narrow,
// but watch the union of those boxes while waiting for a detected notice to disappear.
static uint64_t home_name_notice_hash(const Image *im) {
  if (!im || !im->rgb || im->w <= 0 || im->h <= 0) return 0;
  int x1 = 350 * im->w / REF_W, y1 = 240 * im->h / REF_H;
  int x2 = 900 * im->w / REF_W, y2 = 330 * im->h / REF_H;
  if (x1 < 0 || y1 < 0 || x2 > im->w || y2 > im->h || x1 >= x2 || y1 >= y2) return 0;
  uint64_t hash = UINT64_C(14695981039346656037);
  for (int y = y1; y < y2; y++) {
    const uint8_t *row = im->rgb + ((size_t)y * im->w + x1) * 3;
    for (size_t i = 0; i < (size_t)(x2 - x1) * 3; i++) {
      hash ^= row[i];
      hash *= UINT64_C(1099511628211);
    }
  }
  return hash;
}

// `im` is the first picture after a navigation action. A stable pair must come from two distinct decoder frames.
// The monotonic budget is shared across all retries; a capture failure aborts without OCR.
static int home_name_capture_stable(Image *im, double deadline) {
  if (!im || !im->rgb) {
    RP_TRACE_EVENT("frame_stability", "invalid_frame", 0);
    return -1;
  }
  uint64_t previous_seq = nav_capture_frame_seq;
  int previous_kind = nav_capture_frame_kind;
  for (int i = 0; i < HOME_NAME_STABLE_PAIRS && !S.quit && !interrupted; i++) {
    if (elapsed() >= deadline) {
      RP_TRACE_EVENT("frame_stability", "deadline_expired", (unsigned)i);
      rp_remember_rejected_candidate(im);
      return -1;
    }
    sleep_ms(150);
    if (elapsed() >= deadline) {
      RP_TRACE_EVENT("frame_stability", "deadline_expired", (unsigned)i);
      rp_remember_rejected_candidate(im);
      return -1;
    }
    Image next = {0};
    if (nav_capture_fresh(&next, deadline)) {
      RP_TRACE_EVENT("frame_stability", S.quit || interrupted ? "session_quit" :
                     elapsed() >= deadline ? "deadline_expired" : "fresh_frame_timeout", (unsigned)i);
      say("fila: no pude capturar otro cuadro de la etiqueta");
      frame_free(&next);
      rp_remember_rejected_candidate(im);
      return -1;
    }
    if (elapsed() >= deadline) {
      frame_free(&next);
      RP_TRACE_EVENT("frame_stability", "deadline_expired", (unsigned)(i + 1));
      rp_remember_rejected_candidate(im);
      return -1;
    }
    if (nav_capture_frame_kind == previous_kind && nav_capture_frame_seq == previous_seq) {
      say("fila: cuadro repetido del decodificador; todavía no cuento estabilidad");
      frame_free(&next);
      continue;
    }
    bool same = home_name_frames_equal(im, &next);
    previous_seq = nav_capture_frame_seq;
    previous_kind = nav_capture_frame_kind;
    frame_free(im);
    *im = next;
    if (same) {
      RP_TRACE_EVENT("frame_stability", "stable", (unsigned)(i + 1));
      say("fila: etiqueta de YouTube estable en dos cuadros distintos");
      return 0;
    }
  }
  RP_TRACE_EVENT("frame_stability", S.quit || interrupted ? "session_quit" :
                 elapsed() >= deadline ? "deadline_expired" : "stable_pairs_exhausted",
                 HOME_NAME_STABLE_PAIRS);
  rp_remember_rejected_candidate(im);
  return -1;
}

// A notification can keep the title hidden while its pixels stay perfectly still. Once detected, watch the calibrated
// crop for a change without repeating OCR; the next loop will again require two equal pictures before reading it.
static int home_name_wait_for_change(Image *im, double deadline) {
  uint64_t previous = home_name_notice_hash(im);
  uint64_t previous_seq = nav_capture_frame_seq;
  int previous_kind = nav_capture_frame_kind;
  for (int i = 0; i < HOME_NAME_OVERLAY_READS && !S.quit && !interrupted; i++) {
    if (elapsed() >= deadline) {
      RP_TRACE_EVENT("frame_stability", "deadline_expired", (unsigned)i);
      return -1;
    }
    sleep_ms(150);
    if (elapsed() >= deadline) {
      RP_TRACE_EVENT("frame_stability", "deadline_expired", (unsigned)i);
      return -1;
    }
    Image next = {0};
    if (nav_capture_fresh(&next, deadline)) {
      RP_TRACE_EVENT("frame_stability", S.quit || interrupted ? "session_quit" :
                     elapsed() >= deadline ? "deadline_expired" : "fresh_frame_timeout", (unsigned)i);
      frame_free(&next);
      return -1;
    }
    if (elapsed() >= deadline) {
      frame_free(&next);
      return -1;
    }
    uint64_t current = home_name_notice_hash(&next);
    bool distinct = nav_capture_frame_kind != previous_kind || nav_capture_frame_seq != previous_seq;
    frame_free(im);
    *im = next;
    if (distinct && current != previous) {
      RP_TRACE_EVENT("frame_stability", "roi_changed", (unsigned)(i + 1));
      return 0;
    }
    if (distinct) {
      previous = current;
      previous_seq = nav_capture_frame_seq;
      previous_kind = nav_capture_frame_kind;
    }
  }
  RP_TRACE_EVENT("frame_stability", S.quit || interrupted ? "session_quit" :
                 elapsed() >= deadline ? "deadline_expired" : "overlay_change_timeout",
                 HOME_NAME_OVERLAY_READS);
  return -1;
}

static bool home_name_is(Image *im, const char *title, int category, uint64_t baseline, bool moved,
                         double deadline, char *seen, size_t size) {
  home_name_unavailable = false;
  if (seen && size) seen[0] = 0;
  if (!im || !title || !seen || !size) {
    RP_TRACE_EVENT("name_read", "invalid_input", 0);
    home_name_unavailable = true;
    return false;
  }

  // Keep the established OCR geometry for Games and every other app until those rows have their own calibration.
  if (category != RP_CAT_MEDIA || !youtube_title_name(title)) {
    static const Box OLD[] = {{166, 690, 1000, 790}, {160, 685, 1100, 795}, {170, 692, 900, 788}};
    return read_exact(im, OLD, 3, title, seen, size);
  }

  static const Box LABEL[] = {{350, 240, 650, 330}, {350, 240, 750, 330}, {350, 240, 900, 330}};
  if (deadline <= 0) deadline = elapsed() + HOME_NAME_BUDGET_SEC;
  for (int read = 0; read < HOME_NAME_OVERLAY_READS && !S.quit && !interrupted; read++) {
    if (elapsed() >= deadline || home_name_capture_stable(im, deadline)) {
      if (elapsed() >= deadline) RP_TRACE_EVENT("name_read", "deadline_expired", (unsigned)read);
      home_name_unavailable = true;
      rp_remember_rejected_candidate(im);
      return false;
    }
    bool notice_found = false;
    bool exact = read_exact_ex(im, LABEL, 3, title, seen, size, &notice_found);
    if (elapsed() >= deadline) {
      RP_TRACE_EVENT("name_read", "deadline_expired", (unsigned)(read + 1));
      say("fila: venció el plazo durante la lectura OCR; no confirmo el nombre");
      home_name_unavailable = true;
      rp_remember_rejected_candidate(im);
      return false;
    }
    char normalized[256];
    norm_title(seen, normalized, sizeof(normalized));
    if (notice_found || strstr(normalized, "joined") || strstr(normalized, "party")) {
      RP_TRACE_EVENT("name_read", "notice_overlay", (unsigned)(read + 1));
      say("fila: un aviso tapa el nombre; espero sin cambiar la selección");
      if (!home_name_wait_for_change(im, deadline)) continue;
      home_name_unavailable = true;
      rp_remember_rejected_candidate(im);
      return false;
    }
    if (moved && baseline && home_name_roi_hash(im) == baseline) {
      RP_TRACE_EVENT("name_read", "stale_label", (unsigned)(read + 1));
      say("fila: la etiqueta sigue igual a la de antes del movimiento; espero un cambio sin mover la selección");
      if (!home_name_wait_for_change(im, deadline)) continue;
      home_name_unavailable = true;
      rp_remember_rejected_candidate(im);
      return false;
    }
    RP_TRACE_EVENT("name_read", exact ? "ocr_exact" : "ocr_mismatch", (unsigned)(read + 1));
    if (exact) rp_remember_exact_target(im);
    else rp_remember_rejected_candidate(im);
    return exact;
  }
  RP_TRACE_EVENT("name_read", "retry_exhausted", HOME_NAME_OVERLAY_READS);
  home_name_unavailable = true;
  rp_remember_rejected_candidate(im);
  return false;
}
