#include "creds.h"

#include "compat.h"
#include "parse.h"

#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#ifdef _WIN32
#include <io.h>
#include <windows.h>
#endif

const char *creds_path(void) {
  static char path[1024];
  const char *env = getenv("RP_CREDENTIALS");
  if (env && *env) return env;
#ifdef _WIN32
  snprintf(path, sizeof(path), "%s\\.credentials", rp_home());
#else
  snprintf(path, sizeof(path), "%s/.credentials", rp_home());
#endif
  return path;
}

bool creds_valid_name(const char *name) {
  size_t n = strlen(name);
  if (!n || n > 63) return false;
  for (const char *p = name; *p; p++)
    if (!isalnum((unsigned char)*p) && !strchr("-_.", *p)) return false;
  return true;
}

static bool from_hex(const char *s, uint8_t *out, size_t n) {
  if (strlen(s) != 2 * n) return false;
  for (size_t i = 0; i < n; i++) {
    unsigned v;
    if (!isxdigit((unsigned char)s[2 * i]) || !isxdigit((unsigned char)s[2 * i + 1])) return false;
    sscanf(s + 2 * i, "%2x", &v);
    out[i] = (uint8_t)v;
  }
  return true;
}

static void to_hex(const uint8_t *in, size_t n, char *out) {
  static const char h[] = "0123456789abcdef";
  for (size_t i = 0; i < n; i++) {
    out[2 * i] = h[in[i] >> 4];
    out[2 * i + 1] = h[in[i] & 15];
  }
  out[2 * n] = 0;
}

static bool four_digits(const char *s) {
  if (strlen(s) != 4) return false;
  for (const char *c = s; *c; c++)
    if (!isdigit((unsigned char)*c)) return false;
  return true;
}

static int parse_line(char *line, Profile *p) {
  char *f[5];
  int n = 0;
  for (char *save = NULL, *t = strtok_r(line, " \t\r\n", &save); t && n < 5; t = strtok_r(NULL, " \t\r\n", &save))
    f[n++] = t;
  if (n < 2 || n == 3) return -1;
  memset(p, 0, sizeof(*p));
  if (!creds_valid_name(f[0]) || strlen(f[1]) >= sizeof(p->account_b64)) return -1;
  snprintf(p->name, sizeof(p->name), "%s", f[0]);
  snprintf(p->account_b64, sizeof(p->account_b64), "%s", f[1]);
  if (n >= 4 && strcmp(f[2], "-") && strcmp(f[3], "-")) {
    if (!from_hex(f[2], p->regist_key, 16) || !from_hex(f[3], p->rp_key, 16)) return -1;
    p->paired = true;
  }
  if (n == 5) {
    if (!four_digits(f[4])) return -1;
    snprintf(p->passcode, sizeof(p->passcode), "%s", f[4]);
  }
  return 0;
}

int creds_passcode_digits(const char *typed, char *out, char *err, size_t err_size) {
  // The console's passcode screen: each button is a digit.
  static const struct { uint32_t bit; char digit; } MAP[] = {
    {RP_DPAD_LEFT, '1'}, {RP_DPAD_UP, '2'}, {RP_DPAD_RIGHT, '3'}, {RP_DPAD_DOWN, '4'}, {RP_R1, '5'},
    {RP_R2, '6'}, {RP_L1, '7'}, {RP_L2, '8'}, {RP_TRIANGLE, '9'}, {RP_SQUARE, '0'},
  };
  char buf[128], digits[8] = {0};
  int n = 0;
  snprintf(buf, sizeof(buf), "%s", typed);
  // UTF-8 arrows and shapes as the console draws them, read as words.
  static const struct { const char *glyph, *word; } GLYPHS[] = {
    {"\xe2\x86\x90", " left "}, {"\xe2\x86\x91", " up "}, {"\xe2\x86\x92", " right "}, {"\xe2\x86\x93", " down "},
    {"\xe2\x96\xb3", " triangle "}, {"\xe2\x96\xa1", " square "},
  };
  char wide[512] = {0};
  for (const char *s = buf; *s;) {
    bool hit = false;
    for (size_t g = 0; g < sizeof(GLYPHS) / sizeof(GLYPHS[0]); g++) {
      size_t gl = strlen(GLYPHS[g].glyph);
      if (!strncmp(s, GLYPHS[g].glyph, gl)) {
        strncat(wide, GLYPHS[g].word, sizeof(wide) - strlen(wide) - 1);
        s += gl;
        hit = true;
        break;
      }
    }
    if (!hit) {
      size_t l = strlen(wide);
      if (l + 1 < sizeof(wide)) { wide[l] = *s; wide[l + 1] = 0; }
      s++;
    }
  }
  bool all_digits = true;
  for (const char *c = wide; *c; c++)
    if (!isdigit((unsigned char)*c) && !isspace((unsigned char)*c) && *c != '-') all_digits = false;
  if (all_digits) {
    for (const char *c = wide; *c && n < 5; c++)
      if (isdigit((unsigned char)*c)) digits[n++] = *c;
  } else {
    for (char *save = NULL, *t = strtok_r(wide, " \t,;+-", &save); t; t = strtok_r(NULL, " \t,;+-", &save)) {
      uint32_t bits = rp_button_bits(t);
      char d = 0;
      for (size_t k = 0; k < sizeof(MAP) / sizeof(MAP[0]); k++)
        if (bits == MAP[k].bit) d = MAP[k].digit;
      if (!d) {
        snprintf(err, err_size, "«%s» no es un botón del código (←↑→↓, R1, R2, L1, L2, △ o □)", t);
        return -1;
      }
      if (n < 5) digits[n] = d;
      n++;
    }
  }
  if (n != 4) {
    snprintf(err, err_size, "el código de acceso son 4 dígitos o 4 botones");
    return -1;
  }
  memcpy(out, digits, 5);
  return 0;
}

