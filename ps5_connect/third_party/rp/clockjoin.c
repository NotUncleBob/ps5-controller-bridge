// pthread_clockjoin_np for musl (see shim/clockjoin.h): the deadline on `clock` turned into one on the realtime clock,
// which is what pthread_timedjoin_np waits on.
#define _GNU_SOURCE
#include <pthread.h>
#include <time.h>

int rp_pthread_clockjoin_np(pthread_t thread, void **retval, clockid_t clock, const struct timespec *abstime) {
  struct timespec now, deadline;
  clock_gettime(clock, &now);
  long long left = (long long)(abstime->tv_sec - now.tv_sec) * 1000000000LL + (abstime->tv_nsec - now.tv_nsec);
  if (left < 0) left = 0;
  clock_gettime(CLOCK_REALTIME, &deadline);
  long long ns = deadline.tv_nsec + left % 1000000000LL;
  deadline.tv_sec += (time_t)(left / 1000000000LL + ns / 1000000000LL);
  deadline.tv_nsec = (long)(ns % 1000000000LL);
  return pthread_timedjoin_np(thread, retval, &deadline);
}
