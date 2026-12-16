// rp: the word parser. Every name goes through norm() (lower case, no accents, no '-', '_', '.' or spaces), so
// "D-Pad_Right", "dpad-right" and "dpadright" are the same word.
#include "parse.h"

#include "compat.h"

#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { DIR_NONE, DIR_UP, DIR_DOWN, DIR_LEFT, DIR_RIGHT };
enum { STICK_NONE, STICK_L, STICK_R };

typedef struct {
  char alias[40];
  const char *canon;  // the name shown in help and suggestions
  uint32_t buttons;
  int stick, dir, touch;
} Alias;

static Alias A[8192];  // the stick combinations alone are ~3300
static int nA;

// Lower case, accents folded (UTF-8 Latin-1 range), separators dropped.
static void norm(const char *in, char *out, size_t size) {
  size_t o = 0;
  for (const unsigned char *p = (const unsigned char *)in; *p && o + 1 < size; p++) {
    unsigned c = *p;
    if (c == 0xc3 && p[1]) {  // U+00C0..U+00FF
      unsigned d = p[1] | 0x20;  // lower case (0xa0..0xbf)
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
      continue;
    }
    if (c == '-' || c == '_' || c == '.' || c == ' ' || c == '\'') continue;
    out[o++] = (char)tolower((int)c);
  }
  out[o] = 0;
}

static void add(const char *alias, const char *canon, uint32_t buttons, int stick, int dir, int touch) {
  if (nA >= (int)(sizeof(A) / sizeof(A[0]))) return;
  char n[40];
  norm(alias, n, sizeof(n));
  for (int i = 0; i < nA; i++)
    if (!strcmp(A[i].alias, n)) return;  // first meaning wins
  Alias *a = &A[nA++];
  snprintf(a->alias, sizeof(a->alias), "%s", n);
  a->canon = canon;
  a->buttons = buttons;
  a->stick = stick;
  a->dir = dir;
  a->touch = touch;
}

static void addl(const char *canon, uint32_t buttons, const char *const *aliases) {
  add(canon, canon, buttons, STICK_NONE, DIR_NONE, RP_TOUCH_NONE);
  for (; *aliases; aliases++) add(*aliases, canon, buttons, STICK_NONE, DIR_NONE, RP_TOUCH_NONE);
}

#define L(...) ((const char *const[]){__VA_ARGS__, NULL})

static const char *const DIR_LONG[5][8] = {
  {NULL},
  {"up", "arriba", "norte", NULL},
  {"down", "abajo", "sur", NULL},
  {"left", "izquierda", "izq", NULL},
  {"right", "derecha", "der", NULL},
};
static const char *const DIR_SHORT[5][4] = {{NULL}, {"u", "ar", NULL}, {"d", "dn", "ab", NULL}, {"l", "iz", NULL},
                                            {"r", "de", NULL}};
static const char *const DPAD_CANON[5] = {NULL, "dpad-up", "dpad-down", "dpad-left", "dpad-right"};
static const uint32_t DPAD_BIT[5] = {0, RP_DPAD_UP, RP_DPAD_DOWN, RP_DPAD_LEFT, RP_DPAD_RIGHT};
static const char *const LSTICK_CANON[5] = {NULL, "lstick-up", "lstick-down", "lstick-left", "lstick-right"};
static const char *const RSTICK_CANON[5] = {NULL, "rstick-up", "rstick-down", "rstick-left", "rstick-right"};

