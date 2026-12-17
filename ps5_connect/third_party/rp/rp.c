// rp: drive a PS5 over Remote Play on the LAN from the command line (proof of concept, 2026-11-11).
//
//   rp add                                  asks on stdin for profile name, AccountId (base64) and the PIN of
//                                           Settings > System > Remote Play > Link Device, pairs, then the profile's
//                                           login passcode if it has one; saves all in ~/.credentials
//   rp [PROFILE] WORD...                    one Remote Play session that runs the words in order, e.g.
//                                           rp MiPerfil r1 200ms dpad-right x square 5xdr ps:1s screenshot
//   rp [PROFILE] /path/to/script            the same, words read from a file (any spacing, '#' comments)
//   rp [PROFILE] screenshot [file.png]      a PNG of the screen;  rp [PROFILE] ocr (x1,y1) (x2,y2): the text in it
//   rp getres                               the resolution rp asks for: always 1080p (1920x1080)
//   rp list                                 the profiles in ~/.credentials (names only)
//
// Without PROFILE, the first profile of ~/.credentials. Options before the words: -v (steps on stderr),
// --host IP, --press MS (how long a press lasts, 100 by default).
//
// Built on chiaki-ng's lib/ without its PSN code (see noremote.c): rp talks only to the console's private LAN
// address, never to Sony, and never puts the console in rest mode.
#define _GNU_SOURCE
#include <chiaki/base64.h>
#include <chiaki/common.h>
#include <chiaki/controller.h>
#include <chiaki/log.h>
#include <chiaki/regist.h>
#include <chiaki/session.h>

#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <pthread.h>
#include <signal.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#include "trace.h"
#ifdef _WIN32
#include <direct.h>  // _mkdir
#include <io.h>
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
#include <shellapi.h>
#else
#include <arpa/inet.h>
#include <termios.h>
#endif

#include "compat.h"
#include "creds.h"
#include "frame.h"
#include "parse.h"

#define GAP_MS 50
#define RC_IN_USE 75
#define RC_NO_ANSWER 76
#define MAX_ACTIONS 4096
#define MAX_WORDS 8192

static bool verbose;
static int press_ms = 100;
static struct timespec t0;
static volatile sig_atomic_t interrupted;
static atomic_bool saw_8b12;
// The console accepted the session request but never opened the session. Measured 2026-11-14 with «Tu PS5 no se
// apagó correctamente» on screen (after a power cut): every attempt ends like this until someone presses Aceptar.
static atomic_bool saw_no_session;
static uint64_t last_capture_frame_seq;
static uint64_t idr_capture_frame_seq;
static int last_capture_frame_kind;

static double elapsed(void) {
  struct timespec t;
  clock_gettime(CLOCK_MONOTONIC, &t);
  return (double)(t.tv_sec - t0.tv_sec) + (double)(t.tv_nsec - t0.tv_nsec) / 1e9;
}

// --debug DIR: every picture the search looks at goes to DIR (nav-NNN.png, see nav_capture) and every step, with
// the time and which picture it looked at, to DIR/pasos.txt, also without -v.
static FILE *debug_log;
static pthread_mutex_t say_mx = PTHREAD_MUTEX_INITIALIZER;  // the scan's reading thread says things too

// mkdir -p: --debug dbg/game makes dbg too.
static void make_dirs(const char *dir) {
  char p[1024];
  snprintf(p, sizeof(p), "%s", dir);
  for (char *s = p + 1; ; s++) {
    char c = *s;
    if (c == '/' || c == '\\' || c == '\0') {
      *s = '\0';
#ifdef _WIN32
      _mkdir(p);
#else
      mkdir(p, 0755);
#endif
      if (!c) break;
      *s = c;
    }
  }
}

static void say(const char *fmt, ...) {
  if (!verbose && !debug_log) return;
  va_list ap;
  pthread_mutex_lock(&say_mx);
  double t = elapsed();
  if (verbose) {
    va_start(ap, fmt);
    fprintf(stderr, "[%6.2f] ", t);
    vfprintf(stderr, fmt, ap);
    fputc('\n', stderr);
    va_end(ap);
  }
  if (debug_log) {
    va_start(ap, fmt);
    fprintf(debug_log, "[%7.2f] ", t);
    vfprintf(debug_log, fmt, ap);
    fputc('\n', debug_log);
    fflush(debug_log);
    va_end(ap);
  }
  pthread_mutex_unlock(&say_mx);
}

// Where a session's time goes, to compare optimizations: printed at the end with -v or RP_STATS (RP_STATS=<file> also
// appends one line of numbers to that file). OCR and captures are timed per call; waits are the pauses rp makes on
// its own (the time a button is held counts as the button's).
static struct {
  int ocr_n, cap_n, press_n;
  double ocr_s, ocr_max, cap_s, press_s, wait_s, connect_s;
  long ocr_px;  // pixels sent to the OCR (before any scaling it does)
} ST;
static int in_press;

static void sleep_ms(long ms) {
  if (!in_press && ms > 0) ST.wait_s += ms / 1000.0;
#ifdef _WIN32
  // In slices, so Ctrl+C stops a long pause.
  while (ms > 0 && !interrupted) {
    long step = ms < 50 ? ms : 50;
    Sleep((DWORD)step);
    ms -= step;
  }
#else
  struct timespec ts = {ms / 1000, (ms % 1000) * 1000000L};
  while (nanosleep(&ts, &ts) && errno == EINTR && !interrupted) {}
#endif
}

// Only warnings and errors reach here (INFO and lower can hexdump keys), and never a hexdump line: chiaki also dumps
// at WARNING (e.g. the PS5's "InvalidSessionId", harmless). chiaki's own messages show only with -v; rp says what
// went wrong in its own words.
static void log_cb(ChiakiLogLevel level, const char *msg, void *user) {
  (void)user;
  if (strstr(msg, "0x80108b12")) saw_8b12 = true;
  if (strstr(msg, "Ctrl did not receive session id")) saw_no_session = true;
  const char *s = msg;
  while (*s == ' ') s++;
  bool dump = !strncmp(s, "offset ", 7) || (isxdigit((unsigned char)s[0]) && strlen(s) > 8 && s[strspn(s, "0123456789abcdef")] == ' ' &&
                                             isxdigit((unsigned char)s[strspn(s, "0123456789abcdef") + 1]) && s != msg);
  if (dump || strstr(msg, "presumably invalid Session Id") || strstr(msg, "Session Id is too short")) return;
  if (verbose) fprintf(stderr, "chiaki %c: %s\n", chiaki_log_level_char(level), msg);
}

// --- configuration (~/.rp.conf: host=, res=) ----------------------------------------------------------------------------

typedef struct {
  char host[64];
  char res[16];
} Conf;

static const char *conf_path(void) {
  static char p[1024];
  const char *env = getenv("RP_CONF");
  if (env && *env) return env;
#ifdef _WIN32
  snprintf(p, sizeof(p), "%s\\.rp.conf", rp_home());
#else
  snprintf(p, sizeof(p), "%s/.rp.conf", rp_home());
#endif
  return p;
}

// rp always asks Remote Play for 1080p (the user's rule, 2026-11-11): the search is measured there, and a lower size
// only ever comes from the console lowering it mid-session (which the search survives: it scales every capture to
// 1920x1080). So there is no option for it; a `res=` in ~/.rp.conf is ignored with a warning. RP_TEST_RES=720p forces
// another size only to test that case on purpose, and says so every time.
static void conf_load(Conf *c) {
  c->host[0] = 0;  // no built-in console: it comes from here, RP_HOST or --host
  snprintf(c->res, sizeof(c->res), "1080p");
  FILE *f = fopen(conf_path(), "r");
  if (f) {
    char line[256];
    while (fgets(line, sizeof(line), f)) {
      line[strcspn(line, "\r\n")] = 0;
      if (!strncmp(line, "host=", 5)) snprintf(c->host, sizeof(c->host), "%s", line + 5);
      if (!strncmp(line, "res=", 4) && strcmp(line + 4, "1080p"))
        fprintf(stderr, "rp: %s pide res=%s; rp siempre pide 1080p y lo ignora (puedes borrar esa línea)\n", conf_path(),
                line + 4);
    }
    fclose(f);
  }
  const char *env = getenv("RP_HOST");
  if (env && *env) snprintf(c->host, sizeof(c->host), "%s", env);
  env = getenv("RP_TEST_RES");
  if (env && *env) {
    snprintf(c->res, sizeof(c->res), "%s", env);
    fprintf(stderr, "rp: PRUEBA: RP_TEST_RES pide %s en vez de 1080p\n", c->res);
  }
}

