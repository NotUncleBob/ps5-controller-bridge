// rp: finding a title on the PS5 home screen with the screen (OCR) and the D-pad only. Included by rp.c.
//
// Geometry measured on the Pro (10.20, Spanish UI, 1920x1080) on 2026-11-11, from captures taken with rp itself;
// it is scaled to the picture's size. Home screen, Games (L1) and Media (R1) tabs alike:
//   - the row: the selected tile at x 170-345, its name to its right (x 350-1300, y 236-292), the next tiles every
//     114 px from x 356 (104 px wide, y 126-232), and the library tile at the end ("Biblioteca de juegos" /
//     "Biblioteca de aplicaciones");
//   - the library (✕/↓ on that tile): a 5-column grid, columns every 320 px from x 172, tiles 296 px; only the
//     selected tile shows its name, at its bottom; it has a thin light border 4-5 px outside the cover, which is how
//     rp finds it; the selected row sits at the top (y ~312) except at the end of the list;
//   - ○ in the library goes up to its tabs (Instalado / Tu colección), GO_HOME does not leave it, holding PS does.
// A title "matches" when at least 80 % of its letters and digits are found in order in the OCR text (case and
// accents ignored, spaces and symbols such as ™ dropped).

#define REF_W 1920
#define REF_H 1080
#define MATCH_MIN 0.80
#define ROW_MOVES 18

// With -v: where rp believes it is ("estoy:") and what it will do next and why ("plan:").
#define ESTOY(...) say("estoy: " __VA_ARGS__)
#define PLAN(...) say("plan: " __VA_ARGS__)

// --- text matching ----------------------------------------------------------------------------------------------------

static void norm_title(const char *in, char *out, size_t size) {
  size_t o = 0;
  for (const unsigned char *p = (const unsigned char *)in; *p && o + 1 < size; p++) {
    unsigned c = *p;
    if (c == 0xc3 && p[1]) {  // U+00C0..U+00FF: fold accents
      unsigned d = p[1] | 0x20;
      p++;
      if (d >= 0xa0 && d <= 0xa5) c = 'a';
      else if (d == 0xa7) c = 'c';
      else if (d >= 0xa8 && d <= 0xab) c = 'e';
      else if (d >= 0xac && d <= 0xaf) c = 'i';
      else if (d == 0xb1) c = 'n';
      else if (d >= 0xb2 && d <= 0xb6) c = 'o';
      else if (d >= 0xb9 && d <= 0xbc) c = 'u';
      else continue;
    } else if (c >= 0x80) {
      continue;  // ™, ®, other symbols
    }
    if (isalnum((int)c)) out[o++] = (char)tolower((int)c);
  }
  out[o] = 0;
}

static bool youtube_title_name(const char *title) {
  char normalized[160];
  norm_title(title, normalized, sizeof(normalized));
  return !strcmp(normalized, "youtube");
}

// 1 - (edit distance of the title to its best-matching stretch of text) / title length: the share of the title's
// letters found in the text, in order.
static double title_score(const char *title, const char *text) {
  char t[160], s[1024];
  norm_title(title, t, sizeof(t));
  norm_title(text ? text : "", s, sizeof(s));
  size_t m = strlen(t), n = strlen(s);
  if (!m) return 0;
  int *prev = malloc((n + 1) * sizeof(int)), *cur = malloc((n + 1) * sizeof(int));
  if (!prev || !cur) { free(prev); free(cur); return 0; }
  for (size_t j = 0; j <= n; j++) prev[j] = 0;  // the match may start anywhere in the text
  for (size_t i = 1; i <= m; i++) {
    cur[0] = (int)i;
    for (size_t j = 1; j <= n; j++) {
      int v = prev[j - 1] + (t[i - 1] != s[j - 1]);
      if (prev[j] + 1 < v) v = prev[j] + 1;
      if (cur[j - 1] + 1 < v) v = cur[j - 1] + 1;
      cur[j] = v;
    }
    int *tmp = prev; prev = cur; cur = tmp;
  }
  int best = (int)m;
  for (size_t j = 0; j <= n; j++)
    if (prev[j] < best) best = prev[j];
  free(prev);
  free(cur);
  return 1.0 - (double)best / (double)m;
}

// Two whole (normalized) names: 1 - edit distance / the longer length. Unlike title_score, a name inside a longer one
// does not count ("youtube" vs "youtubemaxd": 0.64).
static double name_similarity(const char *a, const char *b) {
  size_t m = strlen(a), n = strlen(b);
  if (!m && !n) return 1;
  int *prev = malloc((n + 1) * sizeof(int)), *cur = malloc((n + 1) * sizeof(int));
  if (!prev || !cur) { free(prev); free(cur); return 0; }
  for (size_t j = 0; j <= n; j++) prev[j] = (int)j;
  for (size_t i = 1; i <= m; i++) {
    cur[0] = (int)i;
    for (size_t j = 1; j <= n; j++) {
      int v = prev[j - 1] + (a[i - 1] != b[j - 1]);
      if (prev[j] + 1 < v) v = prev[j] + 1;
      if (cur[j - 1] + 1 < v) v = cur[j - 1] + 1;
      cur[j] = v;
    }
    int *tmp = prev; prev = cur; cur = tmp;
  }
  int d = prev[n];
  free(prev);
  free(cur);
  return 1.0 - (double)d / (double)(m > n ? m : n);
}

// --- screen helpers ---------------------------------------------------------------------------------------------------

// The box in reference pixels (1920x1080, which every capture of the search is scaled to); in any other picture (a
// cover cut out of a capture) the box is in its own pixels: scaling it as a screen made the box tiny and read nothing
// («Galería multimedia», 2026-11-11).
static char *ocr_ref(const Image *im, int x1, int y1, int x2, int y2) {
  char err[256];
  if (im->w != REF_W || im->h != REF_H) {
    char *t = ocr_timed(im, x1, y1, x2, y2, err, sizeof(err));
    if (!t) say("ocr: %s", err);
    for (char *c = t; c && *c; c++)
      if (*c == '\n' || *c == '\r') *c = ' ';
    return t;
  }
  char *t = ocr_timed(im, x1 * im->w / REF_W, y1 * im->h / REF_H, x2 * im->w / REF_W, y2 * im->h / REF_H, err, sizeof(err));
  if (!t) say("ocr: %s", err);
  if (t)
    for (char *c = t; *c; c++)
      if (*c == '\n' || *c == '\r') *c = ' ';
  return t;
}

// Pictures written to disk in a thread of their own (a 1080p PNG took ~0.3 s, and the console waits for nothing that
// is only written; the user's rule, 2026-11-11: everything that can go to the background goes there). A copy of the
// picture is queued; at exit the queue is written out before the process ends, so the files are there for whoever
// reads them after rp (the add-on).
#define DUMP_QUEUE 32
typedef struct {
  Image im;
  char path[700];
} DumpJob;
static DumpJob dump_q[DUMP_QUEUE];
static int dump_head, dump_tail;  // queued, written
static bool dump_end;
static pthread_mutex_t dump_mx = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t dump_cv = PTHREAD_COND_INITIALIZER;
static pthread_t dump_thread;
static bool dump_running;

// Every thread of rp with an 8 MB stack: on the add-on (Alpine, musl) a thread gets 128 KB by default, and the home
// row's threads decode PNGs with FFmpeg there; rp died with SIGSEGV on the Pi (2026-11-11), never on Windows (1-2 MB).
static int thread_start(pthread_t *t, void *(*fn)(void *), void *arg) {
  pthread_attr_t attr;
  if (pthread_attr_init(&attr)) return -1;
  pthread_attr_setstacksize(&attr, 8u << 20);
  int rc = pthread_create(t, &attr, fn, arg);
  pthread_attr_destroy(&attr);
  return rc;
}

static void *dump_worker(void *arg) {
  (void)arg;
  for (;;) {
    pthread_mutex_lock(&dump_mx);
    while (dump_tail == dump_head && !dump_end) pthread_cond_wait(&dump_cv, &dump_mx);
    if (dump_tail == dump_head) {
      pthread_mutex_unlock(&dump_mx);
      break;
    }
    DumpJob j = dump_q[dump_tail % DUMP_QUEUE];
    pthread_mutex_unlock(&dump_mx);
    char err[256];
    if (frame_write_png(&j.im, j.path, err, sizeof(err))) say("imagen: %s", err);
    frame_free(&j.im);
    pthread_mutex_lock(&dump_mx);
    dump_tail++;
    pthread_cond_broadcast(&dump_cv);
    pthread_mutex_unlock(&dump_mx);
  }
  return NULL;
}

static void dump_finish(void) {
  if (!dump_running) return;
  pthread_mutex_lock(&dump_mx);
  dump_end = true;
  pthread_cond_broadcast(&dump_cv);
  pthread_mutex_unlock(&dump_mx);
  pthread_join(dump_thread, NULL);
  dump_running = false;
}

// Queues a copy of `im` to be written to `path` as PNG. Writes it right away when the thread cannot start.
static void dump_later(const Image *im, const char *path) {
  Image copy;
  copy.w = im->w;
  copy.h = im->h;
  copy.rgb = malloc((size_t)im->w * im->h * 3);
  if (!copy.rgb) return;
  memcpy(copy.rgb, im->rgb, (size_t)im->w * im->h * 3);
  if (!dump_running) {
    if (thread_start(&dump_thread, dump_worker, NULL)) {
      char err[256];
      if (frame_write_png(&copy, path, err, sizeof(err))) say("imagen: %s", err);
      frame_free(&copy);
      return;
    }
    dump_running = true;
    atexit(dump_finish);
  }
  pthread_mutex_lock(&dump_mx);
  while (dump_head - dump_tail >= DUMP_QUEUE) pthread_cond_wait(&dump_cv, &dump_mx);  // full: wait for one
  DumpJob *j = &dump_q[dump_head % DUMP_QUEUE];
  j->im = copy;
  snprintf(j->path, sizeof(j->path), "%s", path);
  dump_head++;
  pthread_cond_broadcast(&dump_cv);
  pthread_mutex_unlock(&dump_mx);
}

// capture(), always at 1920x1080: every position and threshold here was measured there, so a stream that comes at
// another size (lowered by the console mid-session, or forced with RP_TEST_RES) is scaled to it first. Scaling adds no
// detail; it keeps the search from breaking. RP_NAV_SIM=WxH first shrinks each capture to that size, to test this
// without changing the stream. With RP_NAV_DUMP=<folder> every picture the search looked at, as nav-NNN.png.
static uint64_t nav_capture_frame_seq;
static int nav_capture_frame_kind;

static int nav_capture_finish(Image *im) {
  const char *sim = getenv("RP_NAV_SIM");
  int sw = 0, sh = 0;
  if (sim && sscanf(sim, "%dx%d", &sw, &sh) == 2 && sw >= 160 && sh >= 90) frame_resize(im, sw, sh);
  if (im->w != REF_W || im->h != REF_H) {
    static int warned;
    if (!warned++) say("la imagen llega a %dx%d: la llevo a %dx%d para buscar", im->w, im->h, REF_W, REF_H);
    if (frame_resize(im, REF_W, REF_H)) {
      fprintf(stderr, "rp: no pude llevar la imagen a %dx%d\n", REF_W, REF_H);
      frame_free(im);
      return -1;
    }
  }
  static int n;
  const char *dir = getenv("RP_NAV_DUMP");
  if (dir && *dir) {
    char path[600];
    snprintf(path, sizeof(path), "%s/nav-%03d.png", dir, ++n);
    dump_later(im, path);
    say("captura nav-%03d.png", n);
  }
  return 0;
}

static int nav_capture(Image *im) {
  if (capture(im)) return -1;
  nav_capture_frame_seq = last_capture_frame_seq;
  nav_capture_frame_kind = last_capture_frame_kind;
  return nav_capture_finish(im);
}

// Unlike capture(), this waits only for a new decoded stream frame and respects the caller's deadline. It never falls
// back to capture_raw's five-second IDR wait, so name confirmation cannot outlive its shared OCR budget.
static int nav_capture_fresh(Image *im, double deadline) {
  if (!S.dec || !im) return -1;
  uint64_t previous = decoder_seq(S.dec), seq = previous;
  while (seq == previous && elapsed() < deadline && !S.quit && !interrupted) {
    sleep_ms(10);
    seq = decoder_seq(S.dec);
  }
  if (seq == previous || elapsed() >= deadline) return -1;
  if (decoder_latest(S.dec, im, &seq)) return -1;
  if (seq <= previous) {
    frame_free(im);
    return -1;
  }
  nav_capture_frame_seq = seq;
  nav_capture_frame_kind = 1;
  if (nav_capture_finish(im) || elapsed() >= deadline) {
    frame_free(im);
    return -1;
  }
  return 0;
}

static void tap(uint32_t bits, int times) {
  Action a;
  memset(&a, 0, sizeof(a));
  a.kind = ACT_PRESS;
  a.buttons = bits;
  a.repeat = times;
  a.hold_ms = 60;  // with the 50 ms gap: about 9 moves a second, which the home screen keeps up with
  // Repeats at full speed (25 ms press and gap) were tried on 2026-11-11 and lost presses: of 8×↓ in a menu only 4
  // arrived, and 4×← back to a row's start stopped in column 2 (the scan took it for the end of the list). Chiaki
  // delivers every change, but the console's UI does not keep up. So every press keeps this speed; long runs in a
  // menu hold the button instead (hold_button). RP_FAST_MS=<ms> still tries a faster one, to measure.
  const char *fast = getenv("RP_FAST_MS");
  if (times >= 3 && fast && atoi(fast) >= 10) a.hold_ms = a.gap_ms = atoi(fast);
  do_press(&a);
}

static int luma_at(const Image *im, int x, int y) {
  if (x < 0 || y < 0 || x >= im->w || y >= im->h) return 0;
  const uint8_t *p = im->rgb + ((size_t)y * im->w + x) * 3;
  return (p[0] * 299 + p[1] * 587 + p[2] * 114) / 1000;
}

// The selected tile of the library grid: its column and the top of its cover, in reference pixels. Looks for the
// thin light border left of a cover: a vertical ridge brighter than both sides, at least 170 px long (a cover is
// 296). The border pulses: at its dimmest it is ~20 over a background of ~2-14, so the test is relative. The home
// row's selected tile makes a 138 px ridge from y 141, which the length and the start below y 150 rule out.
static bool find_focus(const Image *im, int *col, int *top) {
  int best_run = 0;
  for (int c = 0; c < 5; c++) {
    for (int xr = 165 + c * 320; xr < 170 + c * 320; xr++) {
      int x = xr * im->w / REF_W, d = 3 * im->w / REF_W > 0 ? 3 * im->w / REF_W : 1;
      int run = 0, start = 0;
      for (int y = 150 * im->h / REF_H; y < im->h; y++) {
        int v = luma_at(im, x, y);
        if (v >= 15 && v - luma_at(im, x - d, y) >= 8 && v - luma_at(im, x + d, y) >= 8) {
          if (!run) start = y;
          run++;
          if (run > best_run && run >= 170 * im->h / REF_H) {
            best_run = run;
            *col = c;
            *top = start * REF_H / im->h + 2;  // the cover starts just inside the border
          }
        } else {
          run = 0;
        }
      }
    }
  }
  return best_run > 0;
}

// --- reading names: success only when certain --------------------------------------------------------------------------
//
// rp says a title is selected only when it is sure (asked 2026-11-11): the name read is the whole name asked for,
// letter for letter (case, accents, spaces and symbols aside), from a place that shows only the name, on two separate
// pictures; in the library, the titles next to it must have other names. "Looks like it" (MATCH_MIN) only decides where
// to look. Before this, «YouTube» matched «YouTube Maxd» in the library (its name, and its art says YOUTUBE), and a
// 67 % reading was one bad letter away from a wrong title. The places that show only the name:
//   - home row YouTube: the separate label (x 350-650, y 240-330), away from its animated cover;
//   - other home-row titles: the existing big name (x 160-1300, y 680-800);
//   - library: the line under the selected cover (top+246..top+292), below the PS5 badge. A cover with art at that
//     height (YouTube Maxd: "Y O U T U B E") reads with it, so it is not equal: an error, never a wrong success;
//   - a title's page: x 160-1300, y 520-620.
// Windows' OCR depends on the exact edges of the box, more so when the text is soft (a stream under 1080p, scaled
// up): on one 720p picture a box read «VLC» and one 2 px off «wc». So each place has nearby boxes, read in turn until
// one gives the name (~15 ms each).
typedef struct { int x1, y1, x2, y2; } Box;

// The words of an OCR reading, each normalized (norm_title) and whether it is noise; words with no letters or digits
// are dropped. Noise: Tesseract (Linux, the add-on) turns edges and icons into short words around a name
// («EglantinePS5 ey», «R, VLC»), which Windows' OCR does not: one or two characters that carry a symbol or are only
// lowercase letters. A digit or capitals («4», «II») are part of a name.
#define MAX_WORDS_READ 24
static bool is_noise(const char *raw) {
  char nn[64];
  norm_title(raw, nn, sizeof(nn));
  bool symbol = false, lower = true;
  for (const unsigned char *p = (const unsigned char *)raw; *p; p++) {
    if (*p < 0x80 && !isalnum(*p)) symbol = true;
    if (*p < 0x80 && !islower(*p)) lower = false;
  }
  return strlen(nn) <= 2 && (symbol || lower);
}

