#ifndef PS5_CONNECT_RP_TRACE_H
#define PS5_CONNECT_RP_TRACE_H

#include <stdio.h>

#ifndef RP_TRACE_EVENT
#define RP_TRACE_EVENT(stage, reason, count) \
  fprintf(stderr, "PS5_CONNECT_TRACE stage=%s reason=%s count=%u\n", \
          (stage), (reason), (unsigned)(count))
#endif

#endif