static void build(void) {
  if (nA) return;
  addl("cross", RP_CROSS, L("x", "cruz", "equis", "a", "btnx", "botonx"));
  addl("circle", RP_CIRCLE, L("o", "circ", "circulo", "circ", "b", "redondo", "bola"));
  addl("square", RP_SQUARE, L("sq", "sqr", "squ", "cuadrado", "cuad", "cuadro"));
  addl("triangle", RP_TRIANGLE, L("t", "tri", "tria", "triang", "triangulo", "y"));
  addl("l1", RP_L1, L("lb", "lbumper", "leftbumper", "bumperl"));
  addl("r1", RP_R1, L("rb", "rbumper", "rightbumper", "bumperr"));
  addl("l2", RP_L2, L("lt", "ltrigger", "lefttrigger", "gatilloizquierdo", "gatilloizq"));
  addl("r2", RP_R2, L("rt", "rtrigger", "righttrigger", "gatilloderecho", "gatilloder"));
  addl("l3", RP_L3, L("lsclick", "leftstickclick", "lstickclick", "lclick", "lsb"));
  addl("r3", RP_R3, L("rsclick", "rightstickclick", "rstickclick", "rclick", "rsb"));
  addl("options", RP_OPTIONS, L("option", "opt", "opts", "opciones", "opcion", "start", "menu"));
  addl("create", RP_CREATE, L("share", "compartir", "crear", "select", "sel", "back"));
  addl("ps", RP_PS, L("psbutton", "botonps", "psbtn", "home", "playstation", "logo", "inicio", "guide"));
  add("touchpad", "touchpad", RP_TOUCHPAD, STICK_NONE, DIR_NONE, RP_TOUCH_CENTER);
  const char *tp[] = {"tp", "tpad", "touch", "trackpad", "panel", "paneltactil", "tactil"};
  for (size_t i = 0; i < sizeof(tp) / sizeof(tp[0]); i++)
    add(tp[i], "touchpad", RP_TOUCHPAD, STICK_NONE, DIR_NONE, RP_TOUCH_CENTER);
  const char *tpbase[] = {"touchpad", "tp", "tpad", "panel", "touch", "trackpad"};
  const char *tpl[] = {"l", "left", "izq", "izquierda", "iz"};
  const char *tpr[] = {"r", "right", "der", "derecha", "de"};
  for (size_t b = 0; b < sizeof(tpbase) / sizeof(tpbase[0]); b++) {
    char n[40];
    for (size_t i = 0; i < sizeof(tpl) / sizeof(tpl[0]); i++) {
      snprintf(n, sizeof(n), "%s%s", tpbase[b], tpl[i]);
      add(n, "touchpad-l", RP_TOUCHPAD, STICK_NONE, DIR_NONE, RP_TOUCH_LEFT);
    }
    for (size_t i = 0; i < sizeof(tpr) / sizeof(tpr[0]); i++) {
      snprintf(n, sizeof(n), "%s%s", tpbase[b], tpr[i]);
      add(n, "touchpad-r", RP_TOUCHPAD, STICK_NONE, DIR_NONE, RP_TOUCH_RIGHT);
    }
  }

  // D-pad: a prefix and a direction ("dpad-right", "d-right", "dr", "dpadr", "flecha derecha"); the bare long
  // direction alone too ("right", "derecha").
  const char *dp[] = {"dpad", "d", "dp", "pad", "dir", "cruceta", "flecha", "arrow", "direccional"};
  for (int d = 1; d <= 4; d++) {
    char n[40];
    add(DPAD_CANON[d], DPAD_CANON[d], DPAD_BIT[d], STICK_NONE, DIR_NONE, RP_TOUCH_NONE);
    for (size_t p = 0; p < sizeof(dp) / sizeof(dp[0]); p++) {
      for (int k = 0; DIR_LONG[d][k]; k++) {
        snprintf(n, sizeof(n), "%s%s", dp[p], DIR_LONG[d][k]);
        add(n, DPAD_CANON[d], DPAD_BIT[d], STICK_NONE, DIR_NONE, RP_TOUCH_NONE);
      }
      for (int k = 0; DIR_SHORT[d][k]; k++) {
        snprintf(n, sizeof(n), "%s%s", dp[p], DIR_SHORT[d][k]);
        add(n, DPAD_CANON[d], DPAD_BIT[d], STICK_NONE, DIR_NONE, RP_TOUCH_NONE);
      }
    }
    for (int k = 0; DIR_LONG[d][k]; k++) add(DIR_LONG[d][k], DPAD_CANON[d], DPAD_BIT[d], STICK_NONE, DIR_NONE, 0);
  }

  // Sticks: a side, an optional "stick" word and a direction ("l-stick-up", "Rstickright", "lsu", "rsr",
  // "left stick up", "joystick izquierdo arriba").
  const char *sl[] = {"l", "left", "izq", "izquierdo", "izquierda"};
  const char *sr[] = {"r", "right", "der", "derecho", "derecha"};
  const char *sw[] = {"stick", "s", "st", "analog", "analogo", "joy", "joystick", "j", "palanca"};
  for (int side = STICK_L; side <= STICK_R; side++) {
    const char *const *sides = side == STICK_L ? sl : sr;
    const char *const *canon = side == STICK_L ? LSTICK_CANON : RSTICK_CANON;
    for (int d = 1; d <= 4; d++) {
      char n[40];
      add(canon[d], canon[d], 0, side, d, RP_TOUCH_NONE);
      for (int s = 0; s < 5; s++)
        for (size_t w = 0; w < sizeof(sw) / sizeof(sw[0]); w++) {
          for (int k = 0; DIR_LONG[d][k]; k++) {
            snprintf(n, sizeof(n), "%s%s%s", sides[s], sw[w], DIR_LONG[d][k]);
            add(n, canon[d], 0, side, d, RP_TOUCH_NONE);
            snprintf(n, sizeof(n), "%s%s%s", sw[w], sides[s], DIR_LONG[d][k]);  // "joystick izquierdo arriba"
            add(n, canon[d], 0, side, d, RP_TOUCH_NONE);
          }
          for (int k = 0; DIR_SHORT[d][k]; k++) {
            snprintf(n, sizeof(n), "%s%s%s", sides[s], sw[w], DIR_SHORT[d][k]);
            add(n, canon[d], 0, side, d, RP_TOUCH_NONE);
          }
        }
    }
  }
}