static bool res_preset(const char *res, ChiakiVideoResolutionPreset *p, int *w, int *h) {
  if (!strcmp(res, "360p")) { *p = CHIAKI_VIDEO_RESOLUTION_PRESET_360p; *w = 640; *h = 360; }
  else if (!strcmp(res, "540p")) { *p = CHIAKI_VIDEO_RESOLUTION_PRESET_540p; *w = 960; *h = 540; }
  else if (!strcmp(res, "720p")) { *p = CHIAKI_VIDEO_RESOLUTION_PRESET_720p; *w = 1280; *h = 720; }
  else if (!strcmp(res, "1080p")) { *p = CHIAKI_VIDEO_RESOLUTION_PRESET_1080p; *w = 1920; *h = 1080; }
  else return false;
  return true;
}

// A literal private IPv4 address: no DNS and nothing on the internet, ever.
static bool host_ok(const char *host) {
  struct in_addr a;
  if (inet_pton(AF_INET, host, &a) != 1) return false;
  uint32_t ip = ntohl(a.s_addr);
  return (ip >> 24) == 10 || (ip >> 20) == (172u << 4 | 1) || (ip >> 16) == (192u << 8 | 168) || (ip >> 24) == 127;
}

// --- rp add ---------------------------------------------------------------------------------------------------------------

static bool ask(const char *prompt, char *buf, size_t size, bool secret) {
#ifdef _WIN32
  bool tty = _isatty(_fileno(stdin));
  if (tty) { fprintf(stderr, "%s", prompt); fflush(stderr); }
  HANDLE in = GetStdHandle(STD_INPUT_HANDLE);
  DWORD old = 0;
  if (tty && secret && GetConsoleMode(in, &old)) SetConsoleMode(in, old & ~(DWORD)ENABLE_ECHO_INPUT);
  else secret = false;
  bool ok = fgets(buf, (int)size, stdin) != NULL;
  if (secret) { SetConsoleMode(in, old); fputc('\n', stderr); }
#else
  bool tty = isatty(STDIN_FILENO);
  if (tty) { fprintf(stderr, "%s", prompt); fflush(stderr); }
  struct termios old, quiet;
  if (tty && secret && !tcgetattr(STDIN_FILENO, &old)) {
    quiet = old;
    quiet.c_lflag &= ~(tcflag_t)ECHO;
    tcsetattr(STDIN_FILENO, TCSANOW, &quiet);
  } else {
    secret = false;
  }
  bool ok = fgets(buf, (int)size, stdin) != NULL;
  if (secret) { tcsetattr(STDIN_FILENO, TCSANOW, &old); fputc('\n', stderr); }
#endif
  if (ok) {
    buf[strcspn(buf, "\r\n")] = 0;
    char *s = buf;
    while (isspace((unsigned char)*s)) s++;
    memmove(buf, s, strlen(s) + 1);
    for (size_t l = strlen(buf); l && isspace((unsigned char)buf[l - 1]); l--) buf[l - 1] = 0;
  }
  return ok;
}

// True when a person runs rp at a terminal (not the Home Assistant add-on or a script).
static bool by_hand(void) {
#ifdef _WIN32
  return _isatty(_fileno(stdin)) && _isatty(_fileno(stderr));
#else
  return isatty(STDIN_FILENO) && isatty(STDERR_FILENO);
#endif
}

// What rp add needs and where each piece comes from: after a failed add, and when a command runs by hand with no
// profile saved. No line starts with "rp: ", so the add-on still reports rp's own error.
static void add_guide(FILE *f) {
  fprintf(f,
          "\nCómo emparejar un perfil con rp add (consola encendida, ese perfil con sesión y al frente):\n"
          "  1. La IP de la consola: host=192.168.x.y en %s, o RP_HOST, o --host.\n"
          "  2. En la consola, Ajustes > Sistema > Uso a distancia: «Activar el Uso a distancia» para ese perfil.\n"
          "  3. El AccountId del perfil: 8 bytes, 12 caracteres en base64 que terminan en '=' (o 0x + 16 hex).\n"
          "     No es el Online ID (el nombre de PSN).\n"
          "     Con PSN: «PSN Login» o «Public Lookup» de chiaki-ng, o psn.flipscreen.games con el Online ID.\n"
          "     Sin PSN: activa el perfil sin conexión (OffAct, o ps5upload: Play > Set up) y lee su ID en\n"
          "     ps5upload > Accounts o con el payload ps5-remoteplay-get-pin.\n"
          "  4. El PIN de 8 dígitos: Ajustes > Sistema > Uso a distancia > Vincular (o Emparejar) dispositivo.\n"
          "     Vence en unos minutos.\n"
          "  5. El código de acceso del perfil, solo si tiene (4 dígitos).\n"
          "Un perfil activado solo sin conexión puede emparejar y aun así ser rechazado al conectar (0x80108b12).\n"
          "Más detalle en el README de rp, sección «Credenciales».\n",
          conf_path());
}

typedef struct {
  pthread_mutex_t mutex;
  pthread_cond_t cond;
  bool done;
  ChiakiRegistEventType type;
  ChiakiRegisteredHost host;
} RegistState;

static void regist_cb(ChiakiRegistEvent *event, void *user) {
  RegistState *st = user;
  pthread_mutex_lock(&st->mutex);
  st->type = event->type;
  if (event->type == CHIAKI_REGIST_EVENT_TYPE_FINISHED_SUCCESS && event->registered_host) st->host = *event->registered_host;
  st->done = true;
  pthread_cond_signal(&st->cond);
  pthread_mutex_unlock(&st->mutex);
}

