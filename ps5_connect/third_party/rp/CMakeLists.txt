cmake_minimum_required(VERSION 3.16)
project(rp C)

# CHIAKI_NG: a checkout of github.com/streetpea/chiaki-ng with the submodules third-party/nanopb, third-party/jerasure
# and third-party/gf-complete (build.sh fetches it at a fixed commit). The lib is built as rpharness builds it
# (tools/prosperosunshine/harness/client-rp): without the PSN code, which noremote.c stands in for.
set(CN ${CHIAKI_NG})
set(CMAKE_C_STANDARD 11)

find_package(Threads REQUIRED)
find_package(Python3 REQUIRED COMPONENTS Interpreter)
set(PYTHON_EXECUTABLE ${Python3_EXECUTABLE})

if(WIN32)
  # llvm-mingw on Windows (win/build.ps1): OpenSSL and Opus from MSYS2's ucrt64 packages (static), FFmpeg from
  # BtbN's shared build (DLLs next to rp.exe), OCR from Windows itself (win/ocr_win.c).
  set(RP_DEPS "" CACHE PATH "folder with ucrt64/ (OpenSSL, Opus) and ffmpeg-*/ (FFmpeg shared)")
  set(OPENSSL_ROOT_DIR ${RP_DEPS}/ucrt64)
  set(OPENSSL_USE_STATIC_LIBS TRUE)
  find_package(OpenSSL REQUIRED)
  set(OPUS_INCLUDE_DIRS ${RP_DEPS}/ucrt64/include/opus)
  set(OPUS_LIBRARIES ${RP_DEPS}/ucrt64/lib/libopus.a)
  file(GLOB FFMPEG_DIR LIST_DIRECTORIES true ${RP_DEPS}/ffmpeg-*)
  set(FFMPEG_INCLUDE_DIRS ${FFMPEG_DIR}/include)
  set(FFMPEG_LIBRARIES ${FFMPEG_DIR}/lib/avcodec.lib ${FFMPEG_DIR}/lib/avutil.lib ${FFMPEG_DIR}/lib/swscale.lib)
else()
  find_package(OpenSSL REQUIRED)
  find_package(PkgConfig REQUIRED)
  pkg_check_modules(OPUS REQUIRED opus)
  pkg_check_modules(FFMPEG REQUIRED libavcodec libavutil libswscale)
endif()

add_definitions(-DPB_C99_STATIC_ASSERT)
add_subdirectory(${CN}/third-party/nanopb nanopb EXCLUDE_FROM_ALL)
set(NANOPB_GENERATOR_PY ${CN}/third-party/nanopb/generator/nanopb_generator.py)
find_program(PROTOC protoc)
if(PROTOC)
  add_subdirectory(${CN}/lib/protobuf protobuf)
else()
  # No protoc (Windows): win/proto2pb.py writes the descriptor protoc would, and the nanopb_pb2 module the
  # generator needs. Same takion.pb.c/.h out of nanopb.
  set(PB_DIR ${CMAKE_CURRENT_BINARY_DIR}/protobuf)
  file(MAKE_DIRECTORY ${PB_DIR})
  set(NANOPB_PB2 ${CN}/third-party/nanopb/generator/proto/nanopb_pb2.py)
  add_custom_command(OUTPUT ${NANOPB_PB2}
    COMMAND ${PYTHON_EXECUTABLE} ${CMAKE_CURRENT_SOURCE_DIR}/win/proto2pb.py --pb2
            ${CN}/third-party/nanopb/generator/proto/nanopb.proto ${NANOPB_PB2}
    DEPENDS ${CMAKE_CURRENT_SOURCE_DIR}/win/proto2pb.py)
  add_custom_command(OUTPUT ${PB_DIR}/takion.pb.c ${PB_DIR}/takion.pb.h
    COMMAND ${PYTHON_EXECUTABLE} ${CMAKE_CURRENT_SOURCE_DIR}/win/proto2pb.py ${CN}/lib/protobuf/takion.proto ${PB_DIR}/takion.pb
    COMMAND ${PYTHON_EXECUTABLE} ${NANOPB_GENERATOR_PY} takion.pb
    WORKING_DIRECTORY ${PB_DIR}
    DEPENDS ${CN}/lib/protobuf/takion.proto ${NANOPB_PB2})
  set(CHIAKI_LIB_PROTO_SOURCE_FILES ${PB_DIR}/takion.pb.c)
  set(CHIAKI_LIB_PROTO_HEADER_FILES ${PB_DIR}/takion.pb.h)
  set(CHIAKI_LIB_PROTO_INCLUDE_DIR ${PB_DIR})
  add_custom_target(chiaki-pb DEPENDS ${PB_DIR}/takion.pb.c ${PB_DIR}/takion.pb.h)
