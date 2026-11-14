#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <unistd.h>
#include <errno.h>

/* Only sceRegMgrGetBin: no registry writes. The client stamps this public nonce
 * in its ELF copy; input, result and record paths are unique per request.
 * Never print record contents, link keys or hashes of keys. */
extern int sceRegMgrGetBin(long key, void *value, int size);
#ifndef DIR_LAB
#define DIR_LAB "/data/ps5-controller-bridge"
#endif
static const volatile char request_stamp[] = "PS5BT_REQUEST_00000000000000000000000000000000";

static int hex_digit(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

static int parse_mac(const char *text, size_t size, unsigned char *mac) {
    while (size && (text[size-1] == '\n' || text[size-1] == '\r')) --size;
    if (size != 17) return -1;
    for (int i=0; i<6; ++i) {
        int a=hex_digit(text[i*3]), b=hex_digit(text[i*3+1]);
        if (a<0 || b<0 || (i<5 && text[i*3+2]!=':')) return -1;
        mac[i]=(unsigned char)((a<<4)|b);
    }
    return 0;
}

static int save_atomic(const char *path, const void *data, size_t size) {
    char temporary[256];
    snprintf(temporary, sizeof(temporary), "%s.tmp", path);
    int fd=open(temporary, O_WRONLY|O_CREAT|O_EXCL, 0600);
    if (fd<0) return -1;
    int ok=fchmod(fd,0600)==0;
    size_t done=0;
    while (ok && done<size) {
        ssize_t n=write(fd,(const unsigned char *)data+done,size-done);
        if (n<0 && errno==EINTR) continue;
        if (n<=0) { ok=0; break; }
        done+=(size_t)n;
    }
    if (ok && fsync(fd)) ok=0;
    if (close(fd)) ok=0;
    if (ok && rename(temporary,path)) ok=0;
    if (!ok) unlink(temporary);
    return ok ? 0 : -1;
}

int main(void) {
    char request[33]={0}, input[256], result[256], path[256], text[64]={0}, hexmac[13]={0};
    int nonzero=0;
    for (int i=0; i<32; ++i) {
        request[i]=request_stamp[14+i];
        if (hex_digit(request[i])<0) return 1;
        if (request[i]!='0') nonzero=1;
    }
    if (!nonzero) { printf("{\"error\":\"unstamped request\"}\n"); return 1; }
    mkdir(DIR_LAB,0700);
    snprintf(input,sizeof(input),DIR_LAB "/target-%s.txt",request);
    snprintf(result,sizeof(result),DIR_LAB "/probe-summary-%s.json",request);
    int fd=open(input,O_RDONLY);
    ssize_t got=fd>=0 ? read(fd,text,sizeof(text)) : -1;
    if (fd>=0) close(fd);
    unsigned char mac[6], rev[6], selected[1000]={0};
    int readable=0, matched=0, slot=0, saved=0;
    const char *error="invalid_target";
    if (got<0 || parse_mac(text,(size_t)got,mac)) goto finish;
    for (int i=0;i<6;++i) rev[5-i]=mac[i];
    snprintf(hexmac,sizeof(hexmac),"%02X%02X%02X%02X%02X%02X",mac[0],mac[1],mac[2],mac[3],mac[4],mac[5]);
    for (int n=1;n<=32;++n) {
        unsigned char buf[1000]={0};
        int err=sceRegMgrGetBin(302055680L+(n-1)*65536L,buf,sizeof(buf));
        if (!err) {
            ++readable;
            if (!memcmp(buf,rev,6)) {
                ++matched;
                slot=n;
                memcpy(selected,buf,sizeof(selected));
            }
        }
        memset(buf,0,sizeof(buf));
    }
    error=matched==0 ? "not_found" : matched!=1 ? "ambiguous_target" : "record_write_failed";
    if (matched==1) {
        snprintf(path,sizeof(path),DIR_LAB "/controller-%s-%s-slot-%02d.bin",hexmac,request,slot);
        if (!save_atomic(path,selected,sizeof(selected))) { saved=1000; error=NULL; }
    }
finish:
    memset(selected,0,sizeof(selected));
    char summary[512];
    snprintf(summary,sizeof(summary),
        "{\"request\":\"%s\",\"target\":\"%s\",\"ok\":%s,\"readable_records\":%d,"
        "\"matching_records\":%d,\"slot\":%d,\"saved_bytes\":%d,\"error\":%s%s%s}\n",
        request,hexmac,error ? "false":"true",readable,matched,slot,saved,
        error ? "\"":"",error ? error:"null",error ? "\"":"");
    if (save_atomic(result,summary,strlen(summary))) {
        printf("{\"error\":\"summary_write_failed\"}\n");
        return 1;
    }
    printf("%s",summary);
    return error ? 1 : 0;
}
