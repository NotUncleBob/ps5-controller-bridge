// For C libraries without pthread_clockjoin_np (musl, as in Alpine and the Home Assistant add-on): chiaki-ng's
// lib/src/thread.c calls it for a timed join; CMakeLists.txt force-includes this header into the lib only when the
// libc lacks it, and clockjoin.c does the same wait with pthread_timedjoin_np.
#ifndef RP_CLOCKJOIN_H
#define RP_CLOCKJOIN_H
// First thing in every file of the lib, so the GNU extensions some of them ask for later must be on from here.
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include <pthread.h>
#include <time.h>

int rp_pthread_clockjoin_np(pthread_t thread, void **retval, clockid_t clock, const struct timespec *abstime);
#define pthread_clockjoin_np rp_pthread_clockjoin_np

#endif