static const Alias *find(const char *word) {
  char n[64];
  norm(word, n, sizeof(n));
  if (!n[0]) return NULL;
  for (int i = 0; i < nA; i++)
    if (!strcmp(A[i].alias, n)) return &A[i];
  return NULL;
}

// "200ms", "2s", "1.5s", "3seg": milliseconds, or -1.
static int parse_duration(const char *word) {
  char n[64];
  norm(word, n, sizeof(n));
  // norm() dropped the '.', so read the original for the number.
  char *end;
  double v = strtod(word, &end);
  if (end == word || v < 0) return -1;
  char unit[32];
  norm(end, unit, sizeof(unit));
  (void)n;
  if (!strcmp(unit, "ms")) return v <= 600000 ? (int)(v + 0.5) : -1;
  if (!strcmp(unit, "s") || !strcmp(unit, "seg") || !strcmp(unit, "segs") || !strcmp(unit, "sec") ||
      !strcmp(unit, "secs") || !strcmp(unit, "segundo") || !strcmp(unit, "segundos") || !strcmp(unit, "second") ||
      !strcmp(unit, "seconds"))
    return v <= 600 ? (int)(v * 1000 + 0.5) : -1;
  return -1;
}

static int levenshtein(const char *a, const char *b) {
  size_t la = strlen(a), lb = strlen(b);
  if (la > 39 || lb > 39) return 99;
  int d[40][40];
  for (size_t i = 0; i <= la; i++) d[i][0] = (int)i;
  for (size_t j = 0; j <= lb; j++) d[0][j] = (int)j;
  for (size_t i = 1; i <= la; i++)
    for (size_t j = 1; j <= lb; j++) {
      int c = a[i - 1] == b[j - 1] ? 0 : 1;
      int m = d[i - 1][j] + 1;
      if (d[i][j - 1] + 1 < m) m = d[i][j - 1] + 1;
      if (d[i - 1][j - 1] + c < m) m = d[i - 1][j - 1] + c;
      d[i][j] = m;
    }
  return d[la][lb];
}

