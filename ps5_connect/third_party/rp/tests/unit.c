// rp_unit: the word parser and the credentials file, without chiaki or a console. Every value is invented.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include "compat.h"
#include "creds.h"
#include "parse.h"

#ifdef _WIN32
#include <direct.h>
#include <io.h>
static char *make_temp_dir(char *tmpl) {
  if (_mktemp_s(tmpl, strlen(tmpl) + 1) || _mkdir(tmpl)) return NULL;
  return tmpl;
}
#define setenv(k, v, o) _putenv_s(k, v)
#define MODE_600(st) 1  // Windows: the file lives in the user's profile; there is no mode to check
#else
static char *make_temp_dir(char *tmpl) { return mkdtemp(tmpl); }
#define MODE_600(st) (((st).st_mode & 0777) == 0600)
#endif

static int pass, fail;
#define CHECK(name, cond) do { if (cond) { pass++; } else { fail++; printf("FAIL %s (line %d)\n", name, __LINE__); } } while (0)

static Action A[64];
static char err[512];

static int parse_str(const char *s) {
  static char buf[1024];
  static char *w[64];
  snprintf(buf, sizeof(buf), "%s", s);
  int n = 0;
  for (char *save = NULL, *t = strtok_r(buf, " ", &save); t && n < 64; t = strtok_r(NULL, " ", &save)) w[n++] = t;
  err[0] = 0;
  return rp_parse(w, n, A, 64, err, sizeof(err));
}

static uint32_t one(const char *word) {
  int n = parse_str(word);
  return n == 1 && A[0].kind == ACT_PRESS ? A[0].buttons : 0xffffffffu;
}

