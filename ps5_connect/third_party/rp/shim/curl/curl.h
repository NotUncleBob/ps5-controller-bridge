// Not libcurl: chiaki's src/aia.h names the CURL type in prototypes that rpharness never builds (aia.c is left out,
// see noremote.c), and src/common.c includes that header. This keeps the type opaque so nothing links against curl.
#ifndef RPHARNESS_NO_CURL_H
#define RPHARNESS_NO_CURL_H
typedef void CURL;
#endif