// The closest command names to an unknown word, as "a, b, c".
static void suggest(const char *word, char *out, size_t size) {
  char n[64];
  norm(word, n, sizeof(n));
  const char *best[6] = {0};
  int bestd[6];
  int nb = 0;
  int limit = strlen(n) <= 3 ? 1 : 2 + (int)strlen(n) / 4;
  for (int i = 0; i < nA; i++) {
    int dist = levenshtein(n, A[i].alias);
    if (strlen(n) >= 2 && !strncmp(A[i].alias, n, strlen(n))) dist = dist < 1 ? dist : 1;  // a prefix is close
    if (dist > limit) continue;
    int dup = -1;
    for (int k = 0; k < nb; k++)
      if (best[k] == A[i].canon) dup = k;
    if (dup >= 0) {
      if (dist < bestd[dup]) bestd[dup] = dist;
      continue;
    }
    if (nb < 6) { best[nb] = A[i].canon; bestd[nb++] = dist; continue; }
    int worst = 0;
    for (int k = 1; k < nb; k++)
      if (bestd[k] > bestd[worst]) worst = k;
    if (dist < bestd[worst]) { best[worst] = A[i].canon; bestd[worst] = dist; }
  }
  for (int i = 0; i < nb; i++)  // closest first
    for (int j = i + 1; j < nb; j++)
      if (bestd[j] < bestd[i]) {
        int td = bestd[i]; bestd[i] = bestd[j]; bestd[j] = td;
        const char *tb = best[i]; best[i] = best[j]; best[j] = tb;
      }
  out[0] = 0;
  for (int i = 0; i < nb && i < 5; i++) {
    size_t l = strlen(out);
    snprintf(out + l, size - l, "%s%s", i ? ", " : "", best[i]);
  }
}

static int is_word(const char *w, const char *const *names) {
  char n[64];
  norm(w, n, sizeof(n));
  for (; *names; names++)
    if (!strcmp(n, *names)) return 1;
  return 0;
}

static const char *const SHOT_WORDS[] = {"screenshot", "ss", "captura", "capture", "snap", "foto", "pantallazo",
                                         "screen", NULL};
static const char *const OCR_WORDS[] = {"ocr", "leer", "read", "texto", "text", NULL};
static const char *const HOME_WORDS[] = {"gohome", "irinicio", "irainicio", "pantallainicio", "homescreen", NULL};
static const char *const GOTO_WORDS[] = {"goto", "go", "select", "seleccionar", "ir", "ira", "buscar", "find", NULL};
static const char *const OPEN_WORDS[] = {"open", "abrir", "launch", "lanzar", "run", "ejecutar", "start", "play",
                                         "jugar", NULL};
static const char *const GAME_WORDS[] = {"game", "games", "juego", "juegos", "g", NULL};
static const char *const MEDIA_WORDS[] = {"media", "multimedia", "m", NULL};
static const char *const APPLICATION_WORDS[] = {"app", "apps", "application", "applications", "aplicacion",
                                                "aplicaciones", NULL};
static const char *const SCAN_WORDS[] = {"scan", "escanear", "escaneo", "listar", NULL};

static int ends_with_png(const char *s) {
  size_t l = strlen(s);
  return l > 4 && (!strcmp(s + l - 4, ".png") || !strcmp(s + l - 4, ".PNG"));
}

// Reads up to 4 numbers for ocr from words[i..], accepting "(200,200) (400,400)", "200,200 400,400",
// "200 200 400 400" and "(200,200)(400,400)". Returns how many words it used, or -1.
static int parse_box(char **words, int n, int i, int v[4]) {
  int got = 0, used = 0;
  while (i + used < n && got < 4) {
    const char *w = words[i + used];
    int only = 1;
    for (const char *p = w; *p; p++)
      if (!isdigit((unsigned char)*p) && !strchr("(),[];x ", *p)) only = 0;
    if (!only || !*w) break;
    for (const char *p = w; *p && got < 4;) {
      if (isdigit((unsigned char)*p)) {
        char *end;
        v[got++] = (int)strtol(p, &end, 10);
        p = end;
      } else {
        p++;
      }
    }
    used++;
  }
  return got == 4 ? used : -1;
}