static int cmd_add(ChiakiLog *log, const Conf *conf) {
  Profile p;
  memset(&p, 0, sizeof(p));
  char buf[256];
  if (!ask("Nombre del perfil: ", buf, sizeof(buf), false) || !creds_valid_name(buf)) {
    fprintf(stderr, "rp: el nombre lleva letras, números, '-', '_' o '.', sin espacios\n");
    return 2;
  }
  snprintf(p.name, sizeof(p.name), "%s", buf);
  if (!ask("AccountId (base64, o 0x + 16 hex): ", buf, sizeof(buf), true)) return 2;
  uint8_t acc[8];
  size_t acc_len = sizeof(acc);
  if (!strncasecmp(buf, "0x", 2) && strlen(buf) == 18) {
    unsigned long long v = strtoull(buf, NULL, 16);
    for (int i = 0; i < 8; i++) acc[i] = (uint8_t)(v >> (8 * i));  // clients send the 8 bytes little-endian
  } else if (chiaki_base64_decode(buf, strlen(buf), acc, &acc_len) != CHIAKI_ERR_SUCCESS || acc_len != 8) {
    fprintf(stderr, "rp: el AccountId son 8 bytes: 12 caracteres en base64 (terminan en '=')\n");
    return 2;
  }
  chiaki_base64_encode(acc, 8, p.account_b64, sizeof(p.account_b64));
  if (!ask("PIN de 8 dígitos (Ajustes > Sistema > Uso a distancia > Vincular dispositivo): ", buf, sizeof(buf), true))
    return 2;
  char digits[16] = {0};
  size_t nd = 0;
  for (char *s = buf; *s && nd < 9; s++)
    if (isdigit((unsigned char)*s)) digits[nd++] = *s;
    else if (*s != ' ' && *s != '-') nd = 99;
  if (nd != 8) { fprintf(stderr, "rp: el PIN son 8 dígitos\n"); return 2; }

  ChiakiRegistInfo info;
  memset(&info, 0, sizeof(info));
  info.target = CHIAKI_TARGET_PS5_1;
  info.host = conf->host;
  info.broadcast = false;
  info.psn_online_id = NULL;
  memcpy(info.psn_account_id, acc, sizeof(info.psn_account_id));
  info.pin = (uint32_t)strtoul(digits, NULL, 10);
  info.holepunch_info = NULL;  // never the PSN path
  info.rudp = NULL;
  memset(buf, 0, sizeof(buf));
  memset(digits, 0, sizeof(digits));

  RegistState st;
  memset(&st, 0, sizeof(st));
  pthread_mutex_init(&st.mutex, NULL);
  pthread_cond_init(&st.cond, NULL);
  ChiakiRegist regist;
  say("emparejando %s con %s", p.name, conf->host);
  ChiakiErrorCode err = chiaki_regist_start(&regist, log, &info, regist_cb, &st);
  memset(&info, 0, sizeof(info));
  if (err != CHIAKI_ERR_SUCCESS) { fprintf(stderr, "rp: no pude empezar: %s\n", chiaki_error_string(err)); return 1; }
  struct timespec deadline;
  clock_gettime(CLOCK_REALTIME, &deadline);
  deadline.tv_sec += 40;
  pthread_mutex_lock(&st.mutex);
  while (!st.done)
    if (pthread_cond_timedwait(&st.cond, &st.mutex, &deadline) == ETIMEDOUT) break;
  bool done = st.done;
  pthread_mutex_unlock(&st.mutex);
  if (!done) chiaki_regist_stop(&regist);
  chiaki_regist_fini(&regist);
  if (!done || st.type != CHIAKI_REGIST_EVENT_TYPE_FINISHED_SUCCESS) {
    fprintf(stderr, "rp: el emparejamiento %s. Revisa el PIN (vence en unos minutos), que el perfil esté al frente "
                    "en la consola y que el AccountId sea el suyo\n", done ? "falló" : "no respondió");
    return 1;
  }
  memcpy(p.regist_key, st.host.rp_regist_key, 16);
  memcpy(p.rp_key, st.host.rp_key, 16);
  p.paired = true;
  memset(&st.host, 0, sizeof(st.host));
  char e[256];
  // Only if the profile has one: Remote Play needs it when the profile has no session open on the console.
  for (;;) {
    if (!ask("Código de acceso del perfil en la consola, si tiene (4 dígitos o botones: up up r1 square; "
             "Enter si no tiene): ", buf, sizeof(buf), true) || !*buf)
      break;
    if (!creds_passcode_digits(buf, p.passcode, e, sizeof(e))) break;
    fprintf(stderr, "rp: %s\n", e);
    p.passcode[0] = 0;
  }
  memset(buf, 0, sizeof(buf));
  int rc = creds_save(&p, e, sizeof(e));
  memset(&p, 0, sizeof(p));
  if (rc) { fprintf(stderr, "rp: %s\n", e); return 1; }
  printf("emparejado; guardado en %s\n", creds_path());
  return 0;
}

// --- the session ------------------------------------------------------------------------------------------------------

typedef struct {
  ChiakiSession session;
  pthread_mutex_t mutex;
  pthread_cond_t cond;
  bool connected, quit, login_pin, local_stop_requested;
  bool prohibited;  // what is on screen may not be shown (cantdisplay_cb)
  char quit_reason[128];
  uint8_t header[4096];
  size_t header_len;
  bool hevc;
  bool want_idr;
  uint8_t *idr;
  size_t idr_len;
  Decoder *dec;
  bool dec_failed;
} Session;

static Session S;

static bool video_cb(uint8_t *buf, size_t n, int32_t frames_lost, bool frame_recovered, void *user) {
  (void)frames_lost;
  (void)frame_recovered;
  (void)user;
  pthread_mutex_lock(&S.mutex);
  NalInfo ni = nal_scan(buf, n, S.hevc);
  if (ni.hevc_vps) S.hevc = true;
  if (ni.params && !ni.idr) {
    if (n <= sizeof(S.header)) { memcpy(S.header, buf, n); S.header_len = n; }
    pthread_cond_broadcast(&S.cond);
  } else if (ni.idr && S.want_idr) {
    free(S.idr);
    S.idr = malloc(S.header_len + n);
    if (S.idr) {
      size_t off = 0;
      if (!ni.params) { memcpy(S.idr, S.header, S.header_len); off = S.header_len; }
      memcpy(S.idr + off, buf, n);
      S.idr_len = off + n;
    }
    S.want_idr = false;
    pthread_cond_broadcast(&S.cond);
  }
  // Every sample also goes to a decoder that keeps the last picture (from the first header on), so a capture
  // needs no IDR. Created here, on the receive thread, once the codec is known from the header.
  if (S.header_len && !S.dec && !S.dec_failed) {
    S.dec = decoder_new(S.hevc);
    if (S.dec) decoder_feed(S.dec, S.header, S.header_len);
    else S.dec_failed = true;
  }
  Decoder *dec = S.dec;
  pthread_mutex_unlock(&S.mutex);
  if (dec && !(ni.params && !ni.idr)) decoder_feed(dec, buf, n);
  return true;
}

// The console tells when what is on screen may not be shown by Remote Play (a game that forbids it): chiaki calls
// this, and with no callback set it called address 0 and rp died with SIGSEGV at connecting, with such a game in
// front (2026-11-11). The picture is then not the screen; going home with PS lifts it (go_home waits for that).
static void cantdisplay_cb(void *user, bool cant) {
  (void)user;
  pthread_mutex_lock(&S.mutex);
  bool was = S.prohibited;
  S.prohibited = cant;
  pthread_cond_broadcast(&S.cond);
  pthread_mutex_unlock(&S.mutex);
  if (cant != was)
    say(cant ? "la consola no deja mostrar esta pantalla por Remote Play (un juego que lo prohíbe)"
             : "la consola vuelve a mostrar la pantalla");
}

static void audio_header_cb(ChiakiAudioHeader *h, void *u) { (void)h; (void)u; }
static void audio_frame_cb(uint8_t *b, size_t n, void *u) { (void)b; (void)n; (void)u; }

static void event_cb(ChiakiEvent *e, void *user) {
  (void)user;
  bool peer_quit = false;
  pthread_mutex_lock(&S.mutex);
  switch (e->type) {
  case CHIAKI_EVENT_CONNECTED: S.connected = true; break;
  case CHIAKI_EVENT_QUIT:
    S.quit = true;
    snprintf(S.quit_reason, sizeof(S.quit_reason), "%s", chiaki_quit_reason_string(e->quit.reason));
    peer_quit = !S.local_stop_requested;
    break;
  case CHIAKI_EVENT_LOGIN_PIN_REQUEST: S.login_pin = true; break;
  default: break;
  }
  pthread_cond_broadcast(&S.cond);
  pthread_mutex_unlock(&S.mutex);
  if (peer_quit) RP_TRACE_EVENT("remote_session", "peer_quit", (unsigned)e->quit.reason);
}

