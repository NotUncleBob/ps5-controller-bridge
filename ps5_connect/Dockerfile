# Fixed multi-architecture base: Supervisor 2026.04+ no longer supplies BUILD_FROM.
FROM ghcr.io/home-assistant/base:3.24

RUN apk add --no-cache python3

COPY host /app/host
COPY run.sh /app/run.sh
RUN chmod 755 /app/run.sh

CMD ["/app/run.sh"]
