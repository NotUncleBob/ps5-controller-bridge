/* Read-only probe: returns the console's Bluetooth link record for ONE controller over a TCP socket, then exits.
 *
 * The client (ps5ctl/bt/keyread.py) stamps a request into its copy of this ELF before sending it to the console's
 * ELF loader: a one-time nonce (32 hex), the controller address (12 hex) and a TCP port (5 digits). The probe reads
 * the 32 Bluetooth registry records with sceRegMgrGetBin (no registry writes), picks the one whose first 6 bytes are
 * that address, listens once on the port for up to 30 s and sends:
 *
 *     {"request":"<nonce>","target":"<12 hex>","ok":true|false,"slot":N,"readable":N,"matching":N,"error":...}\n
 *     <1000 bytes of the record, only when ok>
 *
 * Nothing is written to the console's disk and nothing is printed about the record. */
#include <errno.h>
#include <netinet/in.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

extern int sceRegMgrGetBin(long key, void *value, int size);

#define RECORD_SIZE 1000
#define FIRST_KEY 302055680L
#define KEY_STEP 65536L
#define SLOTS 32
#define WAIT_MS 30000

/* Replaced in the client's copy: "PS5CTL_REQ:" nonce ":" mac ":" port */
static const volatile char stamp[] = "PS5CTL_REQ:00000000000000000000000000000000:000000000000:00000";

static int hex_digit(char c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  return -1;
}

static int send_all(int fd, const void *data, size_t size) {
  size_t done = 0;
  while (done < size) {
    ssize_t n = send(fd, (const unsigned char *)data + done, size - done, 0);
    if (n < 0 && errno == EINTR) continue;
    if (n <= 0) return -1;
    done += (size_t)n;
  }
  return 0;
}

int main(void) {
  char nonce[33] = {0}, target[13] = {0}, digits[6] = {0};
  unsigned char mac_le[6], selected[RECORD_SIZE];
  int nonzero = 0, port = 0;
  for (int i = 0; i < 32; ++i) {
    nonce[i] = stamp[11 + i];
    if (hex_digit(nonce[i]) < 0) return 1;
    if (nonce[i] != '0') nonzero = 1;
  }
  for (int i = 0; i < 12; ++i) {
    target[i] = stamp[44 + i];
    if (hex_digit(target[i]) < 0) return 1;
  }
  for (int i = 0; i < 5; ++i) {
    digits[i] = stamp[57 + i];
    if (digits[i] < '0' || digits[i] > '9') return 1;
    port = port * 10 + (digits[i] - '0');
  }
  if (!nonzero || port < 1024 || port > 65535) return 1;
  /* target is big-endian text (AABBCCDDEEFF); the record starts with the address little-endian */
  for (int i = 0; i < 6; ++i)
    mac_le[5 - i] = (unsigned char)((hex_digit(target[i * 2]) << 4) | hex_digit(target[i * 2 + 1]));

  int readable = 0, matching = 0, slot = 0;
  memset(selected, 0, sizeof(selected));
  for (int n = 1; n <= SLOTS; ++n) {
    unsigned char buf[RECORD_SIZE] = {0};
    if (!sceRegMgrGetBin(FIRST_KEY + (n - 1) * KEY_STEP, buf, sizeof(buf))) {
      ++readable;
      if (!memcmp(buf, mac_le, 6)) {
        ++matching;
        slot = n;
        memcpy(selected, buf, sizeof(selected));
      }
    }
    memset(buf, 0, sizeof(buf));
  }
  const char *error = matching == 0 ? "not_found" : matching != 1 ? "ambiguous_target" : NULL;

  int server = socket(AF_INET, SOCK_STREAM, 0);
  if (server < 0) goto wipe;
  int one = 1;
  setsockopt(server, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
  struct sockaddr_in addr;
  memset(&addr, 0, sizeof(addr));
  addr.sin_family = AF_INET;
  addr.sin_port = htons((uint16_t)port);
  addr.sin_addr.s_addr = htonl(INADDR_ANY);
  if (bind(server, (struct sockaddr *)&addr, sizeof(addr)) || listen(server, 1)) goto close_server;
  struct pollfd waiting = {.fd = server, .events = POLLIN};
  if (poll(&waiting, 1, WAIT_MS) != 1) goto close_server;
  int client = accept(server, NULL, NULL);
  if (client >= 0) {
    char header[384];
    int len = snprintf(header, sizeof(header),
                       "{\"request\":\"%s\",\"target\":\"%s\",\"ok\":%s,\"slot\":%d,\"readable\":%d,\"matching\":%d,"
                       "\"error\":%s%s%s}\n",
                       nonce, target, error ? "false" : "true", slot, readable, matching, error ? "\"" : "",
                       error ? error : "null", error ? "\"" : "");
    if (!send_all(client, header, (size_t)len) && !error) send_all(client, selected, sizeof(selected));
    shutdown(client, SHUT_RDWR);
    close(client);
  }
close_server:
  close(server);
wipe:
  memset(selected, 0, sizeof(selected));
  return error ? 1 : 0;
}