// Waits until cond() holds, the session quits or ms pass. Returns cond().
static bool wait_for(bool (*cond)(void), long ms) {
  struct timespec dl;
  clock_gettime(CLOCK_REALTIME, &dl);
  dl.tv_sec += ms / 1000;
  dl.tv_nsec += (ms % 1000) * 1000000L;
  if (dl.tv_nsec >= 1000000000L) { dl.tv_sec++; dl.tv_nsec -= 1000000000L; }
  pthread_mutex_lock(&S.mutex);
  // In slices of 250 ms, so the «no session» signal (set from chiaki's log thread, which must not take this mutex)
  // ends the wait at once: with that signal the console never connected in 25 tries (2026-11-14), and waiting out
  // chiaki's fallback cost ~35 s before the Bluetooth X.
  while (!cond() && !S.quit && !S.login_pin && !interrupted && !saw_no_session) {
    struct timespec now, slice;
    clock_gettime(CLOCK_REALTIME, &now);
    slice = now;
    slice.tv_nsec += 250000000L;
    if (slice.tv_nsec >= 1000000000L) { slice.tv_sec++; slice.tv_nsec -= 1000000000L; }
    bool last = slice.tv_sec > dl.tv_sec || (slice.tv_sec == dl.tv_sec && slice.tv_nsec >= dl.tv_nsec);
    if (pthread_cond_timedwait(&S.cond, &S.mutex, last ? &dl : &slice) == ETIMEDOUT && last) break;
  }
  bool r = cond();
  pthread_mutex_unlock(&S.mutex);
  return r;
}
static bool is_connected(void) { return S.connected; }
static bool display_allowed(void) { return !S.prohibited; }
static bool has_header(void) { return S.header_len > 0; }
static bool has_idr(void) { return !S.want_idr && S.idr; }

static void send_idle(void) {
  ChiakiControllerState st;
  chiaki_controller_state_set_idle(&st);
  chiaki_session_set_controller_state(&S.session, &st);
}

static void do_press_raw(const Action *a);
static void do_press(const Action *a) {
  double t = elapsed();
  in_press++;
  do_press_raw(a);
  in_press--;
  ST.press_n += a->repeat;
  ST.press_s += elapsed() - t;
}

static void do_press_raw(const Action *a) {
  for (int r = 0; r < a->repeat && !interrupted && !S.quit; r++) {
    ChiakiControllerState st;
    chiaki_controller_state_set_idle(&st);
    st.buttons = a->buttons & 0xffff;
    if (a->buttons & RP_L2) st.l2_state = 255;
    if (a->buttons & RP_R2) st.r2_state = 255;
    st.left_x = a->lx;
    st.left_y = a->ly;
    st.right_x = a->rx;
    st.right_y = a->ry;
    if (a->touch) {  // touchpad 1920x942: a finger left, center or right, at mid height
      uint16_t x = a->touch == RP_TOUCH_LEFT ? 480 : a->touch == RP_TOUCH_RIGHT ? 1440 : 960;
      chiaki_controller_state_start_touch(&st, x, 471);
    }
    chiaki_session_set_controller_state(&S.session, &st);
    sleep_ms(a->hold_ms ? a->hold_ms : press_ms);
    send_idle();
    if (r + 1 < a->repeat) sleep_ms(a->gap_ms ? a->gap_ms : GAP_MS);
  }
}

// frame_ocr, timed.
static char *ocr_timed(const Image *img, int x1, int y1, int x2, int y2, char *err, size_t err_size) {
  double t = elapsed();
  char *out = frame_ocr(img, x1, y1, x2, y2, err, err_size);
  double d = elapsed() - t;
  ST.ocr_n++;
  ST.ocr_s += d;
  if (d > ST.ocr_max) ST.ocr_max = d;
  ST.ocr_px += (long)(x2 - x1) * (y2 - y1);
  say("ocr %dx%d: %.0f ms", x2 - x1, y2 - y1, d * 1000);
  return out;
}

static int capture_raw(Image *img);
static int capture(Image *img) {
  double t = elapsed();
  int rc = capture_raw(img);
  ST.cap_n++;
  ST.cap_s += elapsed() - t;
  return rc;
}

static void print_stats(const char *what, double total) {
  const char *file = getenv("RP_STATS");
  if (!verbose && !file) return;
  double other = total - ST.connect_s - ST.ocr_s - ST.cap_s - ST.press_s - ST.wait_s;
  fprintf(stderr,
          "rp: tiempos (%s): total %.1f s | conexión %.1f | OCR %.1f s en %d llamadas (%.0f %%, prom. %.0f ms, máx. %.0f ms, "
          "%.1f Mpx) | capturas %.1f s en %d | botones %.1f s en %d | pausas %.1f s | resto %.1f s\n",
          what, total, ST.connect_s, ST.ocr_s, ST.ocr_n, total > 0 ? 100 * ST.ocr_s / total : 0,
          ST.ocr_n ? 1000 * ST.ocr_s / ST.ocr_n : 0, 1000 * ST.ocr_max, ST.ocr_px / 1e6, ST.cap_s, ST.cap_n, ST.press_s,
          ST.press_n, ST.wait_s, other);
  if (file && *file && strcmp(file, "1")) {
    FILE *f = fopen(file, "a");
    if (f) {
      time_t now = time(NULL);
      struct tm tm;
      char ts[32];
      rp_localtime(&now, &tm);
      strftime(ts, sizeof(ts), "%Y-%m-%dT%H:%M:%S", &tm);
      // ts, what, total, connect, ocr_s, ocr_n, ocr_max, ocr_mpx, cap_s, cap_n, press_s, press_n, wait_s, other
      fprintf(f, "%s\t%s\t%.3f\t%.3f\t%.3f\t%d\t%.3f\t%.2f\t%.3f\t%d\t%.3f\t%d\t%.3f\t%.3f\n", ts, what, total,
              ST.connect_s, ST.ocr_s, ST.ocr_n, ST.ocr_max, ST.ocr_px / 1e6, ST.cap_s, ST.cap_n, ST.press_s, ST.press_n,
              ST.wait_s, other);
      fclose(f);
    }
  }
}

// One picture from the stream: asks for an IDR and decodes it with the last header.
static int capture_raw(Image *img) {
  char err[256];
  if (!wait_for(has_header, 5000)) { fprintf(stderr, "rp: todavía no llega el video\n"); return -1; }
  if (S.dec) {
    // A picture decoded after this call. On a still screen the console may send nothing for a while; then the last
    // picture is the current one.
    uint64_t s0 = decoder_seq(S.dec);
    for (int i = 0; i < 25 && decoder_seq(S.dec) == s0 && !S.quit && !interrupted; i++) sleep_ms(10);
    uint64_t seq = 0;
    if (decoder_latest(S.dec, img, &seq) == 0) {
      last_capture_frame_seq = seq;
      last_capture_frame_kind = 1;  // decoded stream frame
      return 0;
    }
  }
  pthread_mutex_lock(&S.mutex);
  free(S.idr);
  S.idr = NULL;
  S.want_idr = true;
  pthread_mutex_unlock(&S.mutex);
  chiaki_session_request_idr(&S.session);
  if (!wait_for(has_idr, 5000)) { fprintf(stderr, "rp: la consola no mandó un cuadro completo\n"); return -1; }
  pthread_mutex_lock(&S.mutex);
  int rc = frame_decode(S.idr, S.idr_len, S.hevc, img, err, sizeof(err));
  pthread_mutex_unlock(&S.mutex);
  if (rc) fprintf(stderr, "rp: %s\n", err);
  else {
    last_capture_frame_seq = ++idr_capture_frame_seq;
    last_capture_frame_kind = 2;  // independently requested IDR
  }
  return rc;
}

#include "nav.inc"

