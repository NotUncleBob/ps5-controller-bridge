// rp: the few POSIX calls that differ on Windows (mingw-w64 / llvm-mingw).
#ifndef RP_COMPAT_H
#define RP_COMPAT_H

#include <string.h>
#include <time.h>

#ifdef _WIN32
#include <stdlib.h>
#ifndef strtok_r
#define strtok_r strtok_s  // same signature in the MS CRT
#endif
#define strcasecmp _stricmp
#define strncasecmp _strnicmp
static inline struct tm *rp_localtime(const time_t *t, struct tm *out) { return localtime_s(out, t) ? NULL : out; }
// The user's home: %USERPROFILE% (HOME, when set by Git Bash or MSYS, may be a POSIX path).
static inline const char *rp_home(void) {
  const char *h = getenv("USERPROFILE");
  return h && *h ? h : ".";
}
#else
#include <stdlib.h>
#include <strings.h>
static inline struct tm *rp_localtime(const time_t *t, struct tm *out) { return localtime_r(t, out); }
static inline const char *rp_home(void) {
  const char *h = getenv("HOME");
  return h && *h ? h : ".";
}
#endif

#endif