static int words_of(const char *text, char w[][64], bool *noise, int max) {
  int n = 0;
  char buf[1024];
  snprintf(buf, sizeof(buf), "%s", text ? text : "");
  for (char *save = NULL, *tok = strtok_r(buf, " \t", &save); tok && n < max; tok = strtok_r(NULL, " \t", &save)) {
    norm_title(tok, w[n], 64);
    noise[n] = is_noise(tok);
    if (w[n][0]) n++;
  }
  return n;
}

// What one reading says about the title (`want`, normalized). 2: the title, as whole consecutive words, plus at most
// noise. 1: more than the title: its words plus any other that is not noise («YouTube Maxtd», «Crash Bandicoot 4» for
// «Crash Bandicoot»), or words that add up to more than it. 0: neither (garbled, or shorter: a dropped letter).
static int judge(const char *text, const char *want) {
  char w[MAX_WORDS_READ][64];
  bool noise[MAX_WORDS_READ];
  int n = words_of(text, w, noise, MAX_WORDS_READ);
  size_t wl = strlen(want);
  for (int s = 0; s < n && wl; s++) {
    char acc[256] = "";
    for (int e = s; e < n && strlen(acc) + strlen(w[e]) <= wl; e++) {
      strcat(acc, w[e]);
      if (strncmp(acc, want, strlen(acc))) break;
      if (!strcmp(acc, want)) {
        for (int k = 0; k < n; k++)
          if ((k < s || k > e) && !noise[k]) return 1;
        return 2;
      }
    }
  }
  size_t real = 0;
  for (int k = 0; k < n; k++)
    if (!noise[k]) real += strlen(w[k]);
  return real > wl + 1 ? 1 : 0;
}

// Reads every box: exact when one gives the title (judge 2) and none reads more than it (judge 1). The OCR can drop a
// word: on YouTube Maxd at 540p one box read just «YouTube» while the others read «YouTube Ma...» (2026-11-11), so a
// longer reading in any box means the name is not that. A shorter or garbled one (a dropped letter) does not veto.
// `seen` gets the exact text, or else the longest one read.
static bool read_exact_ex(const Image *im, const Box *b, int n, const char *title, char *seen, size_t size,
                          bool *notice_found) {
  char want[160];
  norm_title(title, want, sizeof(want));
  if (notice_found) *notice_found = false;
  size_t longest = 0;
  bool exact = false, longer = false;
  seen[0] = 0;
  for (int i = 0; i < n; i++) {
    char *t = ocr_ref(im, b[i].x1, b[i].y1, b[i].x2, b[i].y2);
    char normalized[256];
    norm_title(t ? t : "", normalized, sizeof(normalized));
    if (notice_found && (strstr(normalized, "joined") || strstr(normalized, "party"))) *notice_found = true;
    int j = judge(t, want);
    say("caja %d: «%s» → %s", i + 1, t ? t : "", j == 2 ? "el nombre" : j == 1 ? "más que el nombre" : "otra cosa");
    size_t len = t ? strlen(t) : 0;
    if (j == 1) longer = true;
    if (j == 2 && !exact) { exact = true; snprintf(seen, size, "%s", t); }
    else if (!exact && len > longest) { longest = len; snprintf(seen, size, "%s", t); }
    free(t);
  }
  if (exact && longer) say("«%s» leído exacto en una caja y más largo en otra: no es seguro", title);
  return exact && !longer;
}

static bool read_exact(const Image *im, const Box *b, int n, const char *title, char *seen, size_t size) {
  return read_exact_ex(im, b, n, title, seen, size, NULL);
}

// A name as read, without the noise at its ends: words with no letters or digits anywhere, and at either end a word
// of one or two characters that carries a symbol («R,») or is only lowercase letters («ey»). «Crash 4» keeps its 4.
static void clean_name(const char *raw, char *out, size_t size) {
  char buf[512], *tok[MAX_WORDS_READ];
  int n = 0;
  snprintf(buf, sizeof(buf), "%s", raw ? raw : "");
  for (char *save = NULL, *t = strtok_r(buf, " \t", &save); t && n < MAX_WORDS_READ; t = strtok_r(NULL, " \t", &save)) {
    char nn[64];
    norm_title(t, nn, sizeof(nn));
    if (nn[0]) tok[n++] = t;
  }
  int s = 0, e = n - 1;
  while (s < e && is_noise(tok[s])) s++;
  while (s < e && is_noise(tok[e])) e--;
  out[0] = 0;
  for (int k = s; k <= e; k++) {
    if (out[0]) strncat(out, " ", size - strlen(out) - 1);
    strncat(out, tok[k], size - strlen(out) - 1);
  }
  // «™» read as the letters TM stuck to a word («BloodborneTM», «TEKKENTM8», «Need for SpeedTM Unbound»; 2026-11-11):
  // the word «TM» alone («Tony Hawk's TM Pro Skater»), or TM ending a word of three letters or more, or before a digit
  // («ATM», «HTML» stay).
  for (char *p = out; (p = strstr(p, "TM"));) {
    char *w = p;
    while (w > out && w[-1] != ' ') w--;
    size_t before = (size_t)(p - w);
    bool ends = !p[2] || p[2] == ' ' || isdigit((unsigned char)p[2]) || ispunct((unsigned char)p[2]);
    if (!ends || (before && (before < 3 || !isalpha((unsigned char)p[-1]))) || (!before && w == out)) {
      p += 2;  // not a ™ (or the name's first word: «TM Racing»)
      continue;
    }
    if (!before) {  // the whole word: with the space before it
      char *from = w > out ? w - 1 : w;
      memmove(from, p + 2, strlen(p + 2) + 1);
      p = from;
    } else if (isdigit((unsigned char)p[2])) {
      p[0] = ' ';
      memmove(p + 1, p + 2, strlen(p + 2) + 1);
    } else {
      memmove(p, p + 2, strlen(p + 2) + 1);
    }
  }
}

#include "trace.h"
#include "rejection_capture.inc"
#include "home_name_stability.inc"

static bool lib_name_is(const Image *im, int col, int top, const char *title, char *seen, size_t size) {
  int x = 172 + col * 320;
  const Box B[] = {{x + 8, top + 246, x + 292, top + 292}, {x + 8, top + 240, x + 292, top + 298},
                   {x + 4, top + 250, x + 296, top + 288}};
  return read_exact(im, B, 3, title, seen, size);
}

// --- the search -------------------------------------------------------------------------------------------------------

// rp opens whatever title it is asked for: it assumes nothing about the console or what runs on it (the user's rule,
// 2026-11-11). Which titles to open is the caller's decision.

#include "home_tab.inc"

// Holding PS goes to the home screen from an app in front (EglantinePS5), the libraries (also from their tabs and
// with the control center over them), a title's page, the top bar and the control center (measured 2026-11-11 with
// 1200 ms and with 650 ms), leaving the row selected; GO_HOME does not leave the library. Checked with the tabs
// in view; if not, ○ closes whatever is on top and PS is held again. Returns 0, or -1 after three tries.
static int go_home_then(uint32_t early_tab);
static int go_home(void) { return go_home_then(0); }

// early_tab (RP_R1 for Media, RP_L1 for Games, or 0): pressed 3 times fast right after the PS hold, while the home
// screen draws, so the tab is already the right one once the tabs are read (the user's idea, 2026-11-12: Media is
// always to the right of Games). Pressing it on its own tab changes nothing, so extra ones are harmless, and so are
// the ones the console misses while it is still drawing: home_and_tab presses it once more anyway.
static int go_home_then(uint32_t early_tab) {
  Action a;
  memset(&a, 0, sizeof(a));
  a.kind = ACT_PRESS;
  a.buttons = RP_PS;
  a.repeat = 1;
  const char *h = getenv("RP_HOME_HOLD_MS"), *w = getenv("RP_HOME_SETTLE_MS");  // to measure other values
  // The long press starts at 450 ms on 10.20 (measured with the harness); 650 ms leaves 200 ms of margin, and with
  // 300 ms after it the home screen is up at the first check from every state tried (2026-11-11).
  a.hold_ms = h && atoi(h) > 0 ? atoi(h) : 650;
  int settle = w && atoi(w) >= 0 && *w ? atoi(w) : 300;
  PLAN("mantener PS %d ms para volver al inicio desde donde esté (no sé qué hay en pantalla) y comprobarlo leyendo "
       "las pestañas «Juegos / Multimedia»", a.hold_ms);
  for (int tries = 0; tries < 3 && !S.quit && !interrupted; tries++) {
    if (tries) {
      PLAN("no veo las pestañas: ○ para cerrar lo que haya encima y PS otra vez (intento %d de 3)", tries + 1);
      tap(RP_CIRCLE, 1);
      sleep_ms(600);
    }
    do_press(&a);
    if (early_tab && !tries) {
      Action t;
      memset(&t, 0, sizeof(t));
      t.kind = ACT_PRESS;
      t.buttons = early_tab;
      t.repeat = 3;
      t.hold_ms = t.gap_ms = 40;  // ~200 ms for the three: only one has to land
      PLAN("3 %s rápidos para que el inicio ya esté en %s cuando lea las pestañas", early_tab == RP_R1 ? "R1" : "L1",
           early_tab == RP_R1 ? "Multimedia" : "Juegos");
      do_press(&t);
    }
    sleep_ms(settle);
    // A game in front that forbids Remote Play hides the screen (cantdisplay_cb); home lifts it: wait for the
    // console to say so before reading anything (up to 3 s).
    if (S.prohibited) {
      ESTOY("la pantalla estaba prohibida para Remote Play: espero que la consola la muestre de nuevo");
      if (!wait_for(display_allowed, 3000)) say("la consola todavía no deja mostrar la pantalla");
    }
    for (int i = 0; i < 8; i++) {  // the home screen draws in 1-2 s
      if (home_in_view()) {
        ESTOY("en el inicio (veo las pestañas)");
        return 0;
      }
      sleep_ms(300);
    }
  }
  fprintf(stderr, "rp: no pude volver a la pantalla de inicio\n");
  return -1;
}

// The name asked for, exact, on separate pictures: two exact readings out of up to four pictures 200 ms apart (`first`
// counts the one already made). where: 1 home row, 2 library (the selection must stay in column `col`).
static bool confirm_name_context(const char *title, int where, int col, bool first, int category,
                                 uint64_t baseline, bool moved, double deadline) {
  const char *trace_stage = where == 1 ? "selection_row" : "selection_library";
  bool stable_home_name = where == 1 && home_name_uses_stability(category, title);
  if (stable_home_name && deadline <= 0) deadline = home_name_deadline(category, title);
  int good = first ? 1 : 0;
  for (int i = 0; i < 4 && good < 2 && !S.quit && !interrupted; i++) {
    if (stable_home_name && elapsed() >= deadline) {
      home_name_unavailable = true;
      RP_TRACE_EVENT(trace_stage, "unconfirmed", (unsigned)good);
      return false;
    }
    sleep_ms(200);
    Image im;
    if ((stable_home_name ? nav_capture_fresh(&im, deadline) : nav_capture(&im))) {
      if (stable_home_name) home_name_unavailable = true;
      RP_TRACE_EVENT(trace_stage, "fresh_frame_timeout", (unsigned)good);
      return false;
    }
    char seen[256] = "";
    bool ok;
    if (where == 1) {
      ok = home_name_is(&im, title, category, baseline, moved, deadline, seen, sizeof(seen));
      if ((stable_home_name && elapsed() >= deadline) || home_name_unavailable) {
        home_name_unavailable = true;
        frame_free(&im);
        return false;
      }
    } else {
      int c = -1, top = 0;
      bool focus_found = find_focus(&im, &c, &top);
      ok = focus_found && c == col && lib_name_is(&im, c, top, title, seen, sizeof(seen));
      if (!focus_found) {
        RP_TRACE_EVENT("selection_library", "focus_missing", (unsigned)good);
      } else if (!ok) {
        RP_TRACE_EVENT("selection_library", "ocr_mismatch", (unsigned)good);
      }
    }
    // This routine only runs while confirming the requested selected title; keep it above unrelated later frames.
    if (ok) rp_remember_exact_target(&im);
    else rp_remember_rejected_candidate(&im);
    frame_free(&im);
    say("confirmación: «%s»%s", seen, ok ? " (exacto)" : "");
    if (ok) good++;
  }
  RP_TRACE_EVENT(trace_stage, good >= 2 ? "confirmed" : "unconfirmed", (unsigned)good);
  return good >= 2;
}

static bool confirm_name(const char *title, int where, int col, bool first) {
  return confirm_name_context(title, where, col, first, RP_CAT_GAME, 0, false, 0);
}

// Returns RP_SEARCH_CONFIRMED when the title is selected, RP_SEARCH_ABSENT when no candidate was seen,
// RP_SEARCH_UNCONFIRMED when a possible title was seen but its name could not be confirmed, or RP_SEARCH_ERROR.
// Not checked on the row: another installed title with the very same name elsewhere (the library check below does).
static int find_on_row(const Action *a) {
  bool unconfirmed = false;
  bool stable_home_name = home_name_uses_stability(a->category, a->title);
  // First a look at what the console left selected: often the title asked for (the last one opened goes first and
  // stays selected). Its name tells which title it is, not where it sits on the row, so anything else still
  // needs the walk to the start below. (The tile left of the first title is not the same picture on each tab, so it
  // does not tell either: measured on 2026-11-11.)
  {
    Image im;
    double name_deadline = stable_home_name ? home_name_deadline(a->category, a->title) : 0;
    if ((stable_home_name ? nav_capture_fresh(&im, name_deadline) : nav_capture(&im))) return -1;
    char seen[256];
    bool exact = home_name_is(&im, a->title, a->category, 0, false, name_deadline, seen, sizeof(seen));
    if (exact) rp_remember_exact_target(&im);
    else rp_remember_rejection_capture(&im);
    bool unavailable = home_name_unavailable;
    frame_free(&im);
    ESTOY("en la fila, sobre «%s»%s", seen, exact ? " (es el buscado, exacto)" : "");
    if (unavailable) return -1;
    if (exact) {
      PLAN("ya está seleccionado: confirmarlo en otra captura, sin mover nada");
      if (confirm_name_context(a->title, 1, 0, true, a->category, 0, false, name_deadline)) {
        ESTOY("sobre «%s» en la fila (confirmado en dos capturas)", a->title);
        return RP_SEARCH_CONFIRMED;
      }
      if (home_name_unavailable) return -1;
      unconfirmed = true;
      PLAN("no se confirmó: ir al principio de la fila como siempre");
    }
  }
  // The row's start, whatever was selected before (the console remembers it): the row holds about 13 tiles plus the
  // store and the library, so 18 moves always reach the store; one back to the right is the first title.
  PLAN("%d×← hasta la tienda, al principio de la fila (tiene ~13 títulos, la tienda y la biblioteca: así llego "
       "desde cualquier título) y 1×→ al primer título", ROW_MOVES);
  tap(RP_DPAD_LEFT, ROW_MOVES);
  sleep_ms(400);
  uint64_t baseline = 0;
  if (stable_home_name) {
    Image before_move;
    double baseline_deadline = home_name_deadline(a->category, a->title);
    if (nav_capture_fresh(&before_move, baseline_deadline)) return -1;
    baseline = home_name_roi_hash(&before_move);
    frame_free(&before_move);
  }
  tap(RP_DPAD_RIGHT, 1);
  sleep_ms(600);
  Image im;
  double name_deadline = stable_home_name ? home_name_deadline(a->category, a->title) : 0;
  if ((stable_home_name ? nav_capture_fresh(&im, name_deadline) : nav_capture(&im))) return -1;
  char seen[256];
  bool exact = home_name_is(&im, a->title, a->category, baseline, stable_home_name, name_deadline, seen, sizeof(seen));
  if (exact) rp_remember_exact_target(&im);
  else rp_remember_rejection_capture(&im);
  bool unavailable = home_name_unavailable;
  ESTOY("en el primer título de la fila: «%s»%s", seen, exact ? " (es el buscado, exacto)" : "");
  if (unavailable) { frame_free(&im); return -1; }
  uint64_t first_label = stable_home_name ? home_name_roi_hash(&im) : 0;
  if (!exact) PLAN("leer el arte de los otros mosaicos de la fila en esta misma captura");
  int found = exact ? 0 : -1;
  double best = 0;
  // One capture for the whole row: the other tiles only show their art, which sometimes carries the name.
  for (int k = 1; found < 0 && k <= 13; k++) {
    int x = 356 + (k - 1) * 114;
    if (x + 104 > REF_W) break;
    char *c = ocr_ref(&im, x, 126, x + 104, 232);
    double sc = title_score(a->title, c);
    if (c && *c) say("fila: mosaico %d «%s» (%.0f %%)", k, c, sc * 100);
    if (sc >= MATCH_MIN && sc > best) { best = sc; found = k; }
    free(c);
  }
  if (found == 0) rp_remember_exact_target(&im);
  else rp_remember_rejection_capture(&im);
  frame_free(&im);
  if (found < 0) {
    PLAN("ningún mosaico de la fila se parece a «%s»: buscarlo en la biblioteca", a->title);
    return unconfirmed ? RP_SEARCH_UNCONFIRMED : RP_SEARCH_ABSENT;
  }
  if (found > 0) {
    PLAN("el arte del mosaico %d se parece a «%s»: %d×→ hasta él y confirmar su nombre exacto", found, a->title, found);
    tap(RP_DPAD_RIGHT, found);
    sleep_ms(700);
    ESTOY("en el título %d de la fila (sin confirmar)", found + 1);
  } else {
    PLAN("confirmar el nombre exacto en otra captura");
  }
  uint64_t confirm_baseline = found > 0 ? first_label : baseline;
  if (!confirm_name_context(a->title, 1, 0, found == 0, a->category, confirm_baseline,
                            stable_home_name,
                            found == 0 ? name_deadline : (stable_home_name ? home_name_deadline(a->category, a->title) : 0))) {
    if (home_name_unavailable) return -1;
    PLAN("no pude confirmar el nombre exacto: buscarlo en la biblioteca");
    return RP_SEARCH_UNCONFIRMED;
  }
  ESTOY("sobre «%s», título %d de la fila (confirmado en dos capturas)", a->title, found + 1);
  return RP_SEARCH_CONFIRMED;
}