static int run_session(const Profile *p, const Conf *conf, const Action *acts, int n) {
  ChiakiVideoResolutionPreset preset;
  int rw, rh;
  if (!res_preset(conf->res, &preset, &rw, &rh)) { fprintf(stderr, "rp: resolución desconocida %s\n", conf->res); return 2; }
  ChiakiLog log;
  chiaki_log_init(&log, CHIAKI_LOG_WARNING | CHIAKI_LOG_ERROR, log_cb, NULL);

  memset(&S, 0, sizeof(S));
  last_capture_frame_seq = idr_capture_frame_seq = 0;
  last_capture_frame_kind = 0;
  pthread_mutex_init(&S.mutex, NULL);
  pthread_cond_init(&S.cond, NULL);
  ChiakiConnectInfo ci;
  memset(&ci, 0, sizeof(ci));
  ci.ps5 = true;
  ci.host = conf->host;
  memcpy(ci.regist_key, p->regist_key, sizeof(ci.regist_key));
  memcpy(ci.morning, p->rp_key, sizeof(ci.morning));
  // 30 fps: rp only looks at still screens, and a Raspberry Pi 4 (the Home Assistant add-on) decoding 1080p60 in
  // software falls behind, so its "latest" picture showed screens already gone (2026-11-11). Still 1080p.
  chiaki_connect_video_profile_preset(&ci.video_profile, preset, CHIAKI_VIDEO_FPS_PRESET_30);
  ci.video_profile.codec = CHIAKI_CODEC_H264;
  ci.video_profile_auto_downgrade = true;
  ci.enable_dualsense = true;
  ci.auto_regist = false;
  ci.holepunch_session = NULL;  // never the PSN path
  ci.packet_loss_max = 0.05;
  ci.enable_idr_on_fec_failure = true;

  memset(&ST, 0, sizeof(ST));
  double t_start = elapsed();
  say("conectando a %s como %s (%s)", conf->host, p->name, conf->res);
  ChiakiErrorCode err = chiaki_session_init(&S.session, &ci, &log);
  memset(&ci, 0, sizeof(ci));
  if (err != CHIAKI_ERR_SUCCESS) { fprintf(stderr, "rp: %s\n", chiaki_error_string(err)); return 1; }
  chiaki_session_set_event_cb(&S.session, event_cb, NULL);
  chiaki_session_set_video_sample_cb(&S.session, video_cb, NULL);
  ChiakiAudioSink audio = {.user = NULL, .header_cb = audio_header_cb, .frame_cb = audio_frame_cb};
  chiaki_session_set_audio_sink(&S.session, &audio);
  ChiakiCtrlDisplaySink display = {.user = NULL, .cantdisplay_cb = cantdisplay_cb};
  chiaki_session_ctrl_set_display_sink(&S.session, &display);
  if (chiaki_session_start(&S.session) != CHIAKI_ERR_SUCCESS) {
    fprintf(stderr, "rp: no pude abrir la sesión\n");
    chiaki_session_fini(&S.session);
    return 1;
  }

  int rc = 0;
  // A profile without a console session and with a login passcode: the console asks for it before connecting. First
  // the one saved in ~/.credentials (or RP_PASSCODE), then asked here without echo, in digits or by buttons. One the
  // user typed that works is saved with the profile. The console allows a few wrong ones; rp stops at three.
  char used[8] = {0};
  bool typed = false;
  // PS5 Connect can supply one edited code over stdin. Let the console validate
  // it before saving it, without trying the previous code first.
  const bool input_override = getenv("RP_LOGIN_STDIN") != NULL;
  for (int tries = 0; !wait_for(is_connected, 20000) && S.login_pin && !S.quit && tries < 3; tries++) {
    char code[8] = {0}, in[128] = {0}, e[160];
    const char *env = getenv("RP_PASSCODE");
    if (!input_override && !tries && p->passcode[0]) {
      snprintf(code, sizeof(code), "%s", p->passcode);
      say("la consola pide el código de acceso de %s: mando el guardado", p->name);
    } else if (!input_override && !tries && env && *env && !creds_passcode_digits(env, code, e, sizeof(e))) {
      say("la consola pide el código de acceso de %s: mando RP_PASSCODE", p->name);
    } else {
      if (tries) fprintf(stderr, "rp: la consola no aceptó ese código\n");
      char prompt[160];
      snprintf(prompt, sizeof(prompt), "Código de acceso de %s en la consola (4 dígitos, o botones: up up r1 square): ",
               p->name);
      for (;;) {
        if (!ask(prompt, in, sizeof(in), true) || !*in) break;
        if (!creds_passcode_digits(in, code, e, sizeof(e))) break;
        fprintf(stderr, "rp: %s\n", e);
        code[0] = 0;
      }
      memset(in, 0, sizeof(in));
      if (!code[0]) break;
      typed = true;
    }
    snprintf(used, sizeof(used), "%s", code);
    pthread_mutex_lock(&S.mutex);
    S.login_pin = false;
    pthread_mutex_unlock(&S.mutex);
    chiaki_session_set_login_pin(&S.session, (const uint8_t *)code, strlen(code));
    memset(code, 0, sizeof(code));
  }
  if (typed && used[0] && wait_for(is_connected, 1) && strcmp(used, p->passcode)) {
    Profile q = *p;
    char e[256];
    snprintf(q.passcode, sizeof(q.passcode), "%s", used);
    if (creds_save(&q, e, sizeof(e))) fprintf(stderr, "rp: no pude guardar el código: %s\n", e);
    else fprintf(stderr, "rp: código de acceso de %s guardado en %s\n", p->name, creds_path());
    memset(&q, 0, sizeof(q));
  }
  memset(used, 0, sizeof(used));
  if (!wait_for(is_connected, 1)) {
    if (S.login_pin) fprintf(stderr, "rp: el perfil tiene código de acceso y no se ingresó uno válido\n");
    else if (saw_8b12)
      fprintf(stderr, "rp: la consola rechazó la sesión de %s (0x80108b12). Suele pasar con perfiles sin el estado de "
                      "inicio de sesión de PSN; prueba con otro perfil\n", p->name);
    else if (S.quit && strstr(S.quit_reason, "already in use"))
      rc = RC_IN_USE;  // main() waits and tries again: the console is still closing the previous session
    else if (S.quit && strstr(S.quit_reason, "Session Request"))
      rc = RC_NO_ANSWER;  // the same: right after pairing the console did not answer the first request (2026-11-11)
    else if (saw_no_session && !S.quit) {
      fprintf(stderr, "rp: no conectó: la consola no abrió la sesión (Ctrl sin session id; suele ser un aviso del "
                      "sistema en pantalla, como «Tu PS5 no se apagó correctamente»)\n");
      // chiaki_session_join() would wait ~35 s for chiaki's fallback (Takion/Senkusha), which never connects in this
      // state (measured 2026-11-14 in HA: each try still took 41-55 s). There is no session to close: leave now and let
      // the OS close the sockets.
      fflush(NULL);
      _Exit(1);
    }
    else fprintf(stderr, "rp: no conectó%s%s\n", S.quit ? ": " : " (tiempo agotado)", S.quit ? S.quit_reason : "");
    if (rc != RC_IN_USE && rc != RC_NO_ANSWER) rc = 1;
    goto stop;
  }
  say("conectado");
  ST.connect_s = elapsed() - t_start;
  sleep_ms(500);  // the controller channel settles after CONNECTED

  for (int i = 0; i < n && !interrupted; i++) {
    if (S.quit) { fprintf(stderr, "rp: la consola cerró la sesión: %s\n", S.quit_reason); rc = 1; break; }
    const Action *a = &acts[i];
    say("%s", a->text);
    if (a->kind == ACT_SLEEP) { sleep_ms(a->sleep_ms); continue; }
    if (a->kind == ACT_PRESS) do_press(a);
    if (a->kind == ACT_HOME && go_home()) { rc = 1; break; }
    if (a->kind == ACT_GOTO) {
      int title_rc = goto_title(a);
      rp_finish_title_capture(a->open, title_rc != 0, getenv("RP_REJECTION_CAPTURE_PATH"));
      if (title_rc) { rc = 1; break; }
      continue;
    }
    if (a->kind == ACT_SCAN) {
      if (scan_library(a->category) < 0) { rc = 1; break; }
      continue;
    }
    if (a->kind == ACT_SCREENSHOT || a->kind == ACT_OCR) {
      Image img;
      if (capture(&img)) { rc = 1; break; }
      char e[256];
      if (a->kind == ACT_SCREENSHOT) {
        char path[600];
        if (a->path[0]) snprintf(path, sizeof(path), "%s", a->path);
        else {
          time_t now = time(NULL);
          struct tm tm;
          rp_localtime(&now, &tm);
          strftime(path, sizeof(path), "rp-%Y%m%d-%H%M%S.png", &tm);
        }
        if (frame_write_png(&img, path, e, sizeof(e))) { fprintf(stderr, "rp: %s\n", e); rc = 1; }
        else printf("%s %dx%d\n", path, img.w, img.h);
      } else {
        // The box is in `rp getres` coordinates; the stream may have come at another size.
        int x1 = a->x1 * img.w / rw, x2 = a->x2 * img.w / rw, y1 = a->y1 * img.h / rh, y2 = a->y2 * img.h / rh;
        char *t = ocr_timed(&img, x1, y1, x2, y2, e, sizeof(e));
        if (!t) { fprintf(stderr, "rp: %s\n", e); rc = 1; }
        else {
          size_t l = strlen(t);
          while (l && isspace((unsigned char)t[l - 1])) t[--l] = 0;
          printf("%s\n", t);
          free(t);
        }
      }
      fflush(stdout);
      frame_free(&img);
      if (rc) break;
    }
    if (i + 1 < n && acts[i + 1].kind != ACT_SLEEP) sleep_ms(GAP_MS);
  }
  if (interrupted) { fprintf(stderr, "rp: interrumpido\n"); rc = 130; }
  send_idle();
  sleep_ms(100);
  {
    char what[160] = {0};  // the commands, for the stats line
    for (int i = 0; i < n && strlen(what) + 2 < sizeof(what); i++) {
      if (i) strncat(what, " ", sizeof(what) - strlen(what) - 1);
      strncat(what, acts[i].text, sizeof(what) - strlen(what) - 1);
    }
    for (char *c = what; *c; c++)
      if (*c == '\t' || *c == '\n') *c = ' ';
    print_stats(what, elapsed() - t_start);
  }

stop:
  rp_clear_rejection_capture();
  pthread_mutex_lock(&S.mutex);
  S.local_stop_requested = true;
  pthread_mutex_unlock(&S.mutex);
  RP_TRACE_EVENT("remote_session", "local_stop", 0);
  chiaki_session_stop(&S.session);
  chiaki_session_join(&S.session);
  chiaki_session_fini(&S.session);
  free(S.idr);
  decoder_free(S.dec);  // after join: the receive thread no longer feeds it
  say("sesión cerrada");
  return rc;
}