endif()
set_source_files_properties(${CHIAKI_LIB_PROTO_SOURCE_FILES} ${CHIAKI_LIB_PROTO_HEADER_FILES} PROPERTIES GENERATED TRUE)

add_library(gf_complete STATIC
  ${CN}/third-party/gf-complete/src/gf.c ${CN}/third-party/gf-complete/src/gf_wgen.c
  ${CN}/third-party/gf-complete/src/gf_w4.c ${CN}/third-party/gf-complete/src/gf_w8.c
  ${CN}/third-party/gf-complete/src/gf_w16.c ${CN}/third-party/gf-complete/src/gf_w32.c
  ${CN}/third-party/gf-complete/src/gf_w64.c ${CN}/third-party/gf-complete/src/gf_w128.c
  ${CN}/third-party/gf-complete/src/gf_rand.c ${CN}/third-party/gf-complete/src/gf_general.c
  ${CN}/third-party/gf-complete/src/gf_cpu.c)
target_include_directories(gf_complete PUBLIC ${CN}/third-party/gf-complete/include)
add_library(jerasure STATIC
  ${CN}/third-party/jerasure/src/galois.c ${CN}/third-party/jerasure/src/jerasure.c
  ${CN}/third-party/jerasure/src/reed_sol.c ${CN}/third-party/jerasure/src/cauchy.c
  ${CN}/third-party/jerasure/src/liberation.c)
target_include_directories(jerasure PUBLIC ${CN}/third-party/jerasure/include)
target_link_libraries(jerasure gf_complete)