int creds_load(Profile *out, int max, char *err, size_t err_size) {
  FILE *f = fopen(creds_path(), "r");
  if (!f) {
    if (errno == ENOENT) return 0;
    snprintf(err, err_size, "no puedo leer %s: %s", creds_path(), strerror(errno));
    return -1;
  }
#ifndef _WIN32  // on Windows the file sits in the user's profile, whose folder only that user can read
  struct stat st;
  if (!fstat(fileno(f), &st) && (st.st_mode & 077))
    fprintf(stderr, "aviso: %s lo pueden leer otros usuarios; chmod 600 %s\n", creds_path(), creds_path());
#endif
  char line[512];
  int n = 0, lineno = 0;
  while (fgets(line, sizeof(line), f)) {
    lineno++;
    char *s = line;
    while (isspace((unsigned char)*s)) s++;
    if (!*s || *s == '#') continue;
    if (n >= max) break;
    if (parse_line(s, &out[n])) {
      snprintf(err, err_size, "%s, línea %d: el formato es <perfil> <AccountId base64> [<RegistKey hex> <RP-Key hex> "
                              "[<código de acceso, 4 dígitos>]]",
               creds_path(), lineno);
      memset(line, 0, sizeof(line));
      fclose(f);
      return -1;
    }
    n++;
  }
  memset(line, 0, sizeof(line));
  fclose(f);
  return n;
}

static void write_profile(FILE *out, const Profile *p) {
  char rk[33] = "-", key[33] = "-";
  if (p->paired) { to_hex(p->regist_key, 16, rk); to_hex(p->rp_key, 16, key); }
  if (p->passcode[0]) fprintf(out, "%s %s %s %s %s\n", p->name, p->account_b64, rk, key, p->passcode);
  else fprintf(out, "%s %s %s %s\n", p->name, p->account_b64, rk, key);
  memset(rk, 0, sizeof(rk));
  memset(key, 0, sizeof(key));
}

int creds_save(const Profile *p, char *err, size_t err_size) {
  const char *path = creds_path();
  char tmp[1100], bak[1100];
  snprintf(tmp, sizeof(tmp), "%s.tmp", path);
  snprintf(bak, sizeof(bak), "%s.bak", path);
#ifdef _WIN32
  FILE *out = fopen(tmp, "w");
  if (!out) { snprintf(err, err_size, "no puedo escribir %s: %s", tmp, strerror(errno)); return -1; }
#else
  int fd = open(tmp, O_WRONLY | O_CREAT | O_TRUNC, 0600);
  if (fd < 0) { snprintf(err, err_size, "no puedo escribir %s: %s", tmp, strerror(errno)); return -1; }
  fchmod(fd, 0600);
  FILE *out = fdopen(fd, "w");
#endif
  FILE *in = fopen(path, "r");
  bool replaced = false;
  char line[512], copy[512];
  if (in) {
    while (fgets(line, sizeof(line), in)) {
      snprintf(copy, sizeof(copy), "%s", line);
      char *s = copy;
      while (isspace((unsigned char)*s)) s++;
      char *save = NULL, *name = strtok_r(s, " \t\r\n", &save);
      if (!name || *name == '#' || strcmp(name, p->name)) {
        fputs(line, out);
      } else if (!replaced) {  // the profile keeps its place; a second line with its name goes away
        write_profile(out, p);
        replaced = true;
      }
    }
    fclose(in);
  }
  if (!replaced) write_profile(out, p);
  memset(line, 0, sizeof(line));
  memset(copy, 0, sizeof(copy));
#ifdef _WIN32
  int synced = _commit(_fileno(out));
#else
  int synced = fsync(fileno(out));
#endif
  if (fflush(out) || synced || fclose(out)) {
    snprintf(err, err_size, "no pude escribir %s", tmp);
    unlink(tmp);
    return -1;
  }
#ifdef _WIN32
  if (access(path, F_OK) == 0) CopyFileA(path, bak, FALSE);  // the previous file, to go back
  if (!MoveFileExA(tmp, path, MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) {
    snprintf(err, err_size, "no pude reemplazar %s (error %lu)", path, (unsigned long)GetLastError());
    return -1;
  }
#else
  if (access(path, F_OK) == 0) {
    unlink(bak);
    if (link(path, bak) == 0) chmod(bak, 0600);  // the previous file, to go back
  }
  if (rename(tmp, path)) { snprintf(err, err_size, "no pude reemplazar %s: %s", path, strerror(errno)); return -1; }
#endif
  return 0;
}