// ↓ to the next library row, then ← to its first title. A shorter last row leaves the selection on its last title,
// so a fixed 4×← ran past the first one into the library's side menu («Buscar» selected, the scan lost the grid;
// 2026-11-11): the ← come from the column it landed on. A ↓ that could not move leaves it in column 5 and 4×← go to
// the first title of the same row, which the caller tells from a new one.
static void down_to_row_start(void) {
  tap(RP_DPAD_DOWN, 1);
  sleep_ms(450);
  for (int retry = 0; retry < 10 && !S.quit && !interrupted; retry++) {
    if (retry) sleep_ms(300);
    Image im;
    int col = -1, top = 0;
    if (nav_capture(&im)) return;
    bool found = find_focus(&im, &col, &top);
    frame_free(&im);
    if (found) {
      if (col > 0) tap(RP_DPAD_LEFT, col);
      return;
    }
  }
}

// The end of the library list, without trusting the count it shows («13» was read as «B» twice on 2026-11-11). Past
// the last title the console does not stay put: → on the last one jumped to the row above, which happened to be the
// column rp expected, and rp went round the last two rows over and over. So after each move, did the selection land
// where it should (`idx`, reading order, from idx-1)? → keeps the row: the same height. ↓ (then 4×←) goes to a new
// row, which the grid scrolls to a height that varies (372 near the end of a 13-title list, 2026-11-11), so only the
// title tells: a ↓ that could not move leaves the first title of the same row, already read 5 titles back.
// `lib_names` holds the names read.
#define MAX_LIB 2000
static char lib_names[MAX_LIB][48];

static bool landed(int idx, int col, int top, int prev_top, const char *name) {
  if (idx <= 0) return col == 0;
  if (col != idx % 5 || idx >= MAX_LIB) return false;
  if (idx % 5) return abs(top - prev_top) <= 24;
  char n[48];
  norm_title(name, n, sizeof(n));
  return idx < 5 || !lib_names[idx - 5][0] || strcmp(n, lib_names[idx - 5]) != 0;
}

static void remember(int idx, const char *name) {
  if (idx >= 0 && idx < MAX_LIB) norm_title(name, lib_names[idx], sizeof(lib_names[idx]));
}

// The name (normalized) of the library title before (dir -1) or after (dir +1) the selected one (`idx` in reading
// order, its cover's top at `top`), and back to it. 1: read; 0: there is none after it (the end of the list: the
// selection jumped instead, see landed(), and rp comes back the way that jump allows); -1: it could not be read.
static int peek_neighbor(int idx, int dir, int top, char *name, size_t size) {
  int col = idx % 5, want = (idx + dir) % 5;
  PLAN("mirar el título %s (el %d) y volver", dir < 0 ? "anterior" : "siguiente", idx + dir + 1);
  if (dir < 0) { if (col) tap(RP_DPAD_LEFT, 1); else { tap(RP_DPAD_UP, 1); tap(RP_DPAD_RIGHT, 4); } }
  else { if (col < 4) tap(RP_DPAD_RIGHT, 1); else down_to_row_start(); }
  sleep_ms(450);
  name[0] = 0;
  int jumped = 0;  // 1: → went up a row (no title after it in this row); 2: ↓ did not move (no row below)
  for (int r = 0; r < 4 && !name[0] && !jumped && !S.quit && !interrupted; r++) {
    if (r) sleep_ms(300);
    Image im;
    if (nav_capture(&im)) break;
    int c = -1, t = 0;
    char seen[256] = "";
    if (find_focus(&im, &c, &t)) {
      lib_name_is(&im, c, t, "", seen, sizeof(seen));  // no name equals "": reads every box, keeps the first text
      char n[48];
      norm_title(seen, n, sizeof(n));
      if (dir > 0 && col < 4 && abs(t - top) > 24) jumped = 1;
      else if (dir > 0 && col == 4 && c == 0 && idx >= 4 && lib_names[idx - 4][0] && !strcmp(n, lib_names[idx - 4]))
        jumped = 2;
      else if (c == want) norm_title(seen, name, size);
    }
    frame_free(&im);
  }
  if (jumped == 1) {
    ESTOY("→ saltó a la fila de arriba: no hay título después del %d", idx + 1);
    tap(RP_DPAD_DOWN, 1);  // back down: the nearest tile of the shorter row below is the last one
  } else if (jumped == 2) {
    ESTOY("↓ no bajó: no hay fila después de la del título %d", idx + 1);
    tap(RP_DPAD_RIGHT, 4);
  } else if (dir < 0) {
    if (col) tap(RP_DPAD_RIGHT, 1); else down_to_row_start();
  } else {
    if (col < 4) tap(RP_DPAD_LEFT, 1); else { tap(RP_DPAD_UP, 1); tap(RP_DPAD_RIGHT, 4); }
  }
  sleep_ms(450);
  return jumped ? 0 : name[0] ? 1 : -1;
}

// A library title read exactly once: sure only if a second picture reads it too, the titles beside it have other
// names (in name order, a same-name title would be beside it; one misread by a letter or two counts as the same), and
// the selection is still on it at the end. Otherwise an error, and nothing more is pressed.
static int settle_match(const char *title, int idx, int col, int top, bool by_name) {
  PLAN("«%s» leído exacto en el título %d: confirmarlo en otra captura, leer el de antes y el de después para "
       "descartar otro con el mismo nombre, volver y confirmarlo otra vez", title, idx + 1);
  if (!confirm_name(title, 2, col, true)) {
    fprintf(stderr, "rp: leí «%s» una vez y no se confirmó en otra imagen: no lo doy por seguro\n", title);
    return -1;
  }
  char me[160], prev[160] = "", next[160] = "";
  norm_title(title, me, sizeof(me));
  if (idx > 0 && peek_neighbor(idx, -1, top, prev, sizeof(prev)) != 1) {
    fprintf(stderr, "rp: no pude leer el título anterior a «%s» para descartar otro con el mismo nombre\n", title);
    return -1;
  }
  // The one after it, unless it is the last: found by trying (the count on screen is not trusted, see landed()).
  if (peek_neighbor(idx, +1, top, next, sizeof(next)) < 0) {
    fprintf(stderr, "rp: no pude leer el título siguiente a «%s» para descartar otro con el mismo nombre\n", title);
    return -1;
  }
  say("biblioteca: vecinos «%s» y «%s»", prev, next);
  if ((prev[0] && name_similarity(me, prev) >= MATCH_MIN) || (next[0] && name_similarity(me, next) >= MATCH_MIN)) {
    fprintf(stderr, "rp: al lado de «%s» hay otro título con el mismo nombre o casi: no puedo asegurar cuál es\n", title);
    return -1;
  }
  if (!by_name && ((prev[0] && strcmp(prev, me) > 0) || (next[0] && strcmp(me, next) > 0))) {
    fprintf(stderr, "rp: la biblioteca no está en orden por nombre junto a «%s»: no puedo descartar otro título con el "
                    "mismo nombre\n", title);
    return -1;
  }
  if (!confirm_name(title, 2, col, false)) {
    fprintf(stderr, "rp: al volver, la selección ya no está en «%s»\n", title);
    return -1;
  }
  ESTOY("sobre «%s», título %d de la biblioteca (confirmado; los vecinos tienen otros nombres)", title, idx + 1);
  return 1;
}

// The numbers a library count could be, read after the last colon of the header: every character there is a digit,
// so letters are digits the OCR misread. «B» is 8 or «13» run together; the rest have one reading. Returns how many
// (up to COUNT_CANDS, distinct, 1..2000), 0 when nothing there looks like a number.
#define COUNT_CANDS 8
static int lib_count[COUNT_CANDS], lib_count_n;  // the last library's possible counts (see enter_library)

static int count_candidates(const char *text, int out[COUNT_CANDS]) {
  const char *s = text ? strrchr(text, ':') : NULL;
  if (!s) return 0;
  char alt[4][16] = {"", "", "", ""};
  int na = 1;
  for (s++; *s; s++) {
    const char *d = NULL, *d2 = NULL;
    if (isdigit((unsigned char)*s)) { static char one[2]; one[0] = *s; one[1] = 0; d = one; }
    else if (strchr("OoDQU", *s)) d = "0";
    else if (strchr("Il|i!", *s)) d = "1";
    else if (strchr("Zz", *s)) d = "2";
    else if (*s == 'A') d = "4";
    else if (strchr("Ss", *s)) d = "5";
    else if (strchr("Gb", *s)) d = "6";
    else if (*s == 'T') d = "7";
    else if (strchr("gq", *s)) d = "9";
    else if (*s == 'B') { d = "8"; d2 = "13"; }
    else if (*s == ' ' && !alt[0][0]) continue;  // spaces before the number
    else break;                                    // the number ended
    int base = na;
    if (d2 && na * 2 <= 4) {
      for (int i = 0; i < base; i++) { snprintf(alt[na], sizeof(alt[na]), "%s%s", alt[i], d2); na++; }
    }
    for (int i = 0; i < base; i++) strncat(alt[i], d, sizeof(alt[i]) - strlen(alt[i]) - 1);
  }
  int n = 0;
  for (int i = 0; i < na; i++) {
    int v = alt[i][0] ? atoi(alt[i]) : 0;
    bool dup = false;
    for (int j = 0; j < n; j++) dup |= out[j] == v;
    if (v >= 1 && v <= 2000 && !dup && n < COUNT_CANDS) out[n++] = v;
  }
  return n;
}

// From the home row (its tab chosen) into the library, on «Instalado», its first title selected. `total`: how many
// titles it says it has (500 when that cannot be read: the end of the list is found by other means); `by_name`: it
// says it is in name order. Returns 0, or -1.
// The tip the console shows the first times in the library: a blue bubble by the search icon, «Busca juegos en tu
// biblioteca.» with «✕ Entendido» (2026-11-11, after the add-on was installed anew). It holds the focus and dims the
// grid, so the scan found no selection. Measured: one blue (31,107,197) over 77 % of x 152-521, y 285-415.
// The console's own blue, ±10 on each channel: a blue cover on the first title must not pass for the tip (that would
// press ✕ on a title). And at any height beside the icons on the left (y 250-560: the tip points at the search icon
// in Games; in Media, not seen yet, it could point at another one): a band of 120 px with that blue over half of it.
static bool tip_blue(const uint8_t *p) {
  return abs(p[0] - 31) <= 10 && abs(p[1] - 107) <= 10 && abs(p[2] - 197) <= 10;
}

static bool library_tip(const Image *im) {
  if (im->w < 530 || im->h < 560) return false;
  for (int y0 = 250; y0 + 120 <= 560; y0 += 15) {
    int blue = 0, all = 0;
    for (int y = y0 + 5; y < y0 + 115; y += 3)
      for (int x = 165; x < 510; x += 3, all++) blue += tip_blue(im->rgb + ((size_t)y * im->w + x) * 3);
    if (all && blue * 2 > all) return true;
  }
  return false;
}

// ✕ on «Entendido» while the tip is there (up to 2 times). 1 when it was there and is gone, 0 when there was none,
// -1 on error or when it stays.
static int dismiss_library_tip(void) {
  bool seen = false;
  for (int i = 0; i < 3 && !S.quit && !interrupted; i++) {
    Image im;
    if (nav_capture(&im)) return -1;
    bool tip = library_tip(&im);
    frame_free(&im);
    if (!tip) return seen ? 1 : 0;
    if (i == 2) break;
    seen = true;
    ESTOY("la biblioteca muestra el aviso «Busca juegos en tu biblioteca»: ✕ en «Entendido»");
    tap(RP_CROSS, 1);
    sleep_ms(700);
  }
  fprintf(stderr, "rp: el aviso de la biblioteca no se cerró\n");
  return -1;
}

static int enter_library(int *total, bool *by_name) {
  PLAN("%d×→ hasta el mosaico de la biblioteca (cierra la fila), ↓ para entrar, ○ a sus pestañas, ← a «Instalado» y "
       "↓ al primer título (la biblioteca recuerda su pestaña y dónde quedó)", ROW_MOVES);
  tap(RP_DPAD_RIGHT, ROW_MOVES);  // the library tile closes the row
  sleep_ms(700);
  tap(RP_DPAD_DOWN, 1);    // into the library
  sleep_ms(1600);
  // Its tip, if it shows on entering (it takes the presses until closed).
  if (dismiss_library_tip() < 0) return -1;
  for (int pass = 0; pass < 2; pass++) {
    // The library remembers its tab and scroll: ○ up to the tabs, ← to "Instalado", ↓ to its first title.
    tap(RP_CIRCLE, 1);
    sleep_ms(700);
    tap(RP_DPAD_LEFT, 1);
    sleep_ms(1300);
    tap(RP_DPAD_DOWN, 1);
    sleep_ms(900);
    // The tip can also show up now: closed, the same moves once more.
    int tip = dismiss_library_tip();
    if (tip < 0) return -1;
    if (!tip) break;
    PLAN("cerré el aviso: otra vez ○, ← a «Instalado» y ↓ al primer título");
  }

  Image im;
  if (nav_capture(&im)) return -1;
  // "Almacenamiento de la consola: 53" (other words in another language): after the colon there is always a number,
  // how many titles the list has. So letters there are digits the OCR misread (the user's idea, 2026-11-11: Windows'
  // OCR read «13» as «B» twice). Three boxes, each giving the numbers it could mean; the ones every box allows are
  // kept. One left: the count. Several («B» is 8 or 13): unknown for moving around, but the end of the scan must be
  // one of them.
  static const Box HDR[] = {{160, 252, 900, 294}, {160, 246, 900, 300}, {164, 254, 760, 292}};
  int cand[COUNT_CANDS], nc = -1;  // -1: no box read a number yet
  for (int b = 0; b < 3; b++) {
    char *hdr = ocr_ref(&im, HDR[b].x1, HDR[b].y1, HDR[b].x2, HDR[b].y2);
    int got[COUNT_CANDS], ng = count_candidates(hdr, got);
    say("biblioteca: encabezado «%s» → %d lectura(s)%s%d", hdr ? hdr : "", ng, ng ? ", la primera " : "", ng ? got[0] : 0);
    free(hdr);
    if (!ng) continue;
    if (nc < 0) { memcpy(cand, got, sizeof(got)); nc = ng; continue; }
    int keep = 0;
    for (int i = 0; i < nc; i++)
      for (int j = 0; j < ng; j++)
        if (cand[i] == got[j]) { cand[keep++] = cand[i]; break; }
    nc = keep;
  }
  int n = nc == 1 ? cand[0] : 0;
  lib_count_n = nc > 0 ? nc : 0;
  memcpy(lib_count, cand, sizeof(cand));
  // "Ordenar por: Nombre (A-Z)": titles with the same name sit side by side, so checking the neighbors is enough. The
  // app library shows no order; its titles were in name order (2026-11-11), which settle_match() checks around a match.
  char *ord = ocr_ref(&im, 1400, 250, 1780, 300);
  *by_name = title_score("Nombre", ord) >= MATCH_MIN || title_score("Name", ord) >= MATCH_MIN;
  say("biblioteca: orden «%s»%s", ord ? ord : "", *by_name ? " (por nombre)" : "");
  free(ord);
  frame_free(&im);
  *total = n <= 0 || n > 2000 ? 500 : n;
  if (*total == 500)
    ESTOY("en la biblioteca, «Instalado», primer título; no sé cuántos títulos tiene, %s",
          *by_name ? "ordenados por nombre" : "sin orden a la vista");
  else
    ESTOY("en la biblioteca, «Instalado», primer título; dice que tiene %d títulos, %s", *total,
          *by_name ? "ordenados por nombre" : "sin orden a la vista");
  return 0;
}

// A picture with the library selection found in it. The grid may still be scrolling, and a Raspberry Pi 4 (the
// add-on) lost it for more than 1.2 s mid-scan (2026-11-11): up to 10 tries, 300 ms apart. 0, or -1.
static int capture_focus(Image *im, int *col, int *top) {
  if (nav_capture(im)) return -1;
  for (int retry = 0; !find_focus(im, col, top); retry++) {
    frame_free(im);
    if (retry == 9) {
      fprintf(stderr, "rp: no encuentro la selección en la biblioteca\n");
      return -1;
    }
    sleep_ms(300);
    if (nav_capture(im)) return -1;
  }
  return 0;
}