static int parse_press(const char *word, Action *a, char *err, size_t err_size) {
  char buf[128];
  snprintf(buf, sizeof(buf), "%s", word);
  // NxBUTTON: repeat.
  char *p = buf;
  int repeat = 1;
  if (isdigit((unsigned char)*p)) {
    char *end;
    long r = strtol(p, &end, 10);
    if ((*end == 'x' || *end == 'X') && end[1]) {
      if (r < 1 || r > 999) { snprintf(err, err_size, "«%s»: se repite entre 1 y 999 veces", word); return -1; }
      repeat = (int)r;
      p = end + 1;
    }
  }
  // BUTTON:DURATION: hold.
  int hold = 0;
  char *colon = strchr(p, ':');
  if (colon) {
    *colon = 0;
    hold = parse_duration(colon + 1);
    if (hold <= 0) { snprintf(err, err_size, "«%s»: después de ':' va cuánto mantener, p. ej. ps:1s o r2:500ms", word); return -1; }
  }
  memset(a, 0, sizeof(*a));
  a->kind = ACT_PRESS;
  a->repeat = repeat;
  a->hold_ms = hold;
  snprintf(a->text, sizeof(a->text), "%s", word);
  // A+B: together.
  for (char *save = NULL, *tok = strtok_r(p, "+", &save); tok; tok = strtok_r(NULL, "+", &save)) {
    const Alias *al = find(tok);
    if (!al) {
      char s[256];
      suggest(tok, s, sizeof(s));
      if (s[0]) snprintf(err, err_size, "no entiendo «%s». ¿Quisiste decir: %s?", tok, s);
      else snprintf(err, err_size, "no entiendo «%s»", tok);
      return -1;
    }
    a->buttons |= al->buttons;
    if (al->touch) a->touch = al->touch;
    if (al->stick) {
      int16_t x = al->dir == DIR_LEFT ? -32767 : al->dir == DIR_RIGHT ? 32767 : 0;
      int16_t y = al->dir == DIR_UP ? -32767 : al->dir == DIR_DOWN ? 32767 : 0;
      if (al->stick == STICK_L) { if (x) a->lx = x; if (y) a->ly = y; }
      else { if (x) a->rx = x; if (y) a->ry = y; }
    }
  }
  return 0;
}