// --- words from the command line and from scripts ---------------------------------------------------------------------

static char *W[MAX_WORDS];
static int nW;

static int add_words_from_file(const char *path) {
  FILE *f = fopen(path, "r");
  if (!f) { fprintf(stderr, "rp: no puedo leer %s\n", path); return -1; }
  char line[4096];
  while (fgets(line, sizeof(line), f)) {
    // Words split by spaces; "a quoted name" is one word; '#' starts a comment outside quotes.
    char *p = line;
    for (;;) {
      while (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n') p++;
      if (!*p || *p == '#') break;
      char word[512];
      size_t o = 0;
      if (*p == '"') {
        p++;
        while (*p && *p != '"' && *p != '\n' && o + 1 < sizeof(word)) word[o++] = *p++;
        if (*p == '"') p++;
      } else {
        while (*p && !strchr(" \t\r\n#", *p) && o + 1 < sizeof(word)) word[o++] = *p++;
      }
      word[o] = 0;
      if (nW >= MAX_WORDS) { fclose(f); fprintf(stderr, "rp: el script es demasiado largo\n"); return -1; }
      W[nW++] = strdup(word);
    }
  }
  fclose(f);
  return 0;
}

static bool is_file(const char *s) {
  struct stat st;
  return !stat(s, &st) && S_ISREG(st.st_mode);
}

static void usage(FILE *f) {
  fprintf(f,
          "uso: rp add                         emparejar un perfil (pide nombre, AccountId, PIN y, si tiene,\n"
          "                                    el código de acceso del perfil)\n"
          "     rp [PERFIL] COMANDO...         una sesión que corre los comandos en orden\n"
          "     rp [PERFIL] /ruta/al/script    los comandos desde un archivo\n"
          "     rp getres                      resolución que rp pide (siempre 1080p: 1920x1080)\n"
          "     rp list                        perfiles guardados\n"
          "opciones: -v  --host IP  --press MS  --debug CARPETA (capturas y pasos de la búsqueda, para revisarla)\n"
          "sin PERFIL se usa el primero de %s\n\n",
          creds_path());
  rp_print_commands(f);
  fprintf(f, "\nen bash, ocr lleva la caja entre comillas o sin paréntesis: ocr 200,200 400,400\n");
}

static void on_sigint(int s) { (void)s; interrupted = 1; }

#ifdef _WIN32
// The command line in UTF-8 (the console's code page would mangle "triángulo"), and UTF-8 out.
static char **utf8_argv(int *argc) {
  int n = 0;
  wchar_t **w = CommandLineToArgvW(GetCommandLineW(), &n);
  if (!w) return NULL;
  char **a = calloc((size_t)n + 1, sizeof(char *));
  for (int i = 0; a && i < n; i++) {
    int len = WideCharToMultiByte(CP_UTF8, 0, w[i], -1, NULL, 0, NULL, NULL);
    a[i] = malloc((size_t)len);
    if (a[i]) WideCharToMultiByte(CP_UTF8, 0, w[i], -1, a[i], len, NULL, NULL);
  }
  LocalFree(w);
  *argc = n;
  return a;
}

static BOOL WINAPI on_console_ctrl(DWORD type) {
  (void)type;
  interrupted = 1;
  return TRUE;
}
#endif

int main(int argc, char **argv) {
  clock_gettime(CLOCK_MONOTONIC, &t0);
#ifdef _WIN32
  SetConsoleOutputCP(CP_UTF8);
  SetConsoleCP(CP_UTF8);
  setvbuf(stdout, NULL, _IONBF, 0);  // the MS CRT has no line buffering
  int wargc = 0;
  char **wargv = utf8_argv(&wargc);
  if (wargv) { argc = wargc; argv = wargv; }
#else
  setvbuf(stdout, NULL, _IOLBF, 0);
#endif
  Conf conf;
  conf_load(&conf);
  int i = 1;
  for (; i < argc; i++) {
    if (!strcmp(argv[i], "-v")) verbose = true;
    else if (!strcmp(argv[i], "--host") && i + 1 < argc) snprintf(conf.host, sizeof(conf.host), "%s", argv[++i]);
    else if (!strcmp(argv[i], "--res")) {
      fprintf(stderr, "rp: --res ya no existe: rp siempre pide 1080p (para una prueba a propósito: RP_TEST_RES=720p)\n");
      return 2;
    } else if (!strcmp(argv[i], "--press") && i + 1 < argc) press_ms = atoi(argv[++i]);
    else if (!strcmp(argv[i], "--debug") && i + 1 < argc) {
      const char *dir = argv[++i];
      char path[1024];
      make_dirs(dir);
#ifdef _WIN32
      _putenv_s("RP_NAV_DUMP", dir);
#else
      setenv("RP_NAV_DUMP", dir, 1);
#endif
      snprintf(path, sizeof(path), "%s/pasos.txt", dir);
      debug_log = fopen(path, "a");
      if (!debug_log) { fprintf(stderr, "rp: no puedo escribir %s\n", path); return 2; }
    }
    else break;
  }
  if (i >= argc || !strcmp(argv[i], "help") || !strcmp(argv[i], "-h") || !strcmp(argv[i], "--help")) {
    usage(i >= argc ? stderr : stdout);
    return i >= argc ? 2 : 0;
  }
  if (press_ms < 20 || press_ms > 10000) { fprintf(stderr, "rp: --press va entre 20 y 10000 ms\n"); return 2; }
  int rw, rh;
  ChiakiVideoResolutionPreset preset;
  if (!res_preset(conf.res, &preset, &rw, &rh)) { fprintf(stderr, "rp: la resolución va como 360p, 540p, 720p o 1080p\n"); return 2; }

  const char *cmd = argv[i];
  // For the tests: rp _frame FILE.h264|.h265 [OUT.png] [x1 y1 x2 y2]: decode a stream file, write it, read a box.
  if (!strcmp(cmd, "_frame") && i + 1 < argc) {
    FILE *f = fopen(argv[i + 1], "rb");
    if (!f) { fprintf(stderr, "rp: no puedo leer %s\n", argv[i + 1]); return 1; }
    static uint8_t data[8 << 20];
    size_t len = fread(data, 1, sizeof(data), f);
    fclose(f);
    Image img;
    char e[256];
    bool hevc = strstr(argv[i + 1], ".h265") || strstr(argv[i + 1], ".hevc");
    if (frame_decode(data, len, hevc, &img, e, sizeof(e))) { fprintf(stderr, "rp: %s\n", e); return 1; }
    printf("frame %dx%d\n", img.w, img.h);
    int k = i + 2;
    if (k < argc && strstr(argv[k], ".png")) {
      if (frame_write_png(&img, argv[k], e, sizeof(e))) { fprintf(stderr, "rp: %s\n", e); return 1; }
      printf("png %s\n", argv[k]);
      k++;
    }
    if (k + 3 < argc) {
      char *t = frame_ocr(&img, atoi(argv[k]), atoi(argv[k + 1]), atoi(argv[k + 2]), atoi(argv[k + 3]), e, sizeof(e));
      if (!t) { fprintf(stderr, "rp: %s\n", e); return 1; }
      printf("ocr %s\n", t);
      free(t);
    }
    frame_free(&img);
    return 0;
  }
  // For the tests: rp _judge "OCR TEXT" "TITLE": how a reading is judged (0 neither, 1 more than it, 2 the title)
  // and the name a scan would keep from it.
  // rp _covercmp A.png B.png...: how different A is from each of the others (cover_diff, 0..255), and the time.
  if (!strcmp(cmd, "_covercmp") && i + 2 < argc) {
    Image im[64];
    int n = 0;
    for (int k = i + 1; k < argc && n < 64; k++) {
      FILE *f = fopen(argv[k], "rb");
      if (!f) { fprintf(stderr, "rp: no puedo leer %s\n", argv[k]); return 1; }
      static uint8_t data[4 << 20];
      size_t len = fread(data, 1, sizeof(data), f);
      fclose(f);
      char e[256];
      if (frame_decode(data, len, false, &im[n], e, sizeof(e))) { fprintf(stderr, "rp: %s: %s\n", argv[k], e); return 1; }
      // Any other size (a store's 256 px icon, the Information page's 360 px cover) is brought to the 296 px the
      // comparison was measured on.
      if ((im[n].w != 296 || im[n].h != 296) && frame_resize(&im[n], 296, 296)) {
        fprintf(stderr, "rp: %s: no pude llevarla a 296x296\n", argv[k]);
        return 1;
      }
      n++;
    }
    for (int k = 1; k < n; k++) {
      double t = elapsed();
      double d = cover_diff(&im[0], 0, 0, &im[k], 0, 0);
      printf("%.2f\t%.3f ms\t%s\n", d, (elapsed() - t) * 1000, argv[i + 1 + k]);
    }
    return 0;
  }
  // rp _count "HEADER TEXT": the library counts it could mean.
  if (!strcmp(cmd, "_tip") && i + 1 < argc) {  // test: the library's tip on a saved capture
    Image im;
    if (load_picture(argv[i + 1], &im)) return 1;
    printf("%s\n", library_tip(&im) ? "aviso" : "sin aviso");
    frame_free(&im);
    return 0;
  }
  // Offline library identity test: frame covers category reference title column top. Never connects to a console.
  if (!strcmp(cmd, "_libmatch") && i + 7 < argc) {
    Image im;
    if (load_picture(argv[i + 1], &im)) return 1;
    int col = atoi(argv[i + 6]), top = atoi(argv[i + 7]);
    if (col < 0 || col > 4 || top < 0 || 172 + col * 320 + 296 > im.w || top + 296 > im.h) {
      frame_free(&im);
      return 1;
    }
#ifdef _WIN32
    _putenv_s("RP_COVERS", argv[i + 2]);
#else
    setenv("RP_COVERS", argv[i + 2], 1);
#endif
    int category = !strcmp(argv[i + 3], "game") ? RP_CAT_GAME : RP_CAT_MEDIA;
    int matched = picture_match(&im, col, top, category, atoi(argv[i + 4]), argv[i + 5]);
    printf("%d\n", matched);
    if (matched && category == RP_CAT_MEDIA && youtube_title_name(argv[i + 5])) {
      if (youtube_library_match_signature > 0)
        fprintf(stderr, "firma alt%d\n", youtube_library_match_signature);
      else
        fprintf(stderr, "firma scan\n");
    }
    frame_free(&im);
    return 0;
  }
  if (!strcmp(cmd, "_libdecision") && i + 5 < argc) {  // test: title-name plus artwork policy for a library candidate
    int category = !strcmp(argv[i + 1], "game") ? RP_CAT_GAME : RP_CAT_MEDIA;
    int decision = library_candidate_decision(category, argv[i + 2], atoi(argv[i + 3]),
                                             atoi(argv[i + 4]), atoi(argv[i + 5]) != 0);
    printf("%d\n", decision);
    return 0;
  }
  if (!strcmp(cmd, "_row") && i + 3 < argc) {  // test: the home row by picture on a saved capture
    Image im;
    if (load_picture(argv[i + 1], &im)) return 1;
    int who[ROW_SLOTS];
    double d[ROW_SLOTS];
    verbose = true;
    double t = elapsed();
    row_identify(&im, argv[i + 2], argv[i + 3], who, d, i + 4 < argc ? atoi(argv[i + 4]) : 0);
    printf("%.0f ms\n", (elapsed() - t) * 1000);
    row_say(who, d);
    frame_free(&im);
    return 0;
  }
  if (!strcmp(cmd, "_row_alt") && i + 2 < argc) {  // test: one alternate home-row image without a saved scan
    Image im;
    if (load_picture(argv[i + 1], &im)) return 1;
    int signature = 0;
    verbose = true;
    printf("%d\n", row_identify_alternate(&im, argv[i + 2], &signature));
    frame_free(&im);
    return 0;
  }
  if (!strcmp(cmd, "_menurow") && i + 4 < argc) {  // test: menu_row on a picture, with the menu at x y0 w
    menu_geo.known = true;
    menu_geo.x = atoi(argv[i + 2]);
    menu_geo.y0 = atoi(argv[i + 3]);
    menu_geo.w = atoi(argv[i + 4]);
    Image im;
    if (load_picture(argv[i + 1], &im)) return 1;
    double best = 0;
    int ry = menu_row(&im, &best);
    char *t = ry >= 0 ? menu_item_text(&im, menu_geo.x, ry, menu_geo.w) : NULL;
    printf("%s\ty %d (%.2f)\t«%s»%s\n", argv[i + 1], ry, best, t ? t : "", says_info(t) ? "\tINFORMACION" : "");
    free(t);
    frame_free(&im);
    return 0;
  }
  if (!strcmp(cmd, "_menufocus") && i + 1 < argc) {  // test: the Options menu's framed item in saved pictures
    for (int k = i + 1; k < argc; k++) {
      Image im;
      int x, y, w;
      if (load_picture(argv[k], &im)) { printf("%s\tno se pudo leer\n", argv[k]); continue; }
      int c = -1, top = 0;
      const char *border = find_focus(&im, &c, &top) ? "borde" : "sin-borde";
      if (menu_focus(&im, &x, &y, &w)) {
        char *t = menu_item_text(&im, x, y, w);
        printf("%s\t%d,%d %d\t«%s»%s\t%s\n", argv[k], x, y, w, t ? t : "", says_info(t) ? "\tINFORMACION" : "",
               border);
        free(t);
      } else printf("%s\t-\t%s\n", argv[k], border);
      frame_free(&im);
    }
    return 0;
  }
  if (!strcmp(cmd, "_count") && i + 1 < argc) {
    int c[COUNT_CANDS], n = count_candidates(argv[i + 1], c);
    for (int k = 0; k < n; k++) printf("%s%d", k ? " " : "", c[k]);
    printf("\n");
    return 0;
  }
  if (!strcmp(cmd, "_judge") && i + 2 < argc) {
    char want[160], clean[256];
    norm_title(argv[i + 2], want, sizeof(want));
    clean_name(argv[i + 1], clean, sizeof(clean));
    printf("%d\t%s\n", judge(argv[i + 1], want), clean);
    return 0;
  }
  // For optimizing: rp _ocrbench FILE.png N x1 y1 x2 y2 [x1 y1 x2 y2...]: each box read N times, timed, no console.
  if (!strcmp(cmd, "_ocrbench") && i + 6 < argc) {
    FILE *f = fopen(argv[i + 1], "rb");
    if (!f) { fprintf(stderr, "rp: no puedo leer %s\n", argv[i + 1]); return 1; }
    static uint8_t data[16 << 20];
    size_t len = fread(data, 1, sizeof(data), f);
    fclose(f);
    Image img;
    char e[256];
    if (frame_decode(data, len, false, &img, e, sizeof(e))) { fprintf(stderr, "rp: %s\n", e); return 1; }
    // RP_NAV_SIM=WxH: as if the stream had come at that size (shrunk, then back to its size, as the search does).
    const char *sim = getenv("RP_NAV_SIM");
    int sw = 0, sh = 0, ow = img.w, oh = img.h;
    if (sim && sscanf(sim, "%dx%d", &sw, &sh) == 2 && sw >= 160 && sh >= 90 && (frame_resize(&img, sw, sh) || frame_resize(&img, ow, oh))) {
      fprintf(stderr, "rp: no pude simular %s\n", sim);
      return 1;
    }
    int reps = atoi(argv[i + 2]);
    if (reps < 1) reps = 1;
    for (int k = i + 3; k + 3 < argc; k += 4) {
      int x1 = atoi(argv[k]), y1 = atoi(argv[k + 1]), x2 = atoi(argv[k + 2]), y2 = atoi(argv[k + 3]);
      double best = 1e9, sum = 0;
      char *last = NULL;
      for (int r = 0; r < reps; r++) {
        double t = elapsed();
        char *s = frame_ocr(&img, x1, y1, x2, y2, e, sizeof(e));
        double d = elapsed() - t;
        if (!s) { fprintf(stderr, "rp: %s\n", e); return 1; }
        sum += d;
        if (d < best) best = d;
        free(last);
        last = s;
      }
      for (char *c = last; *c; c++)
        if (*c == '\n' || *c == '\r' || *c == '\t') *c = ' ';
      printf("%dx%d\t%.1f\t%.1f\t%s\n", x2 - x1, y2 - y1, 1000 * sum / reps, 1000 * best, last);
      free(last);
    }
    frame_free(&img);
    return 0;
  }
  if (!strcmp(cmd, "getres")) {
    printf("%dx%d\n", rw, rh);
    return 0;
  }
  if (!strcmp(cmd, "setres")) {
    fprintf(stderr, "rp: setres ya no existe: rp siempre pide 1080p a Remote Play\n");
    return 2;
  }

  Profile profiles[64];
  char err[512];
  int np = creds_load(profiles, 64, err, sizeof(err));
  if (np < 0) { fprintf(stderr, "rp: %s\n", err); return 1; }
  if (!strcmp(cmd, "list") || !strcmp(cmd, "profiles") || !strcmp(cmd, "perfiles")) {
    for (int k = 0; k < np; k++) printf("%s%s\n", profiles[k].name, profiles[k].paired ? "" : " (sin emparejar)");
    memset(profiles, 0, sizeof(profiles));
    return 0;
  }
  bool adding = !strcmp(cmd, "add");
  if (np == 0 && !adding) {
    fprintf(stderr, "rp: no hay perfiles; primero registra uno con: rp add\n");
    if (by_hand()) add_guide(stderr);
    return 2;
  }

  // The lib first: on Windows it starts Winsock, which inet_pton needs.
  if (chiaki_lib_init() != CHIAKI_ERR_SUCCESS) { fprintf(stderr, "rp: no pude iniciar la biblioteca\n"); return 1; }
  if (!conf.host[0]) {
    fprintf(stderr, "rp: falta la IP de la consola: ponla en %s (host=192.168.x.y), en RP_HOST o con --host\n",
            conf_path());
    if (adding) add_guide(stderr);
    return 2;
  }
  if (!host_ok(conf.host)) {
    fprintf(stderr, "rp: el host debe ser una IPv4 privada de la LAN (no %s)\n", conf.host);
    if (adding) add_guide(stderr);
    return 2;
  }
  signal(SIGINT, on_sigint);
  signal(SIGTERM, on_sigint);
#ifdef _WIN32
  SetConsoleCtrlHandler(on_console_ctrl, TRUE);
#endif

  if (!strcmp(cmd, "add")) {
    ChiakiLog log;
    chiaki_log_init(&log, CHIAKI_LOG_WARNING | CHIAKI_LOG_ERROR, log_cb, NULL);
    int rc = cmd_add(&log, &conf);
    if (rc) add_guide(stderr);
    return rc;
  }

  const Profile *p = &profiles[0];
  for (int k = 0; k < np; k++)
    if (!strcasecmp(cmd, profiles[k].name)) { p = &profiles[k]; i++; break; }
  if (i >= argc) { fprintf(stderr, "rp: faltan comandos para %s\n\n", p->name); usage(stderr); return 2; }
  for (; i < argc; i++) {
    // A script is a path ("/x/y", "./x", "x.rp"): a bare word stays a command even if a file has its name.
    bool looks_like_path = strchr(argv[i], '/') || strchr(argv[i], '.');
    if (looks_like_path && is_file(argv[i]) && !strstr(argv[i], ".png")) { if (add_words_from_file(argv[i])) return 2; }
    else if (nW < MAX_WORDS) W[nW++] = argv[i];
  }
  static Action acts[MAX_ACTIONS];
  int n = rp_parse(W, nW, acts, MAX_ACTIONS, err, sizeof(err));
  if (n < 0) { fprintf(stderr, "rp: %s\n\nComandos:\n", err); rp_print_commands(stderr); return 2; }
  if (n == 0) { fprintf(stderr, "rp: no hay comandos que correr\n"); return 2; }
  if (!p->paired) { fprintf(stderr, "rp: %s no está emparejado; empareja con: rp add\n", p->name); return 2; }
  int rc = run_session(p, &conf, acts, n);
  // The previous session still closing: 10 s apart, not 3. Twice (2026-11-11, 19:26 and 21:18) a new session asked
  // for right after a scan, with this answer and retries every 3 s, left Remote Play with no video at all (the
  // console accepts the session and sends no stream; only turning it off and on helped). A guess from those two, not
  // measured.
  for (int tries = 0; (rc == RC_IN_USE || rc == RC_NO_ANSWER) && tries < 3 && !interrupted; tries++) {
    fprintf(stderr, rc == RC_IN_USE ? "rp: la consola todavía tiene abierta la sesión anterior; reintento en 10 s\n"
                                    : "rp: la consola no respondió a la solicitud de sesión; reintento en 3 s\n");
    sleep_ms(rc == RC_IN_USE ? 10000 : 3000);
    rc = run_session(p, &conf, acts, n);
  }
  if (rc == RC_IN_USE) { fprintf(stderr, "rp: Remote Play sigue ocupado en la consola\n"); rc = 1; }
  if (rc == RC_NO_ANSWER) { fprintf(stderr, "rp: no conectó: la consola no respondió a la solicitud de sesión\n"); rc = 1; }
  memset(profiles, 0, sizeof(profiles));
  return rc;
}