// A name as three nearby boxes agree on it: two of the three the same (normalized) is one reading. Returns true with
// that text, or false with the longest one read (or "").
static bool consensus_read(const Image *im, const Box *B, char *out, size_t size) {
  char raw[3][256], nrm[3][256];
  for (int i = 0; i < 3; i++) {
    char *t = ocr_ref(im, B[i].x1, B[i].y1, B[i].x2, B[i].y2);
    clean_name(t, raw[i], sizeof(raw[i]));
    free(t);
    norm_title(raw[i], nrm[i], sizeof(nrm[i]));
  }
  for (int i = 0; i < 3; i++)
    for (int j = i + 1; j < 3; j++)
      if (nrm[i][0] && !strcmp(nrm[i], nrm[j])) { snprintf(out, size, "%s", raw[i]); return true; }
  int best = 0;
  for (int i = 1; i < 3; i++)
    if (strlen(nrm[i]) > strlen(nrm[best])) best = i;
  snprintf(out, size, "%s", raw[best]);
  return false;
}

// A w x h piece of `im` at (x, y), copied into `out`. 0, or -1 when it does not fit.
static int crop_image(const Image *im, int x, int y, int w, int h, Image *out) {
  memset(out, 0, sizeof(*out));
  if (x < 0 || y < 0 || x + w > im->w || y + h > im->h) return -1;
  out->rgb = malloc((size_t)w * h * 3);
  if (!out->rgb) return -1;
  out->w = w;
  out->h = h;
  for (int r = 0; r < h; r++)
    memcpy(out->rgb + (size_t)r * w * 3, im->rgb + ((size_t)(y + r) * im->w + x) * 3, (size_t)w * 3);
  return 0;
}

static int write_image(const Image *im, const char *path) {
  dump_later(im, path);  // in the background (see dump_later)
  return 0;
}

// How different two pictures of a selected cover are: the inside of the cover (8 px in from each side, clear of the
// border that pulses), as luma averaged over 4x4 blocks (video compression noise cancels out), mean absolute
// difference, 0..255. Both are covers as write_cover() saves them, or the same box in a capture (`ax`, `ay`).
#define CMP_CELL 4
static double cover_diff(const Image *a, int ax, int ay, const Image *b, int bx, int by) {
  const int s = 296, in = 8, n = (s - 2 * in) / CMP_CELL;
  double sum = 0;
  for (int cy = 0; cy < n; cy++)
    for (int cx = 0; cx < n; cx++) {
      long la = 0, lb = 0;
      for (int y = 0; y < CMP_CELL; y++)
        for (int x = 0; x < CMP_CELL; x++) {
          int px = in + cx * CMP_CELL + x, py = in + cy * CMP_CELL + y;
          la += luma_at(a, ax + px, ay + py);
          lb += luma_at(b, bx + px, by + py);
        }
      sum += labs(la - lb) / (double)(CMP_CELL * CMP_CELL);
    }
  return sum / (n * n);
}

// A capture of the library once the selection is still: the console fades in the selected tile's background, so a
// title with a see-through icon looked gray in one capture and black in another (VLC: 30 apart where the same title
// is usually under 1; 2026-11-11). Captures 150 ms apart until two in a row are the same (under 1.5), up to 8.
// 0, or -1 (as capture_focus). settle_from starts from a capture already in `im` (with its col and top).
static int settle_from(Image *im, int *col, int *top) {
  for (int i = 0; i < 8; i++) {
    sleep_ms(150);
    Image next;
    int c = -1, t = 0;
    if (capture_focus(&next, &c, &t)) { frame_free(im); return -1; }
    bool still = c == *col && abs(t - *top) <= 2 &&
                 cover_diff(im, 172 + *col * 320, *top, &next, 172 + c * 320, t) < 1.5;
    frame_free(im);
    *im = next;
    *col = c;
    *top = t;
    if (still) return 0;
  }
  say("biblioteca: la selección no se quedó quieta; sigo con la última captura");
  return 0;
}

static int capture_settled(Image *im, int *col, int *top) {
  if (capture_focus(im, col, top)) return -1;
  return settle_from(im, col, top);
}

// Names the user corrected (RP_NAMES, kept by the add-on): <cat>-<id>.png, the title as it looks selected, with its
// name in <cat>-<id>.name. A title gets that name when its picture matches one of them (under PIC_SAME) and no
// picture of another name comes close (all others over PIC_OTHER): the same test as opening by place. True with the
// name in `out`.
#define PIC_SAME 8.0
#define PIC_OTHER 20.0
static int load_picture(const char *path, Image *im);

// Whether the selected title is one an earlier scan found without the Options menu («Galería multimedia»: 8 s of
// waiting for a menu that never opens). The scan leaves those as <cat>-nomenu-NNN.png in RP_COVERS; the picture must
// match one of them (under PIC_SAME, as opening by place).
static bool known_no_menu(const char *dir, const char *cat, const Image *im, int col, int top) {
  DIR *d = opendir(dir);
  if (!d) return false;
  char prefix[64], path[700];
  snprintf(prefix, sizeof(prefix), "%s-nomenu-", cat);
  size_t pl = strlen(prefix);
  bool found = false;
  for (struct dirent *e; !found && (e = readdir(d));) {
    size_t l = strlen(e->d_name);
    if (l < pl + 4 || strncmp(e->d_name, prefix, pl) || strcmp(e->d_name + l - 4, ".png")) continue;
    snprintf(path, sizeof(path), "%s/%s", dir, e->d_name);
    Image ref;
    if (load_picture(path, &ref)) continue;
    found = cover_diff(im, 172 + col * 320, top, &ref, 0, 0) < PIC_SAME;
    frame_free(&ref);
  }
  closedir(d);
  return found;
}

static bool named_title(const Image *im, int x, int y, const char *cat, char *out, size_t size) {
  const char *dir = getenv("RP_NAMES");
  if (!dir || !*dir) return false;
  DIR *d = opendir(dir);
  if (!d) return false;
  char best_name[256] = "", path[700];
  double best = 1e9, other = 1e9;
  size_t cl = strlen(cat);
  for (struct dirent *e; (e = readdir(d));) {
    size_t l = strlen(e->d_name);
    if (l < cl + 6 || strncmp(e->d_name, cat, cl) || e->d_name[cl] != '-' || strcmp(e->d_name + l - 4, ".png")) continue;
    snprintf(path, sizeof(path), "%s/%s", dir, e->d_name);
    Image ref;
    if (load_picture(path, &ref)) continue;
    double diff = cover_diff(im, x, y, &ref, 0, 0);
    frame_free(&ref);
    char nm[256] = "";
    snprintf(path, sizeof(path), "%s/%.*s.name", dir, (int)(l - 4), e->d_name);
    FILE *f = fopen(path, "r");
    if (!f) continue;
    if (!fgets(nm, sizeof(nm), f)) nm[0] = 0;
    fclose(f);
    nm[strcspn(nm, "\r\n")] = 0;
    if (!nm[0]) continue;
    if (diff < best) {
      char a[160], b[160];
      norm_title(nm, a, sizeof(a));
      norm_title(best_name, b, sizeof(b));
      if (best_name[0] && strcmp(a, b)) other = best;  // the old best is another title: it is the runner-up now
      best = diff;
      snprintf(best_name, sizeof(best_name), "%s", nm);
    } else {
      char a[160], b[160];
      norm_title(nm, a, sizeof(a));
      norm_title(best_name, b, sizeof(b));
      if (strcmp(a, b) && diff < other) other = diff;  // pictures of the same name don't compete
    }
  }
  closedir(d);
  if (!best_name[0] || best >= PIC_SAME || other <= PIC_OTHER) return false;
  snprintf(out, size, "%s", best_name);
  return true;
}

static void json_str(FILE *f, const char *s) {
  fputc('"', f);
  for (const unsigned char *p = (const unsigned char *)s; *p; p++) {
    if (*p == '"' || *p == '\\') fprintf(f, "\\%c", *p);
    else if (*p < 0x20) fprintf(f, "\\u%04x", *p);
    else fputc(*p, f);
  }
  fputc('"', f);
}

// --- the Information page of each title (the user's design, 2026-11-11) ---------------------------------------------
//
// The name under a library cover sits on its art (white on white for Y2JB: Tesseract read «You IUB!» on the Pi).
// Options on a library title, then its second to last item, «Información»: the menu neither wraps down nor up, so
// 8×↓ ends on the last item and ↑ on the one before, whatever the title's menu holds. That page shows the name big on
// a plain background (x 628, y 195-245) and a larger clean cover (172-532 x 186-546). Its rows (version, size...)
// change with the title, so they are not read (fixed boxes read «3710 M» for «371.0 MB», or nothing). ○ goes
// back to the library with the same title selected (all measured on the Pro, 10.20, Spanish; 2026-11-11).
#define INFO_COVER_X 172
#define INFO_COVER_Y 186
#define INFO_COVER_S 360
// Wide: long names run past x 1450 («Grand Theft Auto III The Definitive Editi(», 2026-11-11). The controller icons
// that show up at the top right for a moment are symbols, which clean_name drops.
static const Box INFO_NAME[3] = {{620, 185, 1880, 255}, {625, 180, 1860, 262}, {630, 190, 1840, 250}};

// The name's boxes fitted to its text: Windows OCR read nothing in a 1260 px box holding a short name («Hades», 7
// titles of 53; 2026-11-11), and with 4 px of margin made up a leading «I» («Ilt Takes Two»). Where the name starts
// and ends: the columns with at least 2 near-white pixels in its row. The margins were measured on those pages.
// Nothing found: the wide boxes.
static int fit_name_boxes(const Image *im, Box out[3]);

// Whether a reading fills the white text it came from: Windows OCR dropped «F1®» from «F1® 25» in every box and
// size, and the three boxes agreed on «25» (2026-11-11). The name's letters measured 20-26 px each (Hades 119 px for
// 5, It Takes Two 242 for 12, WWE 2K26 211 for 8); under 60 % or over 170 % of the white width, not certain.
static bool fills_width(const char *name, int width) {
  if (width <= 0) return true;
  size_t n = 0;
  for (const unsigned char *p = (const unsigned char *)name; *p; p++)
    if ((*p & 0xc0) != 0x80) n++;  // characters, not UTF-8 bytes
  double want = n * 21.0;
  return want >= 0.6 * width && want <= 1.7 * width;
}

// Returns the width of the white text found (0: none, the wide boxes).
static int fit_name_boxes(const Image *im, Box out[3]) {
  int l = -1, r = -1;
  for (int x = 600; x < 1880; x++) {
    int n = 0;
    for (int y = 185; y < 256 && n < 2; y++) n += luma_at(im, x, y) > 190;
    if (n >= 2) {
      if (l < 0) l = x;
      r = x;
    }
  }
  static const int ML[3] = {12, 18, 10}, MR[3] = {20, 30, 14};
  for (int k = 0; k < 3; k++) {
    out[k] = INFO_NAME[k];
    if (l < 0) continue;
    out[k].x1 = l - ML[k];
    out[k].x2 = r + MR[k] < REF_W ? r + MR[k] : REF_W;
  }
  return l < 0 ? 0 : r - l + 1;
}
static const Box INFO_HEAD = {90, 70, 700, 140};     // «Información»: the page's title


typedef struct {
  Image page[2];  // two captures of the page, 250 ms apart
  char name[256];
  bool certain;   // both captures read the same name, three boxes agreeing on each
  bool label;     // no Information page: the name was read off the library, no pages to read
  // A name the user corrected wins over the OCR: the title as it looks selected (`sel`, 296x296) against the ones the
  // user named (named_title), in the reading thread too.
  const Image *sel;
  const char *cat;
  bool named;
  char named_as[128];
  bool reused;  // known from the scan before (prev_match): name and certainty taken from it, no page to read
} InfoJob;
static InfoJob info_jobs[MAX_LIB];
static int info_queued, info_done;
static bool info_stop;
static pthread_mutex_t info_mx = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t info_cv = PTHREAD_COND_INITIALIZER;
static Image info_head;  // the first page's title, as it looks: every other page must look the same there
static bool info_head_set;

// As landed(), without OCR (the names come later, from the reading thread): → keeps the height; after ↓ the title
// must not be the one 5 places back (a ↓ that could not move leaves the first title of the same row), told by its
// picture.
static bool landed_pic(int idx, int col, int top, int prev_top, const Image *im, const Image *sel) {
  if (idx <= 0) return col == 0;
  if (col != idx % 5 || idx >= MAX_LIB) return false;
  if (idx % 5) return abs(top - prev_top) <= 24;
  if (idx >= 5 && sel[idx - 5].rgb && cover_diff(im, 172 + col * 320, top, &sel[idx - 5], 0, 0) < PIC_SAME)
    return false;
  return true;
}

// The share (%) of the box's pixels that are near white (text) in one picture and not in the other.
static double white_diff(const Image *a, const Image *b, Box r) {
  long diff = 0, n = 0;
  for (int y = r.y1; y < r.y2; y++)
    for (int x = r.x1; x < r.x2; x++) {
      bool wa = luma_at(a, x, y) > 190, wb = luma_at(b, x, y) > 190;
      diff += wa != wb;
      n++;
    }
  return n ? 100.0 * diff / n : 100;
}

// ○ until the library's selection border shows again (a page, then perhaps the menu, close one at a time): a → sent
// while a page was still closing got lost (2026-11-11). 0, or -1 when the library does not come back. With `keep`,
// the capture that saw the library is left there (the first of the selected title's settled picture).
// The library with its selection border, in one of two looks 150 ms apart (the border pulses).
static bool library_in_view(void) {
  for (int look = 0; look < 2 && !S.quit && !interrupted; look++) {
    if (look) sleep_ms(150);
    Image im;
    int c = -1, top = 0;
    if (nav_capture(&im)) return false;
    bool b = find_focus(&im, &c, &top);
    frame_free(&im);
    if (b) return true;
  }
  return false;
}

static int back_to_library(Image *keep) {
  for (int press = 0; press < 3 && !S.quit && !interrupted; press++) {
    tap(RP_CIRCLE, 1);
    for (int t = 0; t < 10; t++) {
      sleep_ms(200);
      Image im;
      int c = -1, top = 0;
      if (nav_capture(&im)) return -1;
      bool back = find_focus(&im, &c, &top);
      if (back && keep) *keep = im;
      else frame_free(&im);
      if (back) return 0;
    }
  }
  fprintf(stderr, "rp: no volví a la biblioteca después de la página del título\n");
  return -1;
}

static size_t norm_len(const char *t) {
  char n[256];
  norm_title(t ? t : "", n, sizeof(n));
  return strlen(n);
}

// The Options menu's selected item is framed: the frame's top edge is a gray line (~105 over a ~30 panel) at least
// 400 px long, and nothing else on the library screen makes one (measured on Hades, 2026-11-11: 520 px from x 908,
// the frame 81 px tall; none with the menu closed). True with the frame's left, top and width.
// Over the stream the frame comes blurred and broken, and dimmer where the art behind the menu is lighter (its top
// edge 391 px at most in one row, its sides 55-75; 2026-11-11). So it is found by local contrast, not by brightness:
// the top edge brighter than 4 px above and below (3 rows merged, gaps up to 8 px), at least 380 px long, and only
// with the frame's two sides under its ends, brighter than 4 px left and right in 80 % of the rows (a row of the
// menu's text has no sides).
#define FRAME_T 16
static bool frame_edge(const Image *im, int x, int y) {
  for (int yy = y; yy < y + 3; yy++) {
    int a = luma_at(im, x, yy - 4), b = luma_at(im, x, yy + 4);
    if (luma_at(im, x, yy) - (a > b ? a : b) > FRAME_T) return true;
  }
  return false;
}

// A side is compared with the frame's inside only (`in`: +1 for the left side, -1 for the right): just outside the
// left one there can be a light cover (2026-11-11, the menu of 007 First Light).
static bool frame_side(const Image *im, int x, int y, int in) {
  int hits = 0;
  for (int yy = y + 8; yy < y + 74; yy++) {
    bool b = false;
    for (int xx = x - 3; xx <= x + 3 && !b; xx++) b = luma_at(im, xx, yy) - luma_at(im, xx + 4 * in, yy) > FRAME_T;
    hits += b;
  }
  return hits >= 53;  // 80 % of 66
}

// The frame's bottom edge: a row 76-86 px under the top one whose edge covers 80 % of x1..x2.
static bool frame_bottom(const Image *im, int x1, int x2, int y) {
  for (int yy = y + 76; yy <= y + 86; yy++) {
    int n = 0;
    for (int xx = x1; xx <= x2; xx++) n += frame_edge(im, xx, yy);
    if (n >= 0.8 * (x2 - x1 + 1)) return true;
  }
  return false;
}