file(GLOB CHIAKI_SRC ${CN}/lib/src/*.c)
list(REMOVE_ITEM CHIAKI_SRC
  ${CN}/lib/src/aia.c ${CN}/lib/src/aia_openssl.c ${CN}/lib/src/ffmpegdecoder.c ${CN}/lib/src/pidecoder.c)
list(APPEND CHIAKI_SRC ${CN}/lib/src/remote/rudp.c ${CN}/lib/src/remote/rudpsendbuffer.c
  ${CMAKE_CURRENT_SOURCE_DIR}/noremote.c)
set(CHIAKI_LIB_ENABLE_OPUS 1)
set(CHIAKI_LIB_ENABLE_PI_DECODER 0)
set(CHIAKI_LIB_ENABLE_FFMPEG_DECODER 0)
configure_file(${CN}/lib/config.h.in ${CMAKE_CURRENT_BINARY_DIR}/include/chiaki/config.h)

add_library(chiaki STATIC ${CHIAKI_SRC} ${CHIAKI_LIB_PROTO_SOURCE_FILES})
add_dependencies(chiaki chiaki-pb)
target_include_directories(chiaki PRIVATE ${CMAKE_CURRENT_SOURCE_DIR}/shim)
target_compile_options(chiaki PRIVATE -Wno-deprecated-declarations)
target_include_directories(chiaki PUBLIC ${CN}/lib/include ${CMAKE_CURRENT_BINARY_DIR}/include
  ${CHIAKI_LIB_PROTO_INCLUDE_DIR} ${CN}/third-party/nanopb ${OPUS_INCLUDE_DIRS})
target_link_libraries(chiaki PUBLIC protobuf-nanopb-static jerasure OpenSSL::Crypto ${OPUS_LIBRARIES} Threads::Threads)
if(WIN32)
  # What chiaki-ng's lib links on Windows, plus what a static libcrypto needs.
  target_link_libraries(chiaki PUBLIC ws2_32 wsock32 bcrypt iphlpapi crypt32 user32 advapi32)
else()
  target_link_libraries(chiaki PUBLIC m)
  # musl (Alpine: the Home Assistant add-on) has no pthread_clockjoin_np, which lib/src/thread.c calls.
  include(CheckSymbolExists)
  set(CMAKE_REQUIRED_DEFINITIONS -D_GNU_SOURCE)
  set(CMAKE_REQUIRED_LIBRARIES Threads::Threads)
  check_symbol_exists(pthread_clockjoin_np pthread.h RP_HAVE_CLOCKJOIN)
  if(NOT RP_HAVE_CLOCKJOIN)
    target_sources(chiaki PRIVATE ${CMAKE_CURRENT_SOURCE_DIR}/clockjoin.c)
    target_compile_options(chiaki PRIVATE -include ${CMAKE_CURRENT_SOURCE_DIR}/shim/clockjoin.h)
  endif()
endif()

set(RP_SOURCES rp.c parse.c creds.c frame.c)
if(WIN32)
  list(APPEND RP_SOURCES win/ocr_win.c)
endif()
add_executable(rp ${RP_SOURCES})
target_include_directories(rp PRIVATE ${FFMPEG_INCLUDE_DIRS})
target_link_libraries(rp chiaki ${FFMPEG_LIBRARIES} ${CMAKE_DL_LIBS})
target_compile_options(rp PRIVATE -Wall -Wextra -Wno-unused-parameter)
if(WIN32)
  # runtimeobject: WinRT (OCR); shell32: the UTF-16 command line. -static: no libwinpthread/libunwind DLLs to carry.
  target_link_libraries(rp runtimeobject shell32 ole32 -static)
endif()

# Parser and credentials file, without chiaki or a console.
add_executable(rp_unit tests/unit.c parse.c creds.c)
target_include_directories(rp_unit PRIVATE ${CMAKE_CURRENT_SOURCE_DIR})
target_compile_options(rp_unit PRIVATE -Wall -Wextra)
if(WIN32)
  target_link_libraries(rp_unit -static)
endif()

# Exercise the actual opening state machine with a fake UI, without chiaki or a console.
add_executable(rp_title_unit tests/title_open.c)
target_include_directories(rp_title_unit PRIVATE ${CMAKE_CURRENT_SOURCE_DIR})
target_compile_options(rp_title_unit PRIVATE -Wall -Wextra -Wno-unused-parameter)
if(WIN32)
  target_link_libraries(rp_title_unit -static)
endif()

add_executable(rp_row_unit tests/home_row.c)
target_include_directories(rp_row_unit PRIVATE ${CMAKE_CURRENT_SOURCE_DIR})
target_compile_options(rp_row_unit PRIVATE -Wall -Wextra -Wno-unused-parameter)
if(WIN32)
  target_link_libraries(rp_row_unit -static)
endif()

add_executable(rp_home_tab_unit tests/home_tab.c)
target_include_directories(rp_home_tab_unit PRIVATE ${CMAKE_CURRENT_SOURCE_DIR})
target_compile_options(rp_home_tab_unit PRIVATE -Wall -Wextra -Wno-unused-parameter)
if(WIN32)
  target_link_libraries(rp_home_tab_unit -static)
endif()

add_executable(rp_home_name_unit tests/home_name_stability.c)
target_include_directories(rp_home_name_unit PRIVATE ${CMAKE_CURRENT_SOURCE_DIR})
target_compile_options(rp_home_name_unit PRIVATE -Wall -Wextra -Wno-unused-parameter)
if(WIN32)
  target_link_libraries(rp_home_name_unit -static)
endif()

add_executable(rp_frame_unit tests/frame_write.c frame.c)
target_include_directories(rp_frame_unit PRIVATE ${CMAKE_CURRENT_SOURCE_DIR} ${FFMPEG_INCLUDE_DIRS})
target_compile_options(rp_frame_unit PRIVATE -Wall -Wextra -Wno-unused-parameter)
target_link_libraries(rp_frame_unit ${FFMPEG_LIBRARIES} Threads::Threads ${CMAKE_DL_LIBS})
if(WIN32)
  target_link_libraries(rp_frame_unit -static)
endif()