int main(void) {
  // The user's example line.
  int n = parse_str("r1 200ms dpad-right    x square triangle 350ms cross");
  CHECK("example count", n == 8);
  CHECK("example r1", A[0].kind == ACT_PRESS && A[0].buttons == RP_R1);
  CHECK("example 200ms", A[1].kind == ACT_SLEEP && A[1].sleep_ms == 200);
  CHECK("example dpad-right", A[2].buttons == RP_DPAD_RIGHT);
  CHECK("example x is cross", A[3].buttons == RP_CROSS);
  CHECK("example square", A[4].buttons == RP_SQUARE);
  CHECK("example triangle", A[5].buttons == RP_TRIANGLE);
  CHECK("example 350ms", A[6].kind == ACT_SLEEP && A[6].sleep_ms == 350);
  CHECK("example cross", A[7].buttons == RP_CROSS);

  // The user's script words.
  const char *right[] = {"dpad-right", "dr", "d-right", "dpad-r", "DPad_Right", "dpadright", "right", "derecha",
                         "flecha-derecha", "d-der"};
  for (size_t i = 0; i < sizeof(right) / sizeof(right[0]); i++) CHECK(right[i], one(right[i]) == RP_DPAD_RIGHT);
  const char *tri[] = {"t", "tri", "triangle", "triangulo", "triángulo", "Triangle", "TRI", "y"};
  for (size_t i = 0; i < sizeof(tri) / sizeof(tri[0]); i++) CHECK(tri[i], one(tri[i]) == RP_TRIANGLE);
  CHECK("du", one("du") == RP_DPAD_UP);
  CHECK("dd", one("dd") == RP_DPAD_DOWN);
  CHECK("dl", one("dl") == RP_DPAD_LEFT);
  CHECK("options", one("options") == RP_OPTIONS);
  CHECK("start", one("start") == RP_OPTIONS);
  CHECK("select", one("select") == RP_CREATE);
  CHECK("create", one("create") == RP_CREATE);
  CHECK("share", one("share") == RP_CREATE);
  CHECK("L1", one("L1") == RP_L1);
  CHECK("l1", one("l1") == RP_L1);
  CHECK("r2", one("r2") == RP_R2);
  CHECK("PS-button", one("PS-button") == RP_PS);
  CHECK("ps", one("ps") == RP_PS);
  CHECK("o", one("o") == RP_CIRCLE);
  CHECK("círculo", one("círculo") == RP_CIRCLE);
  CHECK("cuadrado", one("cuadrado") == RP_SQUARE);
  CHECK("cruz", one("cruz") == RP_CROSS);

  n = parse_str("touchpad-r");
  CHECK("touchpad-r", n == 1 && A[0].buttons == RP_TOUCHPAD && A[0].touch == RP_TOUCH_RIGHT);
  n = parse_str("tpl");
  CHECK("tpl", n == 1 && A[0].touch == RP_TOUCH_LEFT);
  n = parse_str("touchpad");
  CHECK("touchpad", n == 1 && A[0].touch == RP_TOUCH_CENTER);
  n = parse_str("l-stickup");
  CHECK("l-stickup", n == 1 && A[0].buttons == 0 && A[0].ly == -32767 && A[0].lx == 0);
  n = parse_str("Rstickright");
  CHECK("Rstickright", n == 1 && A[0].rx == 32767 && A[0].ry == 0);
  n = parse_str("joystick-derecho-abajo");
  CHECK("joystick-derecho-abajo", n == 1 && A[0].ry == 32767);
  n = parse_str("lsd");
  CHECK("lsd", n == 1 && A[0].ly == 32767);
  n = parse_str("rsl");
  CHECK("rsl", n == 1 && A[0].rx == -32767);

  // Repeat, hold, together, pauses.
  n = parse_str("5xdr");
  CHECK("5xdr", n == 1 && A[0].repeat == 5 && A[0].buttons == RP_DPAD_RIGHT);
  n = parse_str("2xx");
  CHECK("2xx", n == 1 && A[0].repeat == 2 && A[0].buttons == RP_CROSS);
  n = parse_str("ps:1s");
  CHECK("ps:1s", n == 1 && A[0].hold_ms == 1000 && A[0].buttons == RP_PS);
  n = parse_str("r2:500ms");
  CHECK("r2:500ms", n == 1 && A[0].hold_ms == 500);
  n = parse_str("l1+r1");
  CHECK("l1+r1", n == 1 && A[0].buttons == (RP_L1 | RP_R1));
  n = parse_str("2s 1.5s 3seg");
  CHECK("seconds", n == 3 && A[0].sleep_ms == 2000 && A[1].sleep_ms == 1500 && A[2].sleep_ms == 3000);

  // Screen.
  n = parse_str("screenshot");
  CHECK("screenshot", n == 1 && A[0].kind == ACT_SCREENSHOT && !A[0].path[0]);
  n = parse_str("screenshot out.png ps");
  CHECK("screenshot file", n == 2 && !strcmp(A[0].path, "out.png") && A[1].buttons == RP_PS);
  n = parse_str("screenshot=a.png");
  CHECK("screenshot=", n == 1 && !strcmp(A[0].path, "a.png"));
  n = parse_str("ocr (200,200) (400,400) ps");
  CHECK("ocr parens", n == 2 && A[0].kind == ACT_OCR && A[0].x1 == 200 && A[0].y1 == 200 && A[0].x2 == 400 &&
                          A[0].y2 == 400 && A[1].buttons == RP_PS);
  n = parse_str("ocr 400,400 200,200");
  CHECK("ocr commas, swapped", n == 1 && A[0].x1 == 200 && A[0].x2 == 400);
  n = parse_str("ocr 10 20 300 400");
  CHECK("ocr spaces", n == 1 && A[0].x1 == 10 && A[0].y1 == 20 && A[0].x2 == 300 && A[0].y2 == 400);
  n = parse_str("ocr (1,1)");
  CHECK("ocr needs a box", n == -1 && strstr(err, "caja"));

  // Titles: goto|open game|media NAME (the name is one word: quoted on the command line).
  n = parse_str("goto game Wukong");
  CHECK("goto game", n == 1 && A[0].kind == ACT_GOTO && A[0].category == RP_CAT_GAME && !A[0].open &&
                         !strcmp(A[0].title, "Wukong"));
  n = parse_str("abrir multimedia VLC ps");
  CHECK("abrir multimedia, then a press", n == 2 && A[0].kind == ACT_GOTO && A[0].category == RP_CAT_MEDIA &&
                                              A[0].open && !strcmp(A[0].title, "VLC") && A[1].buttons == RP_PS);
  n = parse_str("open app YouTube");
  CHECK("open app searches media before games", n == 1 && A[0].kind == ACT_GOTO && A[0].category == RP_CAT_AUTO &&
                                                   A[0].open && !strcmp(A[0].title, "YouTube"));
  n = parse_str("open juego");
  CHECK("open without a name fails", n == -1 && strstr(err, "nombre"));
  n = parse_str("start");
  CHECK("start alone is still options", n == 1 && A[0].buttons == RP_OPTIONS);
  n = parse_str("gohome");
  CHECK("gohome", n == 1 && A[0].kind == ACT_HOME);
  n = parse_str("open media VLC @9");
  CHECK("open with a library place", n == 1 && A[0].kind == ACT_GOTO && A[0].open && A[0].index == 9 &&
        !strcmp(A[0].title, "VLC"));
  n = parse_str("goto game Wukong");
  CHECK("no place: search", n == 1 && A[0].index == 0);
  n = parse_str("open media VLC @0");
  CHECK("place 0 refused", n == -1);
  n = parse_str("open media VLC @x");
  CHECK("place not a number refused", n == -1);
  n = parse_str("scan media");
  CHECK("scan media", n == 1 && A[0].kind == ACT_SCAN && A[0].category == RP_CAT_MEDIA);
  n = parse_str("escanear juegos");
  CHECK("escanear juegos", n == 1 && A[0].kind == ACT_SCAN && A[0].category == RP_CAT_GAME);

  // Errors with suggestions.
  n = parse_str("ps trianglee");
  CHECK("unknown word fails", n == -1);
  CHECK("suggests triangle", strstr(err, "triangle") != NULL);
  n = parse_str("dpad-rigth");
  CHECK("suggests dpad-right", n == -1 && strstr(err, "dpad-right"));
  n = parse_str("optons");
  CHECK("suggests options", n == -1 && strstr(err, "options"));
  n = parse_str("200");
  CHECK("bare number fails", n == -1 && strstr(err, "200ms"));
  n = parse_str("ps:abc");
  CHECK("bad hold fails", n == -1);

  // Credentials file.
#ifdef _WIN32
  char dir[512];
  snprintf(dir, sizeof(dir), "%s\\rpunitXXXXXX", getenv("TEMP") ? getenv("TEMP") : ".");
#else
  char dir[] = "/tmp/rpunitXXXXXX";
#endif
  if (!make_temp_dir(dir)) return 1;
  char path[256];
  snprintf(path, sizeof(path), "%s/credentials", dir);
  setenv("RP_CREDENTIALS", path, 1);
  Profile p[8];
  CHECK("no file, no profiles", creds_load(p, 8, err, sizeof(err)) == 0);
  Profile a = {0}, b = {0};
  snprintf(a.name, sizeof(a.name), "Alpha");
  snprintf(a.account_b64, sizeof(a.account_b64), "AQIDBAUGBwg=");
  snprintf(b.name, sizeof(b.name), "Beta");
  snprintf(b.account_b64, sizeof(b.account_b64), "CAcGBQQDAgE=");
  b.paired = true;
  memset(b.regist_key, 0x41, 16);
  memset(b.rp_key, 0x07, 16);
  CHECK("save a", creds_save(&a, err, sizeof(err)) == 0);
  CHECK("save b", creds_save(&b, err, sizeof(err)) == 0);
  struct stat st;
  CHECK("mode 600", !stat(path, &st) && MODE_600(st));
  n = creds_load(p, 8, err, sizeof(err));
  CHECK("two profiles, in order", n == 2 && !strcmp(p[0].name, "Alpha") && !strcmp(p[1].name, "Beta"));
  CHECK("unpaired", !p[0].paired);
  CHECK("paired keys", p[1].paired && p[1].regist_key[0] == 0x41 && p[1].rp_key[15] == 0x07);
  a.paired = true;
  memset(a.regist_key, 0x31, 16);
  memset(a.rp_key, 0x32, 16);
  CHECK("replace a", creds_save(&a, err, sizeof(err)) == 0);
  n = creds_load(p, 8, err, sizeof(err));
  CHECK("replaced in place", n == 2 && !strcmp(p[0].name, "Alpha") && p[0].paired && p[0].regist_key[0] == 0x31);
  char bak[300];
  snprintf(bak, sizeof(bak), "%s.bak", path);
  CHECK("backup kept, mode 600", !stat(bak, &st) && MODE_600(st));
  FILE *f = fopen(path, "r");
  char line[256] = {0};
  if (f) { if (!fgets(line, sizeof(line), f)) line[0] = 0; fclose(f); }
  CHECK("one line per profile",
        !strcmp(line, "Alpha AQIDBAUGBwg= 31313131313131313131313131313131 32323232323232323232323232323232\n"));
  CHECK("name check", creds_valid_name("Enrique_Wood-2") && !creds_valid_name("con espacio") && !creds_valid_name(""));

  // Login passcode: digits or buttons, with the console's table (←1 ↑2 →3 ↓4 R1 5 R2 6 L1 7 L2 8 △9 □0).
  char pc[8];
  CHECK("passcode digits", !creds_passcode_digits("2250", pc, err, sizeof(err)) && !strcmp(pc, "2250"));
  CHECK("passcode with spaces", !creds_passcode_digits("22 50", pc, err, sizeof(err)) && !strcmp(pc, "2250"));
  CHECK("passcode buttons", !creds_passcode_digits("up up r1 square", pc, err, sizeof(err)) && !strcmp(pc, "2250"));
  CHECK("passcode aliases", !creds_passcode_digits("dl,du,R2,triangulo", pc, err, sizeof(err)) && !strcmp(pc, "1269"));
  CHECK("passcode all ten", !creds_passcode_digits("left right down l1", pc, err, sizeof(err)) && !strcmp(pc, "1347"));
  CHECK("passcode l2 sq", !creds_passcode_digits("l2 l2 sq tri", pc, err, sizeof(err)) && !strcmp(pc, "8809"));
  CHECK("passcode glyphs",
        !creds_passcode_digits("\xe2\x86\x91\xe2\x86\x91 R1 \xe2\x96\xa1", pc, err, sizeof(err)) && !strcmp(pc, "2250"));
  CHECK("passcode: cross is not a passcode button", creds_passcode_digits("up up r1 cross", pc, err, sizeof(err)) == -1);
  CHECK("passcode: 3 digits", creds_passcode_digits("225", pc, err, sizeof(err)) == -1);
  CHECK("passcode: 5 buttons", creds_passcode_digits("up up up up up", pc, err, sizeof(err)) == -1);

  Profile c = b;
  snprintf(c.passcode, sizeof(c.passcode), "2250");
  CHECK("save passcode", creds_save(&c, err, sizeof(err)) == 0);
  n = creds_load(p, 8, err, sizeof(err));
  CHECK("passcode read back", n == 2 && !strcmp(p[1].name, "Beta") && !strcmp(p[1].passcode, "2250") && p[1].paired);
  CHECK("no passcode on the other", !p[0].passcode[0]);
  f = fopen(path, "r");
  char l2[256] = {0};
  if (f) { if (!fgets(l2, sizeof(l2), f) || !fgets(l2, sizeof(l2), f)) l2[0] = 0; fclose(f); }
  CHECK("passcode is the 5th field", strlen(l2) > 6 && !strcmp(l2 + strlen(l2) - 6, " 2250\n"));
  f = fopen(path, "a");
  if (f) { fputs("Gamma AQIDBAUGBwg= - - 12x4\n", f); fclose(f); }
  CHECK("bad passcode field refused", creds_load(p, 8, err, sizeof(err)) == -1);

  printf("unit: %d passed, %d failed\n", pass, fail);
  return fail ? 1 : 0;
}