// Strict on purpose: joining pieces of edge up to 200 px apart (to catch a frame whose top edge fades over light
// art) gave 134 frames that were not there in 1710 saved pictures (2026-11-11). As it is: none in those, and every
// real one read right. open_menu covers a frame it does not see.
static bool menu_focus(const Image *im, int *x, int *y, int *w) {
  for (int yy = 140; yy < REF_H - 80; yy++) {
    int start = -1, last = -1;
    for (int xx = 0; xx <= REF_W; xx++) {
      bool bright = xx < REF_W && frame_edge(im, xx, yy);
      if (bright) {
        if (start < 0) start = xx;
        last = xx;
        continue;
      }
      if (start >= 0 && (xx - last > 8 || xx == REF_W)) {
        // The line can run on into the panel's own edge (to 1035 where the frame ends at 1010, 2026-11-11): each
        // side is looked for within 40 px of its end.
        int ls = -1, rs = -1;
        for (int k = 0; k <= 40 && ls < 0 && last - start + 1 >= 380; k++)
          if (frame_side(im, start + k, yy, 1)) ls = start + k;
        for (int k = 0; k <= 40 && rs < 0 && last - start + 1 >= 380; k++)
          if (frame_side(im, last - k, yy, -1)) rs = last - k;
        // One side can fade over a light cover behind the see-through menu (19 of 66 rows, 2026-11-11): then the
        // frame's bottom edge must be there too, 76-86 px below, as long (a row of text has neither).
        if ((ls >= 0) != (rs >= 0) && frame_bottom(im, start, last, yy)) {
          if (ls < 0) ls = start;
          if (rs < 0) rs = last;
        }
        if (ls >= 0 && rs >= 0 && rs - ls + 1 >= 380) {
          *x = ls;
          *y = yy;
          *w = rs - ls + 1;
          return true;
        }
        start = -1;
      }
    }
  }
  return false;
}

// The framed item's text, read in a box fitted to it: Windows OCR read nothing of «Jugar» in the frame's 527 px
// (2026-11-11), as with short names on the Information page (see fit_name_boxes). Caller frees.
static char *menu_item_text(const Image *im, int x, int y, int w) {
  int l = -1, r = -1;
  // From 70 px left of the frame: with its left side faded the frame is found from where its edge shows, and the
  // text began before that («formaci6n», 2026-11-11).
  int from = x - 70 > 0 ? x - 70 : 0;
  for (int xx = from; xx < x + w - 10; xx++) {
    int n = 0;
    for (int yy = y + 15; yy < y + 66 && n < 2; yy++) n += luma_at(im, xx, yy) > 170;
    if (n >= 2) {
      if (l < 0) l = xx;
      r = xx;
    }
  }
  int y2 = y + 74 < REF_H ? y + 74 : REF_H;
  if (l < 0) return ocr_ref(im, x + 4, y + 6, x + w - 4, y2);
  return ocr_ref(im, l - 12 > from ? l - 12 : from, y + 6, r + 20 < x + w ? r + 20 : x + w, y2);
}

// Where the open menu's items are: the frame seen when it opened is on its first item, and the items are 72 px apart
// (306, 378, ... 738 measured, 2026-11-11). Its x comes ±25 px off, so rows are measured on the middle of it.
static struct {
  bool known;
  int x, w, y0;
} menu_geo;
// The selected title's column (set by the scan before Options; -1 unknown) and, per column, where a menu was seen.
static int menu_col = -1;
static int menu_x_by_col[5], menu_w_by_col[5];

// With the menu's columns known, the framed item is where a frame edge runs along them at y and again at y + 81 (the
// frame's top and bottom), clearly ahead of any other such pair (1.6 times, and over 0.6 of the 2 possible): the
// frame fades in places over light covers behind the see-through menu, which the whole-frame test (menu_focus) does
// not forgive, but not all of it. Rows are not taken from where the menu opened: it slides in, and 4 px off there
// put the next row's edge in the window (21 wrong rows of 462, 2026-11-11). Returns the frame's top, or -1.
static int menu_row(const Image *im, double *best_out) {
  static double cov[REF_H];
  int x1 = menu_geo.x + 60, x2 = menu_geo.x + menu_geo.w - 60;
  for (int y = 140; y < REF_H; y++) {
    int n = 0, all = 0;
    for (int xx = x1; xx <= x2; xx += 2, all++) n += frame_edge(im, xx, y);
    cov[y] = all ? (double)n / all : 0;
  }
  int best_y = -1;
  double best = 0;
  for (int y = 140; y + 81 < REF_H - 3; y++) {
    double s = cov[y] + cov[y + 81];
    if (s > best) {
      best = s;
      best_y = y;
    }
  }
  double second = 0;  // the best pair away from that one (more than 20 px)
  for (int y = 140; y + 81 < REF_H - 3; y++) {
    if (abs(y - best_y) <= 20) continue;
    double s = cov[y] + cov[y + 81];
    if (s > second) second = s;
  }
  if (best_out) *best_out = best;
  if (best_y < 0 || best < 0.6 || best < 1.6 * second) return -1;
  return best_y;
}

// The framed item of the open menu, read; NULL when no frame is seen. The frame moves with an animation: no frame or
// nothing read is looked at again, up to 4 times. Caller frees.
static char *read_focus(void) {
  char *t = NULL;
  for (int look = 0; look < 4 && (!t || !*t) && !S.quit && !interrupted; look++) {
    if (look) sleep_ms(120);
    free(t);
    t = NULL;
    Image im;
    int fx, fy, fw;
    if (nav_capture(&im)) return NULL;
    int ry = menu_geo.known ? menu_row(&im, NULL) : -1;
    if (ry >= 0) t = menu_item_text(&im, menu_geo.x, ry, menu_geo.w);
    else if (menu_focus(&im, &fx, &fy, &fw)) t = menu_item_text(&im, fx, fy, fw);
    frame_free(&im);
  }
  say("información: la opción marcada dice «%s»", t ? t : "(no veo el menú)");
  if (t && !*t) {
    free(t);
    t = NULL;
  }
  return t;
}

static bool same_item(const char *a, const char *b) {
  char na[256], nb[256];
  norm_title(a, na, sizeof(na));
  norm_title(b, nb, sizeof(nb));
  return na[0] && !strcmp(na, nb);
}

// The menu's last item in Spanish («Avisos sobre propiedad intelectual»), read even when cut («os sobre propiedad
// intelectual»). Any other reading at the bottom makes the scan walk down first, so another language costs time only.
static bool is_last_item(const char *t) {
  char n[256];
  norm_title(t, n, sizeof(n));
  return strstr(n, "propiedad") || strstr(n, "intelectual");
}

static void hold_button(uint32_t bits, int ms) {
  Action a;
  memset(&a, 0, sizeof(a));
  a.kind = ACT_PRESS;
  a.buttons = bits;
  a.repeat = 1;
  a.hold_ms = ms;
  do_press(&a);
}

static const char *const INFO_WORDS[] = {"Información", "Information", "Informações", "Informazioni", "Informationen",
                                         "Informacje", "Informatie", NULL};

static bool says_info(const char *t) {
  for (int k = 0; INFO_WORDS[k]; k++)
    if (t && title_score(INFO_WORDS[k], t) >= MATCH_MIN && norm_len(t) <= 14) return true;
  // Read cut on the left («formaci6n», 2026-11-11): no other item of the menu has «formaci» in it.
  char n[64];
  norm_title(t ? t : "", n, sizeof(n));
  return strstr(n, "formaci") && strlen(n) <= 14;
}

// Options, and whether its menu opened: only when its framed item is seen (the library's border dims before the menu
// shows, and once that was taken for an open menu: the moves went elsewhere and ✕ opened «Eliminar»'s dialog,
// 2026-11-11). 250 ms first for the menu's animation (the user's), then looks until 0.9 s. Two tries (a second Options
// while the menu still opens could close it, so not sooner); the time it took is logged to narrow the window.
static int open_menu(void) {
  for (int attempt = 0; attempt < 2; attempt++) {
    tap(RP_OPTIONS, 1);
    double t0 = elapsed();
    sleep_ms(250);
    while (elapsed() - t0 < 0.9 && !S.quit && !interrupted) {
      Image im;
      int fx, fy, fw;
      if (nav_capture(&im)) return -1;
      bool open = menu_focus(&im, &fx, &fy, &fw);
      frame_free(&im);
      if (open) {
        // It opens on its first item: where the rows are, for read_focus.
        menu_geo.known = true;
        menu_geo.x = fx;
        menu_geo.w = fw;
        menu_geo.y0 = fy;
        if (menu_col >= 0 && menu_col < 5) {
          menu_x_by_col[menu_col] = fx;
          menu_w_by_col[menu_col] = fw;
        }
        say("información: el menú de Options se ve a los %.0f ms (primera opción en y %d)", (elapsed() - t0) * 1000,
            fy);
        return 1;
      }
      sleep_ms(30);
    }
    // No frame seen. The frame can fade where the art behind the menu is light (with «Jugar» selected over Black
    // Myth Wukong, 2026-11-11), and a second Options then closed the open menu. So the library's selection border
    // decides: gone in two looks 100 ms apart (it only dims for a moment), the menu is over it.
    bool border = false;
    for (int look = 0; look < 2 && !border && !S.quit && !interrupted; look++) {
      if (look) sleep_ms(100);
      Image im;
      int c = -1, top = 0;
      if (nav_capture(&im)) return -1;
      border = find_focus(&im, &c, &top);
      frame_free(&im);
    }
    if (!border) {
      // Its columns from an earlier menu of a title in the same column (the menu opens beside the title, so its x
      // depends on the column; Killer Instinct's frame never showed in 4 tries, 2026-11-11); none yet: read_focus
      // looks for the whole frame.
      int c = menu_col >= 0 && menu_col < 5 ? menu_col : -1;
      menu_geo.known = c >= 0 && menu_w_by_col[c] > 0;
      if (menu_geo.known) {
        menu_geo.x = menu_x_by_col[c];
        menu_geo.w = menu_w_by_col[c];
      }
      say("información: no veo el recuadro del menú, pero la biblioteca perdió su borde: el menú está abierto%s",
          menu_geo.known ? " (su lugar, el de otro título de la misma columna)" : "");
      return 1;
    }
    say("información: el menú de Options no se abrió%s", attempt ? "" : "; pulso Options otra vez");
  }
  return 0;
}

// The selected title's Information page: two captures in `page`, then ○ back to the library (its first capture in
// `lib`, when 0). 0; 1 when the title has no Options menu (nothing else pressed); -1 when the page could not be
// reached (then ○ and nothing more). ✕ goes only on a menu item read as «Información», and the page must say so too.
static int open_info(Image page[2], Image *lib) {
  // Neither try opened the menu: a title without one (the scan allows one; see scan_library).
  int open = open_menu();
  if (open < 0) return -1;
  if (!open) {
    // A title without that menu: «Galería multimedia» (the system's media gallery) has none (2026-11-11). Options
    // there does nothing, so nothing else was pressed; the caller reads its name off the library instead.
    ESTOY("este título no tiene menú de Options: leo su nombre en la biblioteca");
    return 1;
  }
  bool ok = false;
  // Up to 4 tries (the user's, 2026-11-11: a ✕ got lost, or the item was read cut, and the scan stopped after 2).
  // Between tries ○ only when something is open: with the library in view a ○ leaves it.
  for (int attempt = 0; attempt < 4 && !ok; attempt++) {
    if (attempt) {
      say("información: no llegué a la página de Información (intento %d de 4); vuelvo a la biblioteca y repito "
          "desde Options", attempt);
      if (!library_in_view() && back_to_library(NULL)) return -1;
      int again = open_menu();
      if (again < 0) return -1;
      if (!again) {
        say("información: el menú de Options no volvió a abrirse");
        continue;
      }
    }
    // To the bottom by holding ↓ (the user's idea, 2026-11-11): the console repeats the move itself, so none gets lost
    // (of 8 quick presses only 4 arrived, on Tricky Towers), and the menu does not wrap. Measured there: held 400 ms
    // reached the 5th of 7 items, 600 the last; 800 for margin.
    hold_button(RP_DPAD_DOWN, 800);
    sleep_ms(300);
    // Then by reading only: ✕ goes on an item read as «Información» (a lost move once left «Eliminar» selected and ✕
    // opened its dialog, 2026-11-11). Not on the last item («Avisos sobre propiedad intelectual»): down one at a time
    // until «Información» or until the reading stops changing (the bottom); then up one at a time.
    char *item = read_focus();
    bool on_info = says_info(item);
    if (item && !on_info && !is_last_item(item)) {
      for (int k = 0; k < 8 && item && !on_info && !S.quit && !interrupted; k++) {
        tap(RP_DPAD_DOWN, 1);
        sleep_ms(300);
        char *n = read_focus();
        bool same = n && same_item(n, item);
        free(item);
        item = n;
        on_info = says_info(item);
        if (same) break;
      }
    }
    for (int k = 0; k < 8 && item && !on_info && !S.quit && !interrupted; k++) {
      tap(RP_DPAD_UP, 1);
      sleep_ms(300);
      char *n = read_focus();
      bool same = n && same_item(n, item);  // the top: nothing above
      free(item);
      item = n;
      on_info = says_info(item);
      if (same) break;
    }
    free(item);
    if (!on_info) continue;
    tap(RP_CROSS, 1);
    // The page's title, read every time (comparing its white text let «Eliminar»'s dialog pass, 2026-11-11).
    sleep_ms(300);
    for (int t = 0; t < 10 && !ok && !S.quit && !interrupted; t++) {
      if (t) sleep_ms(300);
      if (nav_capture(&page[0])) return -1;
      char *h = ocr_ref(&page[0], INFO_HEAD.x1, INFO_HEAD.y1, INFO_HEAD.x2, INFO_HEAD.y2);
      ok = says_info(h);
      say("información: el título de la página dice «%s»%s", h ? h : "", ok ? "" : ", todavía no");
      free(h);
      if (!ok) frame_free(&page[0]);
    }
  }
  if (!ok) {
    fprintf(stderr, "rp: no llegué a la página de Información del título en 4 intentos\n");
    if (!library_in_view()) back_to_library(NULL);
    return -1;
  }
  // The page fades in over the library: its title shows before the rest (Playden was caught half faded, its name
  // read as nothing; 2026-11-11). Wait until two captures in a row are the same where the cover and the name are.
  for (int t = 0; t < 10 && !S.quit && !interrupted; t++) {
    sleep_ms(250);
    if (nav_capture(&page[1])) { frame_free(&page[0]); return -1; }
    double dc = cover_diff(&page[0], INFO_COVER_X, INFO_COVER_Y, &page[1], INFO_COVER_X, INFO_COVER_Y);
    double dn = white_diff(&page[0], &page[1], INFO_NAME[0]);
    if (dc < 1.5 && dn < 1.0) break;
    say("información: la página todavía cambia (portada %.1f, nombre %.1f %%)", dc, dn);
    frame_free(&page[0]);
    page[0] = page[1];
    memset(&page[1], 0, sizeof(page[1]));
  }
  if (!page[1].rgb && nav_capture(&page[1])) { frame_free(&page[0]); return -1; }
  if (back_to_library(lib)) { frame_free(&page[0]); frame_free(&page[1]); return -1; }
  return 0;
}

// The reading thread: each queued page, in order, while the main thread goes on to the next title.
static void *info_worker(void *arg) {
  (void)arg;
  for (int i = 0;; i++) {
    pthread_mutex_lock(&info_mx);
    while (i >= info_queued && !info_stop) pthread_cond_wait(&info_cv, &info_mx);
    bool end = i >= info_queued;
    pthread_mutex_unlock(&info_mx);
    if (end) break;
    InfoJob *j = &info_jobs[i];
    if (j->sel && j->sel->rgb) j->named = named_title(j->sel, 0, 0, j->cat, j->named_as, sizeof(j->named_as));
    if (j->reused) {  // its name came from the scan before
      pthread_mutex_lock(&info_mx);
      info_done = i + 1;
      pthread_mutex_unlock(&info_mx);
      continue;
    }
    if (j->label) {  // no Information page: the name under the cover in the library
      static const Box LABEL[3] = {{8, 246, 292, 292}, {8, 240, 292, 296}, {4, 250, 296, 288}};
      j->certain = consensus_read(j->sel, LABEL, j->name, sizeof(j->name));
      if (!j->name[0]) {  // none of the three read anything («Galería multimedia»): one wider box
        char *t = ocr_ref(j->sel, 4, 230, 296, 296);
        clean_name(t, j->name, sizeof(j->name));
        free(t);
      }
      pthread_mutex_lock(&info_mx);
      info_done = i + 1;
      pthread_mutex_unlock(&info_mx);
      continue;
    }
    char a[256], b[256], na[256], nb[256];
    Box fa[3], fb[3];
    int wa = fit_name_boxes(&j->page[0], fa);
    fit_name_boxes(&j->page[1], fb);
    bool s1 = consensus_read(&j->page[0], fa, a, sizeof(a));
    bool s2 = consensus_read(&j->page[1], fb, b, sizeof(b));
    norm_title(a, na, sizeof(na));
    norm_title(b, nb, sizeof(nb));
    snprintf(j->name, sizeof(j->name), "%s", a[0] ? a : b);
    j->certain = s1 && s2 && na[0] && !strcmp(na, nb) && fills_width(j->name, wa);

    frame_free(&j->page[0]);
    frame_free(&j->page[1]);
    pthread_mutex_lock(&info_mx);
    info_done = i + 1;
    pthread_mutex_unlock(&info_mx);
  }
  frame_ocr_end();
  return NULL;
}

