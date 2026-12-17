# Fixed multi-architecture base: Supervisor 2026.04+ no longer supplies BUILD_FROM.
FROM ghcr.io/home-assistant/base:3.24

ARG CHIAKI_COMMIT=43728af2e639fecb8a7af1cd68c29820a40de973

RUN apk add --no-cache python3 py3-pip dbus ffmpeg-libavcodec ffmpeg-libswscale ffmpeg-libavutil \
    opus openssl tesseract-ocr tesseract-ocr-data-eng tesseract-ocr-data-spa

RUN python3 -m venv /opt/ps5ctl \
 && /opt/ps5ctl/bin/pip install --no-cache-dir bumble==0.0.236

ENV PATH="/opt/ps5ctl/bin:$PATH" PYTHONPATH="/app/host"

COPY third_party/rp /src/rp
COPY host/assets/youtube.png /src/rp/tests/youtube.png
COPY third_party/RP-LICENSE-GPL-3.0.txt /licenses/RP-LICENSE-GPL-3.0.txt

# Nanopb needs py3-protobuf from apk; the ps5ctl venv does not include it.
RUN apk add --no-cache --virtual .rp-build build-base cmake git pkgconf ffmpeg-dev \
    opus-dev openssl-dev protobuf-dev py3-protobuf py3-pillow linux-headers \
 && git init -q /src/chiaki \
 && git -C /src/chiaki remote add origin https://github.com/streetpea/chiaki-ng.git \
 && git -C /src/chiaki fetch -q --depth 1 origin "$CHIAKI_COMMIT" \
 && git -C /src/chiaki checkout -q FETCH_HEAD \
 && git -C /src/chiaki submodule update -q --init --depth 1 \
      third-party/nanopb third-party/jerasure third-party/gf-complete \
 && cmake -S /src/rp -B /src/build -DCHIAKI_NG=/src/chiaki \
      -DCMAKE_BUILD_TYPE=Release -Dnanopb_BUILD_GENERATOR=OFF \
      -DPython3_EXECUTABLE=/usr/bin/python3 \
 && make -C /src/build -j2 rp rp_unit rp_title_unit rp_row_unit rp_home_tab_unit rp_home_name_unit rp_frame_unit \
 && /src/build/rp_unit && /src/build/rp_title_unit && /src/build/rp_row_unit && /src/build/rp_home_tab_unit \
 && /src/build/rp_home_name_unit && /src/build/rp_frame_unit \
 && /usr/bin/python3 /src/rp/tests/home_row_images.py /src/build/rp \
 && /usr/bin/python3 /src/rp/tests/picture_identity.py /src/build/rp \
 && install -m 755 /src/build/rp /usr/local/bin/rp \
 && rm -rf /src \
 && apk del .rp-build

RUN apk add --no-cache libusb && /opt/ps5ctl/bin/pip install --no-cache-dir pyusb==1.3.1

COPY host /app/host
COPY third_party/ps5ctl /app/host/ps5ctl
COPY third_party/PS5CTL-LICENSE-GPL-3.0.txt /licenses/PS5CTL-LICENSE-GPL-3.0.txt
COPY run.sh /app/run.sh
RUN chmod 755 /app/run.sh
# Run discovery from the tests directory so stray same-named files in /app/host
# cannot shadow the test modules.
RUN cd /app/host/tests \
 && PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app/host python3 -m unittest discover -s .

CMD ["/app/run.sh"]
