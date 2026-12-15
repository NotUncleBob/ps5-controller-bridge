// Stand-ins for chiaki-ng's PSN code, which rpharness leaves out on purpose: src/remote/holepunch.c (Sony's servers,
// STUN, libcurl, json-c, miniupnpc) and src/aia*.c (fetching certificates with libcurl). The lib only reaches these
// with a holepunch session, and rpharness never creates one; if it ever did, every call fails instead of going out.
// These are all seven holepunch functions the rest of the lib names (checked against chiaki-ng 43728af).
#ifdef _WIN32
#include <winsock2.h>
#include <ws2tcpip.h>  // INET6_ADDRSTRLEN, which holepunch.h uses without including it
#else
#include <netinet/in.h>
#endif

#include <chiaki/common.h>
#include <chiaki/remote/holepunch.h>

#include <stddef.h>
#include <string.h>

ChiakiErrorCode chiaki_aia_init(void) { return CHIAKI_ERR_SUCCESS; }
void chiaki_aia_fini(void) {}

uint16_t chiaki_get_ps_ctrl_port(ChiakiHolepunchSession session) {
  (void)session;
  return 0;
}

chiaki_socket_t *chiaki_get_holepunch_sock(ChiakiHolepunchSession session, ChiakiHolepunchPortType type) {
  (void)session;
  (void)type;
  return NULL;
}

ChiakiErrorCode chiaki_holepunch_session_punch_hole(ChiakiHolepunchSession session, ChiakiHolepunchPortType port_type) {
  (void)session;
  (void)port_type;
  return CHIAKI_ERR_INVALID_DATA;
}

void chiaki_holepunch_session_fini(ChiakiHolepunchSession session) { (void)session; }

ChiakiErrorCode holepunch_session_create_offer(ChiakiHolepunchSession session) {
  (void)session;
  return CHIAKI_ERR_INVALID_DATA;
}

ChiakiHolepunchRegistInfo chiaki_get_regist_info(ChiakiHolepunchSession session) {
  (void)session;
  ChiakiHolepunchRegistInfo info;
  memset(&info, 0, sizeof(info));
  return info;
}

void chiaki_get_ps_selected_addr(ChiakiHolepunchSession session, char *ps_ip) {
  (void)session;
  if (ps_ip) ps_ip[0] = '\0';
}