// scan game|media: every title of that library in order, one JSON line each on stdout:
//   {"category":"media","index":9,"name":"VLC","certain":true,"cover":"media-009.png"}
// index is its place in the library (for `open media "VLC" @9`); certain, that two pictures read the same name with
// two boxes agreeing on each; cover, a PNG in RP_COVERS (no covers without it). Returns how many, or -1; -2 (nothing
// printed) when it must start over (scan_library).
// --- What the scan before saw (the user's idea, 2026-11-12) ---------------------------------------------------------
// A new scan does not start from nothing: each title it lands on is compared with the titles the scan before kept
// in RP_COVERS (its picture as selected, <cat>-NNN.sel.png; its clean cover, <cat>-NNN.png, the Information page's
// 360 px brought to the grid's 296; its name and whether it was sure, <cat>-NNN.name). One that is surely one of
// them takes its name and cover without opening its page (~1 s instead of ~6); new ones, or any doubt, go through
// the page as always. Titles added since land between known ones and are read; the known ones stay.
#define MAX_PREV 600
typedef struct {
  int place;
  char name[256];
  bool certain;
  Image sel, clean;     // 296x296 both
  uint8_t *png;         // the cover file as it was, written again under the new place
  size_t png_n;
} Prev;
static Prev prev[MAX_PREV];
static int nprev;

static void prev_free(void) {
  for (int i = 0; i < nprev; i++) {
    frame_free(&prev[i].sel);
    frame_free(&prev[i].clean);
    free(prev[i].png);
  }
  nprev = 0;
}

static void prev_load(const char *dir, const char *cat) {
  prev_free();
  for (int p = 1; p <= MAX_LIB && nprev < MAX_PREV; p++) {
    char path[700], line[256] = "", sure[32] = "";
    snprintf(path, sizeof(path), "%s/%s-%03d.name", dir, cat, p);
    FILE *f = fopen(path, "r");
    if (!f) break;
    if (!fgets(line, sizeof(line), f)) line[0] = 0;
    if (!fgets(sure, sizeof(sure), f)) sure[0] = 0;
    fclose(f);
    line[strcspn(line, "\r\n")] = 0;
    if (!line[0]) continue;
    Prev *e = &prev[nprev];
    memset(e, 0, sizeof(*e));
    e->place = p;
    snprintf(e->name, sizeof(e->name), "%s", line);
    e->certain = !strncmp(sure, "seguro", 6);  // a name file from before this (one line) counts as doubtful
    snprintf(path, sizeof(path), "%s/%s-%03d.sel.png", dir, cat, p);
    if (load_picture(path, &e->sel) || (e->sel.w != 296 && frame_resize(&e->sel, 296, 296))) {
      frame_free(&e->sel);
      continue;
    }
    snprintf(path, sizeof(path), "%s/%s-%03d.png", dir, cat, p);
    if (!load_picture(path, &e->clean) && (e->clean.w == 296 || !frame_resize(&e->clean, 296, 296))) {
      FILE *g = fopen(path, "rb");
      if (g) {
        fseek(g, 0, SEEK_END);
        long n = ftell(g);
        fseek(g, 0, SEEK_SET);
        e->png = n > 0 ? malloc((size_t)n) : NULL;
        e->png_n = e->png ? fread(e->png, 1, (size_t)n, g) : 0;
        fclose(g);
      }
    } else frame_free(&e->clean);
    nprev++;
  }
  if (nprev) say("escaneo anterior: %d títulos de %s para reconocer por su imagen", nprev, cat);
}

// The scan before's title shown selected at (col, top) of `im` (settled), or -1: its selected picture under PIC_SAME
// and every one of another name over PIC_OTHER (the same title 0.2-3.6 apart, others 31 or more); and the titles
// beside it in view must not be other known titles than the ones beside it before (a title added since, known to
// none, is fine). The neighbors are compared clean, cover against the scan before's clean covers at the grid's size.
static int prev_match(const Image *im, int col, int top) {
  int best = -1;
  double bd = 1e9;
  for (int i = 0; i < nprev; i++) {
    double d = cover_diff(im, 172 + col * 320, top, &prev[i].sel, 0, 0);
    if (d < bd) bd = d, best = i;
  }
  if (best < 0 || bd >= PIC_SAME) return -1;
  char a[160], b[160];
  norm_title(prev[best].name, a, sizeof(a));
  for (int i = 0; i < nprev; i++) {
    if (i == best) continue;
    norm_title(prev[i].name, b, sizeof(b));
    if (strcmp(a, b) && cover_diff(im, 172 + col * 320, top, &prev[i].sel, 0, 0) < PIC_OTHER) return -1;
  }
  for (int side = -1; side <= 1; side += 2) {
    int c = col + side;
    if (c < 0 || c > 4) continue;
    int who = -1;
    double wd = 1e9;
    for (int i = 0; i < nprev; i++) {
      if (!prev[i].clean.rgb) continue;
      double d = cover_diff(im, 172 + c * 320, top, &prev[i].clean, 0, 0);
      if (d < wd) wd = d, who = i;
    }
    if (who < 0 || wd >= PIC_SAME) continue;  // nothing known there: the end of a row, or a title added since
    // Beside it before: next to any title of the same name (ProsperoEden and its Mirror, places 35 and 36, have the
    // same picture and name: the match took 36 and Playden, beside 35, looked out of place; 2026-11-12).
    char w[160];
    norm_title(prev[who].name, w, sizeof(w));
    bool fits = false;
    for (int i = 0; i < nprev && !fits; i++) {
      char x[160];
      norm_title(prev[i].name, x, sizeof(x));
      if (strcmp(x, a)) continue;  // not one of the titles of that name
      int want = prev[i].place + side;
      for (int q = 0; q < nprev && !fits; q++) {
        if (prev[q].place != want) continue;
        char y[160];
        norm_title(prev[q].name, y, sizeof(y));
        fits = prev[who].place == want || !strcmp(y, w);
      }
    }
    if (!fits) {
      say("escaneo anterior: el vecino %s es «%s», que antes no estaba al lado de «%s»: leo su página",
          side < 0 ? "izquierdo" : "derecho", prev[who].name, prev[best].name);
      return -1;
    }
  }
  return best;
}

static int scan_library_once(int category) {
  const char *cat = category == RP_CAT_GAME ? "game" : "media";
  const char *dir = getenv("RP_COVERS");
  PLAN("ir al inicio, pasar a %s, entrar a la biblioteca y leer cada título en orden, con su portada",
       category == RP_CAT_GAME ? "Juegos" : "Multimedia");
  if (home_and_tab(category)) return -1;
  int total;
  bool by_name;
  if (enter_library(&total, &by_name)) return -1;
  // The pages are read in a thread of their own while this one moves on (the user's idea: on a Raspberry Pi the
  // OCR is half the time).
  memset(info_jobs, 0, sizeof(info_jobs));
  info_queued = info_done = 0;
  info_stop = false;
  info_head_set = false;
  pthread_t worker;
  if (thread_start(&worker, info_worker, NULL)) { fprintf(stderr, "rp: no pude crear el hilo del OCR\n"); return -1; }
  static Image sel[MAX_LIB];
  int idx = 0, prev_top = 0, rc = 0, no_menu_seen = 0;
  bool restart = false;
  for (;;) {
    Image im;
    int col = -1, top = 0;
    // The selected title's picture must wait for its background to fade in (capture_settled: up to 2 s). After → one
    // look tells whether the move happened (the column), so Options goes at once and the picture is taken back from
    // the Information page, seconds later, already still (the user's catch, 2026-11-11). After ↓ the picture decides
    // whether the move happened (the title 5 places back), so that one waits here.
    bool settle_now = idx % 5 == 0;
    if (settle_now ? capture_settled(&im, &col, &top) : capture_focus(&im, &col, &top)) { rc = -1; break; }
    // A move that did not move: once more. By the column after →, not by the picture: ProsperoEden and its Mirror
    // sit side by side with the same cover, and comparing pictures took a good move for a lost one (5 titles skipped,
    // 2026-11-11). After ↓ (column 1 either way), by the first title of the row above, 5 places back.
    bool stuck = idx % 5 ? col == (idx - 1) % 5
                         : idx >= 5 && sel[idx - 5].rgb &&
                               cover_diff(&im, 172 + col * 320, top, &sel[idx - 5], 0, 0) < PIC_SAME;
    if (idx > 0 && stuck) {
      frame_free(&im);
      ESTOY("la selección sigue en el título %d: repito el movimiento", idx);
      if (idx % 5) tap(RP_DPAD_RIGHT, 1);
      else down_to_row_start();
      sleep_ms(450);
      if (settle_now ? capture_settled(&im, &col, &top) : capture_focus(&im, &col, &top)) { rc = -1; break; }
    }
    if (!landed_pic(idx, col, top, prev_top, &im, sel)) {
      ESTOY("la selección no quedó en el título %d (columna %d, altura %d): se acabó la lista", idx + 1, col + 1, top);
      frame_free(&im);
      break;
    }
    prev_top = top;
    // A title the scan before surely saw: its name and cover from it, no page (see prev_match). Its picture needs
    // the selection settled (the background fades in), as the scan before took it.
    if (nprev) {
      if (!settle_now && settle_from(&im, &col, &top)) { rc = -1; break; }
      int k = prev_match(&im, col, top);
      if (k >= 0) {
        crop_image(&im, 172 + col * 320, top, 296, 296, &sel[idx]);
        frame_free(&im);
        InfoJob *j = &info_jobs[idx];
        snprintf(j->name, sizeof(j->name), "%s", prev[k].name);
        j->certain = prev[k].certain;
        j->reused = true;
        j->sel = &sel[idx];
        j->cat = cat;
        if (dir && *dir) {
          char path[700];
          snprintf(path, sizeof(path), "%s/%s-%03d.sel.png", dir, cat, idx + 1);
          write_image(&sel[idx], path);
          if (prev[k].png && prev[k].place != idx + 1) {  // the same place keeps its file as it is
            snprintf(path, sizeof(path), "%s/%s-%03d.png", dir, cat, idx + 1);
            FILE *f = fopen(path, "wb");
            if (f) {
              fwrite(prev[k].png, 1, prev[k].png_n, f);
              fclose(f);
            }
          }
        }
        if (prev[k].place != idx + 1)
          ESTOY("título %d: «%s», que el escaneo anterior vio en el lugar %d (por su imagen): sin abrir su página",
                idx + 1, prev[k].name, prev[k].place);
        else
          ESTOY("título %d: «%s», el mismo del escaneo anterior (por su imagen): sin abrir su página", idx + 1,
                prev[k].name);
        pthread_mutex_lock(&info_mx);
        info_queued = idx + 1;
        pthread_cond_broadcast(&info_cv);
        pthread_mutex_unlock(&info_mx);
        goto next_title;
      }
      say("título %d: no lo reconozco del escaneo anterior: leo su página", idx + 1);
      if (!settle_now) settle_now = true;  // im is settled now and kept for the picture below
    }
    // A title an earlier scan found without the Options menu, known by its picture: no Options at all.
    bool no_menu = dir && *dir && known_no_menu(dir, cat, &im, col, top);
    if (!settle_now) frame_free(&im);
    Image lib;
    memset(&lib, 0, sizeof(lib));
    int info;
    if (no_menu) {
      ESTOY("título %d: el escaneo anterior lo encontró sin menú de Options (por su imagen): leo su nombre en la "
            "biblioteca", idx + 1);
      info = 1;
    } else {
      PLAN("Options, ↓ hasta la última opción y ↑ a «Información» (la penúltima), ✕, capturar la página y ○");
      menu_col = col;
      info = open_info(info_jobs[idx].page, &lib);
      menu_col = -1;
    }
    if (info < 0) {
      if (settle_now) frame_free(&im);
      rc = -1;
      break;
    }
    if (settle_now) frame_free(&lib);
    else {
      // Back in the library (or still there: a title without the menu), the same title selected for seconds now;
      // the capture that saw the library come back is the first of the settled picture.
      int c = -1, t = 0;
      if (lib.rgb && find_focus(&lib, &c, &t)) {
        im = lib;
        if (settle_from(&im, &c, &t)) { rc = -1; break; }
      } else {
        frame_free(&lib);
        if (capture_settled(&im, &c, &t)) { rc = -1; break; }
      }
      // A damaged picture (packets lost on the way: «FEC failed», 209 corrupt frames on the Pi, 2026-11-12) showed the
      // selection elsewhere and the scan stopped. The stream mends with its next whole frame: look again for ~3 s
      // before taking it as the selection having moved.
      for (int again = 0; again < 6 && (c != col || abs(t - top) > 24) && !S.quit && !interrupted; again++) {
        if (!again) say("biblioteca: al volver veo la selección en la columna %d (esperaba la %d): miro otra vez",
                        c + 1, col + 1);
        frame_free(&im);
        sleep_ms(500);
        if (capture_settled(&im, &c, &t)) { rc = -1; break; }
      }
      if (rc) break;
      if (c != col || abs(t - top) > 24) {
        fprintf(stderr, "rp: al volver de la página la selección ya no estaba en el título %d\n", idx + 1);
        frame_free(&im);
        rc = -1;
        break;
      }
      col = c;
      top = t;
    }
    // The title as it looks selected: what `open ... @N` compares against (with the name, written at the end), and
    // how the end of the list is told from a ↓ that did not move.
    crop_image(&im, 172 + col * 320, top, 296, 296, &sel[idx]);
    info_jobs[idx].sel = &sel[idx];  // the reading thread compares it with the names the user corrected
    info_jobs[idx].cat = cat;
    frame_free(&im);
    if (dir && *dir) {
      char path[700];
      snprintf(path, sizeof(path), "%s/%s-%03d.sel.png", dir, cat, idx + 1);
      write_image(&sel[idx], path);
    }
    if (info == 1 && no_menu_seen++) {
      // The user's rule (2026-11-11): one title without the menu is «Galería multimedia»; a second one means an
      // Options that got lost, not another such title, so the whole scan starts over.
      fprintf(stderr, "rp: el título %d tampoco abrió el menú de Options: no puede haber dos sin menú, algo falló; "
                      "empiezo el escaneo de nuevo\n", idx + 1);
      restart = true;
      rc = -1;
      break;
    }
    if (info == 1) {
      // No Information page (rare: system apps): the reading thread reads the name under the cover; that cover, and
      // the picture that skips Options for this title in the next scans (known_no_menu).
      info_jobs[idx].label = true;
      ESTOY("título %d: sin página de Información, su nombre se lee en la biblioteca", idx + 1);
      if (dir && *dir) {
        char path[700];
        snprintf(path, sizeof(path), "%s/%s-%03d.png", dir, cat, idx + 1);
        write_image(&sel[idx], path);
      }
    } else if (dir && *dir) {  // its cover from the page: larger and with nothing over it
      char path[700];
      Image c;
      snprintf(path, sizeof(path), "%s/%s-%03d.png", dir, cat, idx + 1);
      if (!crop_image(&info_jobs[idx].page[0], INFO_COVER_X, INFO_COVER_Y, INFO_COVER_S, INFO_COVER_S, &c)) {
        write_image(&c, path);
        frame_free(&c);
      }
    }
    pthread_mutex_lock(&info_mx);
    info_queued = idx + 1;
    pthread_cond_broadcast(&info_cv);
    pthread_mutex_unlock(&info_mx);
    ESTOY("título %d: página de Información guardada; la leo en paralelo", idx + 1);
  next_title:
    if (++idx >= total) break;
    if (idx % 5) {
      PLAN("→ al título %d", idx + 1);
      tap(RP_DPAD_RIGHT, 1);
    } else {
      PLAN("↓ y ← hasta el título %d, al principio de la fila siguiente", idx + 1);
      down_to_row_start();
    }
    sleep_ms(450);
    if (S.quit || interrupted) { rc = -1; break; }
  }
  // The reading thread finishes what was queued.
  pthread_mutex_lock(&info_mx);
  info_stop = true;
  pthread_cond_broadcast(&info_cv);
  pthread_mutex_unlock(&info_mx);
  if (info_done < info_queued) ESTOY("esperando que el OCR termine (%d de %d páginas leídas)", info_done, info_queued);
  pthread_join(worker, NULL);
  if (info_head_set) frame_free(&info_head);
  if (restart) {  // nothing printed: the scan starts over
    for (int i = 0; i <= idx && i < MAX_LIB; i++) frame_free(&sel[i]);
    return -2;
  }
  for (int i = 0; i < idx; i++) {
    InfoJob *j = &info_jobs[i];
    const char *name = j->named ? j->named_as : j->name;
    bool certain = j->named || j->certain;
    if (j->named) ESTOY("el título %d es «%s», por el nombre que le diste", i + 1, j->named_as);
    // The picture that skips Options for it next time (known_no_menu): only from a scan that went through, since a
    // failed Options taken for «no menu» once marked a game that way (2026-11-11).
    if (!rc && j->label && dir && *dir) {
      char path[700];
      snprintf(path, sizeof(path), "%s/%s-nomenu-%03d.png", dir, cat, i + 1);
      write_image(&sel[i], path);
    }
    if (dir && *dir) {
      char path[700];
      snprintf(path, sizeof(path), "%s/%s-%03d.name", dir, cat, i + 1);
      FILE *nf = fopen(path, "w");  // the name, and on a second line whether it was sure (prev_load reads both)
      if (nf) { fprintf(nf, "%s\n%s\n", name, certain ? "seguro" : "dudoso"); fclose(nf); }
    }
    ESTOY("título %d: «%s»%s", i + 1, name, certain ? "" : " (lectura dudosa)");
    printf("{\"category\":\"%s\",\"index\":%d,\"name\":", cat, i + 1);
    json_str(stdout, name);
    printf(",\"certain\":%s,\"named\":%s", certain ? "true" : "false", j->named ? "true" : "false");
    char cover[64] = "";
    if (dir && *dir) snprintf(cover, sizeof(cover), "%s-%03d.png", cat, i + 1);
    printf(",\"cover\":");
    json_str(stdout, cover);
    printf("}\n");
  }
  fflush(stdout);
  for (int i = 0; i < idx; i++) frame_free(&sel[i]);
  if (rc) return -1;
  ESTOY("leí %d títulos de %s", idx, category == RP_CAT_GAME ? "Juegos" : "Multimedia");
  // The count on screen and the end found by moving must agree.
  if (total != 500 && idx != total) {
    fprintf(stderr, "rp: la biblioteca dice que tiene %d títulos y recorrí %d: el escaneo no es confiable\n", total, idx);
    return -1;
  }
  if (total == 500 && lib_count_n) {  // an ambiguous count («B»): the end must be one of its readings
    bool ok = false;
    for (int i = 0; i < lib_count_n; i++) ok |= lib_count[i] == idx;
    if (!ok) {
      fprintf(stderr, "rp: el número de títulos de la biblioteca no calza con los %d que recorrí: el escaneo no es "
                      "confiable\n", idx);
      return -1;
    }
    ESTOY("el número de la biblioteca podía leerse de %d formas; una es %d, los que recorrí", lib_count_n, idx);
  }
  return idx;
}