int rp_parse(char **words, int n, Action *out, int max, char *err, size_t err_size) {
  build();
  int count = 0;
  for (int i = 0; i < n; i++) {
    const char *w = words[i];
    if (!*w) continue;
    if (count >= max) { snprintf(err, err_size, "demasiados comandos (máximo %d)", max); return -1; }
    Action *a = &out[count];
    memset(a, 0, sizeof(*a));
    snprintf(a->text, sizeof(a->text), "%s", w);

    int ms = parse_duration(w);
    if (ms >= 0) { a->kind = ACT_SLEEP; a->sleep_ms = ms; count++; continue; }

    // screenshot, screenshot=file.png, screenshot:file.png, screenshot file.png
    char head[64];
    snprintf(head, sizeof(head), "%s", w);
    char *sep = strpbrk(head, "=:");
    if (sep) *sep = 0;
    if (is_word(head, SHOT_WORDS)) {
      a->kind = ACT_SCREENSHOT;
      if (sep) snprintf(a->path, sizeof(a->path), "%s", w + (sep - head) + 1);
      else if (i + 1 < n && ends_with_png(words[i + 1])) snprintf(a->path, sizeof(a->path), "%s", words[++i]);
      count++;
      continue;
    }
    if (is_word(w, HOME_WORDS)) { a->kind = ACT_HOME; count++; continue; }
    // goto|open game|media|app TITLE: app checks Multimedia first, then Juegos if absent.
    if ((is_word(w, GOTO_WORDS) || is_word(w, OPEN_WORDS)) && i + 1 < n &&
        (is_word(words[i + 1], GAME_WORDS) || is_word(words[i + 1], MEDIA_WORDS) ||
         is_word(words[i + 1], APPLICATION_WORDS))) {
      a->kind = ACT_GOTO;
      a->open = is_word(w, OPEN_WORDS);
      a->category = is_word(words[i + 1], GAME_WORDS) ? RP_CAT_GAME :
                    is_word(words[i + 1], MEDIA_WORDS) ? RP_CAT_MEDIA : RP_CAT_AUTO;
      if (i + 2 >= n || !words[i + 2][0]) {
        snprintf(err, err_size, "«%s %s» necesita el nombre del título, entre comillas si tiene espacios", w, words[i + 1]);
        return -1;
      }
      snprintf(a->title, sizeof(a->title), "%s", words[i + 2]);
      snprintf(a->text, sizeof(a->text), "%s %s \"%s\"", w, words[i + 1], words[i + 2]);
      i += 2;
      // "@9": where a scan found it in the library; rp goes there and checks the name instead of searching.
      if (i + 1 < n && words[i + 1][0] == '@') {
        char *end;
        long v = strtol(words[i + 1] + 1, &end, 10);
        if (*end || v < 1 || v > 2000) {
          snprintf(err, err_size, "«%s»: el lugar en la biblioteca va como @9 (del 1 al 2000)", words[i + 1]);
          return -1;
        }
        a->index = (int)v;
        i++;
      }
      count++;
      continue;
    }
    // scan game|media: every title of that library, its name and its cover (one JSON line each on stdout).
    if (is_word(w, SCAN_WORDS) && i + 1 < n && (is_word(words[i + 1], GAME_WORDS) || is_word(words[i + 1], MEDIA_WORDS))) {
      a->kind = ACT_SCAN;
      a->category = is_word(words[i + 1], GAME_WORDS) ? RP_CAT_GAME : RP_CAT_MEDIA;
      snprintf(a->text, sizeof(a->text), "%s %s", w, words[i + 1]);
      i++;
      count++;
      continue;
    }
    if (is_word(w, OCR_WORDS)) {
      int v[4];
      int used = parse_box(words, n, i + 1, v);
      if (used < 0) { snprintf(err, err_size, "ocr necesita una caja: ocr (x1,y1) (x2,y2)"); return -1; }
      i += used;
      a->kind = ACT_OCR;
      a->x1 = v[0] < v[2] ? v[0] : v[2];
      a->x2 = v[0] < v[2] ? v[2] : v[0];
      a->y1 = v[1] < v[3] ? v[1] : v[3];
      a->y2 = v[1] < v[3] ? v[3] : v[1];
      if (a->x2 - a->x1 < 4 || a->y2 - a->y1 < 4) { snprintf(err, err_size, "la caja del ocr es demasiado chica"); return -1; }
      count++;
      continue;
    }
    // A bare number is almost always a pause without its unit.
    char *end;
    strtod(w, &end);
    if (end != w && !*end) { snprintf(err, err_size, "«%s»: ¿%sms o %ss? Las pausas llevan unidad", w, w, w); return -1; }
    if (parse_press(w, a, err, err_size)) return -1;
    count++;
  }
  return count;
}

uint32_t rp_button_bits(const char *word) {
  build();
  const Alias *a = find(word);
  return a && !a->stick && !a->touch ? a->buttons : 0;
}

void rp_print_commands(void *file) {
  FILE *f = file;
  fprintf(f,
          "Botones:   cross (x, cruz, a)  circle (o, circulo, b)  square (sq, cuadrado)  triangle (t, tri, y)\n"
          "           l1 (lb)  r1 (rb)  l2 (lt)  r2 (rt)  l3 (lsclick)  r3 (rsclick)\n"
          "           ps (home, ps-button)  options (start, opt)  create (share, select)\n"
          "           touchpad (tp)  touchpad-l (tpl)  touchpad-r (tpr)\n"
          "D-pad:     dpad-up (du, d-up, up, arriba)  dpad-down (dd)  dpad-left (dl)  dpad-right (dr, d-right)\n"
          "Sticks:    lstick-up (lsu, l-stick-up)  lstick-down (lsd)  lstick-left (lsl)  lstick-right (lsr)\n"
          "           rstick-up (rsu)  rstick-down (rsd)  rstick-left (rsl)  rstick-right (rsr, Rstickright)\n"
          "Pausas:    200ms  2s  1.5s   (sin pausa explícita, 50 ms entre comandos)\n"
          "Repetir:   5xdr = dpad-right 5 veces, 50 ms entre cada una\n"
          "Mantener:  ps:1s  r2:500ms      Juntos: l1+r1\n"
          "Pantalla:  screenshot [archivo.png]   ocr (x1,y1) (x2,y2)\n"
          "Títulos:   gohome   goto|open game|media \"nombre\" [@N]   scan game|media (JSON; portadas en RP_COVERS)\n");
}