// scan_library_once, started over (from the home screen) when it finds something wrong mid-way, up to 3 times.
static int scan_library(int category) {
  // What the scan before saw, once: a restart below must not read files this run already wrote over.
  const char *dir = getenv("RP_COVERS");
  if (dir && *dir) prev_load(dir, category == RP_CAT_GAME ? "game" : "media");
  for (int attempt = 0; attempt < 3; attempt++) {
    int r = scan_library_once(category);
    if (r != -2) return r;
  }
  fprintf(stderr, "rp: el escaneo falló 3 veces seguidas\n");
  return -1;
}

// A picture file (one of the scan's PNGs) into `im`. 0, or -1.
// Its own buffer per call: the home row reads covers in several threads at once, and a shared static buffer mixed
// one file's bytes into another's (a cover taken for another title, 2026-11-11).
static int load_picture(const char *path, Image *im) {
  FILE *f = fopen(path, "rb");
  if (!f) return -1;
  enum { MAX = 4 << 20 };
  uint8_t *data = malloc(MAX);
  if (!data) {
    fclose(f);
    return -1;
  }
  size_t len = fread(data, 1, MAX, f);
  fclose(f);
  char e[256];
  int rc = frame_decode(data, len, false, im, e, sizeof(e)) ? -1 : 0;
  free(data);
  return rc;
}

// The selected title in `im` (column `col`, cover top `top`) against the pictures a scan kept in RP_COVERS
// (<cat>-NNN.sel.png). 1: it matches place `place` (difference under 8) and every other picture of that library is
// far (over 20): measured 2026-11-11 over two scans of 13 apps, the same title 0.2-3.6 apart, different ones 31 or
// more. 0: no such certainty. -1: there is no picture of that place.

// Alternate artwork paths are newline-separated. A title may have more than one valid visual identity.
static char *next_cover_path(char **cursor, int *ordinal) {
  while (cursor && *cursor && **cursor) {
    char *start = *cursor;
    char *end = strchr(start, '\n');
    if (end) {
      *end = 0;
      *cursor = end + 1;
    } else {
      *cursor = NULL;
    }
    if (*start) {
      if (ordinal) (*ordinal)++;
      return start;
    }
  }
  return NULL;
}

// Compare an unindexed library tile to every known YouTube appearance. Callers still confirm its exact visible name.
static int youtube_library_match_signature;  // -1: OCR, 0: scanned cover, N: Nth alternate

static int alternate_library_picture_match(const Image *im, int col, int top, int category, const char *title) {
  youtube_library_match_signature = 0;
  char normalized[160];
  norm_title(title, normalized, sizeof(normalized));
  if (category != RP_CAT_MEDIA || strcmp(normalized, "youtube")) return 0;
  const char *paths = getenv("RP_LIBRARY_ALT_COVER");
  char *copy = paths && *paths ? strdup(paths) : NULL;
  if (!copy) return 0;
  double best = 1e9;
  int best_signature = 0, signature = 0;
  char *cursor = copy, *path;
  while ((path = next_cover_path(&cursor, &signature))) {
    Image alt;
    if (load_picture(path, &alt)) continue;
    bool ready = (alt.w == 296 && alt.h == 296) || !frame_resize(&alt, 296, 296);
    if (ready) {
      double d = cover_diff(im, 172 + col * 320, top, &alt, 0, 0);
      if (d < best) best = d, best_signature = signature;
    }
    frame_free(&alt);
  }
  free(copy);
  if (best < PIC_SAME) youtube_library_match_signature = best_signature;
  return best < PIC_SAME ? 1 : 0;
}

static int picture_match(const Image *im, int col, int top, int category, int place, const char *title) {
  youtube_library_match_signature = 0;
  const char *dir = getenv("RP_COVERS"), *cat = category == RP_CAT_GAME ? "game" : "media";
  if (!dir || !*dir)
    return place <= 0 ? alternate_library_picture_match(im, col, top, category, title) : -1;
  char path[700], line[256] = "", a[160], b[160];
  // The picture is of the title the scan saw there: it only answers for that same name.
  snprintf(path, sizeof(path), "%s/%s-%03d.name", dir, cat, place);
  FILE *nf = fopen(path, "r");
  if (!nf)
    return place <= 0 ? alternate_library_picture_match(im, col, top, category, title) : -1;
  if (!fgets(line, sizeof(line), nf)) line[0] = 0;
  fclose(nf);
  norm_title(line, a, sizeof(a));
  norm_title(title, b, sizeof(b));
  if (!a[0] || strcmp(a, b)) {
    say("imagen: el escaneo vio «%s» en el lugar %d, no «%s»", line, place, title);
    return 0;
  }
  snprintf(path, sizeof(path), "%s/%s-%03d.sel.png", dir, cat, place);
  Image ref;
  double same = 1e9, closest = 1e9;
  if (!load_picture(path, &ref)) {
    same = cover_diff(im, 172 + col * 320, top, &ref, 0, 0);
    frame_free(&ref);
  }
  // YouTube may appear as Y2JB or with its standard logo. Normalize every alternate to the 296 px library tile.
  const char *alt_covers = getenv("RP_LIBRARY_ALT_COVER");
  char *alt_copy = alt_covers && *alt_covers ? strdup(alt_covers) : NULL;
  int best_signature = 0, signature = 0;
  if (category == RP_CAT_MEDIA && !strcmp(b, "youtube") && alt_copy) {
    char *cursor = alt_copy, *alt_path;
    while ((alt_path = next_cover_path(&cursor, &signature))) {
      Image alt;
      if (load_picture(alt_path, &alt)) continue;
      bool ready = (alt.w == 296 && alt.h == 296) || !frame_resize(&alt, 296, 296);
      if (ready) {
        double d = cover_diff(im, 172 + col * 320, top, &alt, 0, 0);
        if (d <= same) same = d, best_signature = signature;
      }
      frame_free(&alt);
    }
  }
  free(alt_copy);
  if (same >= 1e9) return -1;
  int other = 0;
  for (int j = 1; j <= MAX_LIB; j++) {
    if (j == place) continue;
    snprintf(path, sizeof(path), "%s/%s-%03d.sel.png", dir, cat, j);
    Image o;
    if (load_picture(path, &o)) {
      if (j > place) break;  // the scan's places are 1..N in a row
      continue;
    }
    double d = cover_diff(im, 172 + col * 320, top, &o, 0, 0);
    if (d < closest) { closest = d; other = j; }
    frame_free(&o);
  }
  say("imagen: lugar %d a %.1f; el más parecido de los otros, el %d, a %.1f", place, same, other, closest);
  if (same >= PIC_SAME) return 0;
  // Identity does not depend on the old neighbors or column. Installing one app may change both. A near-identical
  // cover elsewhere in the catalog remains ambiguous: let the exact-name checks resolve it, never the old layout.
  int matched = closest > PIC_OTHER ? 1 : 0;
  if (matched) youtube_library_match_signature = best_signature;
  return matched;
}

// The scan index is only a navigation hint. A mismatch asks the caller to search the current library.
#include "youtube_status.inc"

static int goto_library_place(const Action *a, bool *confirmed_by_index) {
  if (confirmed_by_index) *confirmed_by_index = false;
  int total;
  bool by_name;
  if (enter_library(&total, &by_name)) return -1;
  int idx = a->index - 1, rows = idx / 5, cols = idx % 5;
  if (total != 500 && idx >= total) {
    PLAN("la biblioteca tiene %d títulos y el índice guardado %d ya no existe: buscar por identidad", total, a->index);
    return 0;
  }
  PLAN("%d×↓ y %d×→ hasta el lugar %d, donde el escaneo vio «%s»", rows, cols, a->index, a->title);
  tap(RP_DPAD_DOWN, rows);
  tap(RP_DPAD_RIGHT, cols);
  // A test only: RP_TEST_DESVIO=<rows>,<cols> lands that many places off on purpose (negative: up/left), to see the
  // recovery search at work.
  const char *dv = getenv("RP_TEST_DESVIO");
  int vr = 0, vc = 0;
  if (dv && sscanf(dv, "%d,%d", &vr, &vc) == 2) {
    fprintf(stderr, "rp: PRUEBA: me desvío %d fila(s) y %d columna(s) a propósito\n", vr, vc);
    if (vr) tap(vr < 0 ? RP_DPAD_UP : RP_DPAD_DOWN, abs(vr));
    if (vc) tap(vc < 0 ? RP_DPAD_LEFT : RP_DPAD_RIGHT, abs(vc));
  }
  sleep_ms(900);
  Image im;
  int col = -1, top = 0;
  if (capture_settled(&im, &col, &top)) return -1;
  // Do not infer the current row from another title's OLD scan index: insertions invalidate that arithmetic.
  // First the picture the scan kept of this title selected (the user's idea, 2026-11-11): far faster than the OCR
  // and more telling than a few letters. Sure when it matches it and no other title the scan kept comes close.
  char seen[256] = "";
  bool exact = col == cols && lib_name_is(&im, col, top, a->title, seen, sizeof(seen));
  int visual = col == cols ? picture_match(&im, col, top, a->category, a->index, a->title) : 0;
  bool confirmed = indexed_picture_is_confirmed(visual, exact);
  if (exact) rp_remember_exact_target(&im);
  else if (visual == 1) rp_remember_rejected_candidate(&im);
  else rp_remember_rejection_capture(&im);
  if (confirmed) {
    if (confirmed_by_index) *confirmed_by_index = true;
    frame_free(&im);
    ESTOY("sobre «%s», título %d de la biblioteca (imagen y nombre exactos)", a->title, a->index);
    return 1;
  }
  PLAN("%s: confirmar con el nombre (OCR) y los vecinos actuales",
       visual == 0 ? "la imagen no alcanza para estar seguro"
                   : visual == 1 ? "la imagen coincide, pero el nombre visible no"
                                 : "no hay imagen del escaneo para este lugar");
  frame_free(&im);
  ESTOY("en el título %d de la biblioteca (columna %d): «%s»%s", a->index, col + 1, seen,
        exact ? " (es el buscado, exacto)" : "");
  if (!exact) {
    PLAN("en el lugar guardado %d veo «%s», no «%s»: buscar en la biblioteca actual", a->index, seen, a->title);
    return visual == 1 ? RP_SEARCH_UNCONFIRMED : RP_SEARCH_ABSENT;
  }
  if (a->category == RP_CAT_MEDIA && youtube_title_name(a->title)) youtube_library_match_signature = -1;
  return settle_match(a->title, idx, col, top, by_name);
}

static int row_place_by_name(const char *dir, const char *cat, const char *title);

// Match the target independently of its current position, on two settled frames. No stored neighbors required.
static int confirm_library_picture(const Action *a, const Image *im, int col, int top, int reference) {
  if (picture_match(im, col, top, a->category, reference, a->title) != 1) return 0;
  // Without a scan, the visual signature is checked on each candidate; find_in_library also confirms its exact label.
  if (reference <= 0) return 1;
  Image next;
  int c = -1, t = 0;
  if (capture_settled(&next, &c, &t)) return -1;
  bool same = c == col && abs(t - top) <= 24 &&
              picture_match(&next, c, t, a->category, reference, a->title) == 1;
  frame_free(&next);
  return same ? 1 : 0;
}

static bool library_match_authorized(int category, const char *title, int reference,
                                    int visual_match, bool exact_name) {
  if (!exact_name) return false;
  if (reference > 0 || category != RP_CAT_MEDIA) return true;
  char normalized[160];
  norm_title(title, normalized, sizeof(normalized));
  return strcmp(normalized, "youtube") || visual_match == 1;
}

static int library_candidate_decision(int category, const char *title, int reference,
                                      int visual_match, bool exact_name) {
  if (visual_match < 0) return -1;
  return library_match_authorized(category, title, reference, visual_match, exact_name) ? 1 : 0;
}

static int find_in_library(const Action *a) {
  int total;
  bool by_name;
  if (enter_library(&total, &by_name)) return -1;
  PLAN("buscar por imagen y nombre en la biblioteca actual, sin depender del orden del escaneo");
  const char *dir = getenv("RP_COVERS"), *cat = a->category == RP_CAT_GAME ? "game" : "media";
  int reference = dir && *dir ? row_place_by_name(dir, cat, a->title) : 0;
  double deadline = elapsed() + 180;  // one bounded search, not repeated full scans or reconnects
  memset(lib_names, 0, sizeof(lib_names));
  Image im;

  int idx = 0, prev_top = 0;  // the selected title, in reading order, and its height on screen
  bool unconfirmed = false;
  for (;;) {
    if (nav_capture(&im)) return -1;
    int col = -1, top = 0;
    for (int retry = 0; !find_focus(&im, &col, &top); retry++) {  // the grid may still be scrolling (as capture_focus)
      if (retry == 9) {
        rp_remember_rejected_candidate(&im);
        frame_free(&im);
        fprintf(stderr, "rp: no encuentro la selección en la biblioteca\n");
        return -1;
      }
      rp_remember_rejection_capture(&im);
      frame_free(&im);
      sleep_ms(300);
      if (nav_capture(&im)) return -1;
    }
    // A dropped move must never authorize launching another app. Identity is checked at the observed focus.
    int visual = confirm_library_picture(a, &im, col, top, reference);
    if (visual < 0) {
      rp_remember_rejected_candidate(&im);
      frame_free(&im);
      return -1;
    }
    char seen[256];
    bool exact = lib_name_is(&im, col, top, a->title, seen, sizeof(seen));
    if (reference > 0 && indexed_picture_is_confirmed(visual, exact)) {
      rp_remember_exact_target(&im);
      frame_free(&im);
      ESTOY("«%s» confirmado por imagen y nombre en la biblioteca actual, columna %d (referencia %d del escaneo)",
            a->title, col + 1, reference);
      return 1;
    }
    if (visual == 1 && !exact) unconfirmed = true;
    // The end of the list, even when the count was misread (see landed()).
    if (!landed(idx, col, top, prev_top, seen)) {
      ESTOY("la selección no quedó en el título %d (columna %d, altura %d, «%s»): se acabó la lista", idx + 1,
            col + 1, top, seen);
      rp_remember_rejection_capture(&im);
      frame_free(&im);
      return unconfirmed ? RP_SEARCH_UNCONFIRMED : RP_SEARCH_ABSENT;
    }
    prev_top = top;
    remember(idx, seen);
    ESTOY("en el título %d de la biblioteca (fila %d, columna %d): «%s»%s", idx + 1, idx / 5 + 1, col + 1, seen,
          exact ? " (es el buscado, exacto)" : "");
    int candidate = exact ? library_candidate_decision(a->category, a->title, reference, visual, exact) : 0;
    if (candidate != RP_SEARCH_CONFIRMED) {
      if (exact) rp_remember_exact_target(&im);
      else if (visual == 1) rp_remember_rejected_candidate(&im);
      else rp_remember_rejection_capture(&im);
    }
    if (candidate == RP_SEARCH_CONFIRMED) {
      if (visual != 1 && a->category == RP_CAT_MEDIA && youtube_title_name(a->title))
        youtube_library_match_signature = -1;
      rp_remember_exact_target(&im);
      frame_free(&im);
      return settle_match(a->title, idx, col, top, by_name);
    }
    if (youtube_candidate_unconfirmed(a->category, a->title, visual, exact, candidate))
      unconfirmed = true;
    if (exact && candidate == RP_SEARCH_ABSENT)
      PLAN("el nombre dice YouTube, pero ninguna de sus dos firmas visuales coincide; no abrir y seguir comprobando");

    // At the start of each screen (two rows), one look at every cover in view: some carry the name.
    if (col == 0 && (idx / 5) % 2 == 0) {
      int jump = -1;
      double best = 0;
      for (int r = 0; r < 3 && jump < 0; r++) {
        int y = top + r * 320;
        if (y + 200 > REF_H) break;
        for (int c = 0; c < 5; c++) {
          int target = idx + r * 5 + c;
          if ((r == 0 && c == 0) || target >= total) continue;
          char *ct = ocr_ref(&im, 172 + c * 320, y, 172 + c * 320 + 296, y + 296 < REF_H ? y + 296 : REF_H);
          double sc = title_score(a->title, ct);
          if (ct && *ct) say("biblioteca: portada %d «%s» (%.0f %%)", target + 1, ct, sc * 100);
          if (sc >= MATCH_MIN && sc > best) { best = sc; jump = target; }
          free(ct);
        }
      }
      if (jump > 0) {
        frame_free(&im);
        PLAN("la portada %d se parece a «%s»: %d×↓ y %d×→ hasta ella y leer su nombre", jump + 1, a->title,
             (jump - idx) / 5, (jump - idx) % 5);
        tap(RP_DPAD_DOWN, (jump - idx) / 5);
        tap(RP_DPAD_RIGHT, (jump - idx) % 5);
        sleep_ms(700);
        if (nav_capture(&im)) return -1;
        if (find_focus(&im, &col, &top)) {
          int jump_visual = confirm_library_picture(a, &im, col, top, reference);
          if (jump_visual < 0) {
            rp_remember_rejected_candidate(&im);
            frame_free(&im);
            return -1;
          }
          exact = lib_name_is(&im, col, top, a->title, seen, sizeof(seen));
          ESTOY("en el título %d de la biblioteca (columna %d): «%s»%s", jump + 1, col + 1, seen,
                exact ? " (es el buscado, exacto)" : "");
          int jump_candidate = exact ? library_candidate_decision(a->category, a->title, reference,
                                                                  jump_visual, exact) : 0;
          if (jump_candidate != RP_SEARCH_CONFIRMED) {
            if (exact) rp_remember_exact_target(&im);
            else if (jump_visual == 1) rp_remember_rejected_candidate(&im);
            else rp_remember_rejection_capture(&im);
          } else {
            rp_remember_exact_target(&im);
          }
          frame_free(&im);
          if (jump_candidate == RP_SEARCH_CONFIRMED) {
            if (jump_visual != 1 && a->category == RP_CAT_MEDIA && youtube_title_name(a->title))
              youtube_library_match_signature = -1;
            remember(jump, seen);
            return settle_match(a->title, jump, col, top, by_name);
          }
          if (youtube_candidate_unconfirmed(a->category, a->title, jump_visual, exact, jump_candidate))
            unconfirmed = true;
          // A cover that looked like it but is not: go back and keep reading names in order.
          PLAN("no era: volver al título %d y seguir leyendo en orden", idx + 1);
          tap(RP_DPAD_UP, (jump - idx) / 5);
          tap(RP_DPAD_LEFT, (jump - idx) % 5);
          sleep_ms(600);
        } else {
          rp_remember_rejected_candidate(&im);
          frame_free(&im);
          return -1;
        }
      } else {
        frame_free(&im);
      }
    } else {
      frame_free(&im);
    }

    if (++idx >= total) {
      ESTOY("en el último título de la biblioteca (el %d)", idx);
      return unconfirmed ? RP_SEARCH_UNCONFIRMED : RP_SEARCH_ABSENT;
    }
    if (idx % 5) {
      PLAN("→ al título %d", idx + 1);
      tap(RP_DPAD_RIGHT, 1);
    } else {
      PLAN("↓ y ← hasta el título %d, al principio de la fila siguiente", idx + 1);
      down_to_row_start();
    }
    sleep_ms(450);
    if (S.quit || interrupted) return -1;
    if (elapsed() >= deadline) {
      fprintf(stderr, "rp: se agotó la búsqueda de «%s» en la biblioteca actual (180 s); no lo inicio\n", a->title);
      return -1;
    }
  }
}

// --- The home row by picture (the user's idea, 2026-11-11) ---------------------------------------------------------
// Before any OCR: one settled capture of the row, and every visible tile against the covers the scan kept of that
// tab's titles (RP_COVERS/<cat>-NNN.png), in threads. The selected tile stays put (172,126, 168 px) and the row slides
// under it; the others are 106 px, every 114 px from x 357 (one at x 49 to its left). Measured on 2026-11-11 with a
// 10x10 color grid of each picture's middle (18 % off each side: rounded corners, the selected tile's frame): the
// same title 3.5-12 apart, others 30 or more, but a notification over the right end came 13 from a dark cover. So a
// tile is a title when it is 10 or less from its cover and every other cover is 20 or more away. The selected tile
// alone does not decide: a see-through icon gets a colored background when selected (ProsperoSunshine 29.6).
#define ROW_G 10
#define ROW_M 0.18
#define ROW_SLOTS 16  // 0 selected, 1 left of it, 2.. right of it
#define ROW_MATCH 10.0
#define ROW_OTHER 20.0
#define ROW_NEAR 16.0  // or this close, when the next cover is ROW_LEAD times as far
#define ROW_LEAD 2.5
#define ROW_MARGIN 10.0  // a ratio alone accepts identical/near-identical covers when the best distance is zero
#define ROW_COVERS 256

static int youtube_row_match_signature;  // 0: scanned cover; N: Nth alternate
static bool media_row_candidate_seen;

typedef struct {
  float c[ROW_G * ROW_G * 3];
} RowSig;

static void row_sig(const Image *im, int x, int y, int w, int h, RowSig *s) {
  double x0 = x + w * ROW_M, y0 = y + h * ROW_M, cw = w * (1 - 2 * ROW_M) / ROW_G, ch = h * (1 - 2 * ROW_M) / ROW_G;
  for (int gy = 0; gy < ROW_G; gy++)
    for (int gx = 0; gx < ROW_G; gx++) {
      int ax = (int)(x0 + gx * cw), ay = (int)(y0 + gy * ch), bx = (int)(x0 + (gx + 1) * cw),
          by = (int)(y0 + (gy + 1) * ch);
      long sum[3] = {0, 0, 0}, n = 0;
      for (int yy = ay; yy < by; yy++)
        for (int xx = ax; xx < bx; xx++) {
          if (xx < 0 || yy < 0 || xx >= im->w || yy >= im->h) continue;
          const uint8_t *p = im->rgb + ((size_t)yy * im->w + xx) * 3;
          sum[0] += p[0], sum[1] += p[1], sum[2] += p[2], n++;
        }
      for (int k = 0; k < 3; k++) s->c[(gy * ROW_G + gx) * 3 + k] = n ? (float)sum[k] / n : 0;
    }
}

static double row_diff(const RowSig *a, const RowSig *b) {
  double d = 0;
  for (int i = 0; i < ROW_G * ROW_G * 3; i++) d += a->c[i] > b->c[i] ? a->c[i] - b->c[i] : b->c[i] - a->c[i];
  return d / (ROW_G * ROW_G * 3);
}

static int row_load_alternates(const char *paths, RowSig signatures[], int signature_numbers[], int capacity) {
  if (!paths || !*paths || capacity <= 0) return 0;
  char *copy = strdup(paths);
  if (!copy) return 0;
  int count = 0;
  int ordinal = 0;
  char *cursor = copy, *path;
  while (count < capacity && (path = next_cover_path(&cursor, &ordinal))) {
    Image im;
    if (load_picture(path, &im)) continue;
    row_sig(&im, 0, 0, im.w, im.h, &signatures[count]);
    frame_free(&im);
    if (signature_numbers) signature_numbers[count] = ordinal;
    count++;
  }
  free(copy);
  return count;
}

static void row_slot(int k, int *x, int *y, int *s) {
  if (k == 0) { *x = 172, *y = 126, *s = 168; return; }
  *y = 127, *s = 106;
  *x = k == 1 ? 49 : 357 + (k - 2) * 114;
}

typedef struct {
  const char *dir, *cat;
  const char *alt_covers;
  const RowSig *slots;
  int nslots, first, step, target;
  int place[ROW_COVERS];
  double d[ROW_COVERS][ROW_SLOTS];
  int source[ROW_COVERS][ROW_SLOTS];  // 0: scanned cover; N: Nth successfully loaded alternate
  int n;
} RowJob;

// One thread's share of the covers: load each, its signature, its difference to every slot. The selected title may
// have multiple known artworks (YouTube can appear as Y2JB or with its standard logo); they identify one library place.
static void *row_worker(void *arg) {
  RowJob *j = arg;
  for (int p = 1 + j->first; p <= MAX_LIB && j->n < ROW_COVERS; p += j->step) {
    char path[700];
    snprintf(path, sizeof(path), "%s/%s-%03d.png", j->dir, j->cat, p);
    Image c;
    RowSig s;
    bool have_base = !load_picture(path, &c);
    if (have_base) {
      row_sig(&c, 0, 0, c.w, c.h, &s);
      frame_free(&c);
    } else {
      FILE *f = fopen(path, "rb");  // the places are 1..N: a missing file is the end; one that does not read, skipped
      if (!f) break;
      fclose(f);
    }
    RowSig alts[8];
    int alt_numbers[8];
    int nalt = p == j->target && !strcmp(j->cat, "media")
        ? row_load_alternates(j->alt_covers, alts, alt_numbers, 8) : 0;
    if (!have_base && !nalt) continue;
    j->place[j->n] = p;
    for (int k = 0; k < j->nslots; k++) {
      double d = have_base ? row_diff(&s, &j->slots[k]) : 1e9;
      int source = 0;
      for (int i = 0; i < nalt; i++) {
        double alt_d = row_diff(&alts[i], &j->slots[k]);
        if (alt_d <= d) d = alt_d, source = alt_numbers[i];
      }
      j->d[j->n][k] = d;
      j->source[j->n][k] = source;
    }
    j->n++;
  }
  return NULL;
}

// Which scan place each slot shows in `im`: who[k] = place, or 0 when no cover is sure (see above).
static void row_identify(const Image *im, const char *dir, const char *cat, int who[ROW_SLOTS], double best_d[ROW_SLOTS], int target) {
  RowSig slots[ROW_SLOTS];
  int nslots = 0;
  for (int k = 0; k < ROW_SLOTS; k++) {
    int x, y, s;
    row_slot(k, &x, &y, &s);
    if (x + s > REF_W) break;
    row_sig(im, x, y, s, s, &slots[k]);
    nslots = k + 1;
  }
  enum { NT = 4 };
  static RowJob jobs[NT];
  pthread_t th[NT];
  bool started[NT] = {false};
  const char *alt_covers = getenv("RP_ROW_ALT_COVER");
  for (int t = 0; t < NT; t++) {
    jobs[t] = (RowJob){.dir = dir, .cat = cat, .alt_covers = alt_covers, .slots = slots,
                       .nslots = nslots, .first = t, .step = NT, .target = target, .n = 0};
    started[t] = !thread_start(&th[t], row_worker, &jobs[t]);
    if (!started[t]) row_worker(&jobs[t]);
  }
  for (int t = 0; t < NT; t++)
    if (started[t]) pthread_join(th[t], NULL);
  for (int k = 0; k < ROW_SLOTS; k++) {
    who[k] = 0;
    best_d[k] = 1e9;
    if (k >= nslots) continue;
    double second = 1e9, target_d = 1e9;
    int bp = 0, target_source = 0;
    for (int t = 0; t < NT; t++)
      for (int i = 0; i < jobs[t].n; i++) {
        double d = jobs[t].d[i][k];
        if (jobs[t].place[i] == target && d < target_d) {
          target_d = d;
          target_source = jobs[t].source[i][k];
        }
        if (d < best_d[k]) second = best_d[k], best_d[k] = d, bp = jobs[t].place[i];
        else if (d < second) second = d;
      }
    // Or close and far ahead of the rest: GTA III came 13.7 from its cover and 57.6 from the next (Orbit Store 14.9 /
    // 61.2, BlackBox 10.1 / 33.3; 2026-11-12) and was left out by the 10; the notification over the right end came
    // 13.3 from a dark cover but 26.6 from the next, only twice as far.
    if ((best_d[k] <= ROW_MATCH && second >= ROW_OTHER) ||
        (best_d[k] <= ROW_NEAR && second >= ROW_LEAD * best_d[k] && second - best_d[k] >= ROW_MARGIN))
      who[k] = bp;
    if (k == 0 && who[k] == target) youtube_row_match_signature = target_source;
    if (target > 0)
      say("fila: mosaico %d, objetivo %d a %.1f; mejor %d a %.1f, segundo a %.1f%s", k, target, target_d,
          bp, best_d[k], second, who[k] == target ? " (objetivo reconocido)" : "");
  }
}

// Identify any alternate YouTube artwork when no prior library scan supplied a reference image. The caller still
// requires an exact, repeated title-name read before it can open the selected app.
static int row_identify_alternate(const Image *im, const char *covers, int *matched_signature) {
  RowSig targets[8];
  int target_numbers[8];
  int ntargets = row_load_alternates(covers, targets, target_numbers, 8);
  if (!ntargets) return -1;
  int nslots = 0, best_slot = -1, best_signature = 0;
  double best = 1e9, second = 1e9;
  for (int k = 0; k < ROW_SLOTS; k++) {
    int x, y, s;
    row_slot(k, &x, &y, &s);
    if (x + s > REF_W) break;
    RowSig slot;
    row_sig(im, x, y, s, s, &slot);
    double d = 1e9;
    int slot_signature = 0;
    for (int i = 0; i < ntargets; i++) {
      double candidate = row_diff(&targets[i], &slot);
      if (candidate < d) d = candidate, slot_signature = target_numbers[i];
    }
    if (d < best) second = best, best = d, best_slot = k, best_signature = slot_signature;
    else if (d < second) second = d;
    nslots++;
  }
  bool clear = (best <= ROW_MATCH && second >= ROW_OTHER) ||
               (best <= ROW_NEAR && second >= ROW_LEAD * best && second - best >= ROW_MARGIN);
  if (matched_signature) *matched_signature = clear ? best_signature : 0;
  say("fila sin escaneo: mejor mosaico %d a %.1f, segundo a %.1f%s", best_slot, best, second,
      clear ? " (único)" : "");
  if (clear) say("fila sin escaneo: firma alt%d", best_signature);
  return nslots && clear ? best_slot : (best <= ROW_NEAR ? -2 : -1);
}

// A capture of the row once two in a row are alike (effects and the slide of the row; up to 6, 150 ms apart).
static int row_capture(Image *im) {
  if (nav_capture(im)) return -1;
  for (int i = 0; i < 6; i++) {
    sleep_ms(150);
    Image next;
    if (nav_capture(&next)) {
      rp_remember_rejection_capture(im);
      frame_free(im);
      return -1;
    }
    RowSig a, b;
    row_sig(im, 0, 120, REF_W, 180, &a);
    row_sig(&next, 0, 120, REF_W, 180, &b);
    frame_free(im);
    *im = next;
    if (row_diff(&a, &b) < 2.0) return 0;
  }
  return 0;
}

// «fila por imagen: sel:12(4.0) izq:- d1:4(9.6) ...»: the scan place each slot shows, or - when none is sure.
static void row_say(const int who[ROW_SLOTS], const double d[ROW_SLOTS]) {
  char line[700] = "";
  for (int k = 0; k < ROW_SLOTS; k++) {
    if (d[k] >= 1e9) continue;
    char name[8];
    if (k == 0) snprintf(name, sizeof(name), "sel");
    else if (k == 1) snprintf(name, sizeof(name), "izq");
    else snprintf(name, sizeof(name), "d%d", k - 1);
    size_t l = strlen(line);
    if (who[k]) snprintf(line + l, sizeof(line) - l, " %s:%d(%.1f)", name, who[k], d[k]);
    else snprintf(line + l, sizeof(line) - l, " %s:-", name);
  }
  say("fila por imagen:%s", line);
}

// The place in the scan of a title asked for by name (no @N): the one .name file of that tab with exactly that name.
static int row_place_by_name(const char *dir, const char *cat, const char *title) {
  char want[160];
  norm_title(title, want, sizeof(want));
  int found = 0;
  for (int p = 1; p <= MAX_LIB; p++) {
    char path[700], line[256] = "", got[160];
    snprintf(path, sizeof(path), "%s/%s-%03d.name", dir, cat, p);
    FILE *f = fopen(path, "r");
    if (!f) {
      if (p > 1) break;
      continue;
    }
    if (!fgets(line, sizeof(line), f)) line[0] = 0;
    fclose(f);
    norm_title(line, got, sizeof(got));
    if (got[0] && !strcmp(got, want)) {
      if (found) return 0;  // two of that name: not by picture
      found = p;
    }
  }
  return found;
}

// 1: the title asked for is selected on the row, told by pictures; 0: not there or not sure (the caller goes on as
// before, OCR included); -1: error.
#include "home_row.inc"

#include "title_open.inc"
