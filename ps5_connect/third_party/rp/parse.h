// rp: turns the words of a command line or a script into actions (presses, pauses, screenshots, OCR). No chiaki here,
// so the parser builds and tests on its own.
#ifndef RP_PARSE_H
#define RP_PARSE_H

#include <stddef.h>
#include <stdint.h>

// chiaki's controller bits (lib/include/chiaki/controller.h), repeated so this file needs no chiaki header.
enum {
  RP_CROSS = 1 << 0, RP_CIRCLE = 1 << 1, RP_SQUARE = 1 << 2, RP_TRIANGLE = 1 << 3,
  RP_DPAD_LEFT = 1 << 4, RP_DPAD_RIGHT = 1 << 5, RP_DPAD_UP = 1 << 6, RP_DPAD_DOWN = 1 << 7,
  RP_L1 = 1 << 8, RP_R1 = 1 << 9, RP_L3 = 1 << 10, RP_R3 = 1 << 11,
  RP_OPTIONS = 1 << 12, RP_CREATE = 1 << 13, RP_TOUCHPAD = 1 << 14, RP_PS = 1 << 15,
  RP_L2 = 1 << 16, RP_R2 = 1 << 17,  // analog: pulled to 255
};

enum { RP_TOUCH_NONE, RP_TOUCH_LEFT, RP_TOUCH_CENTER, RP_TOUCH_RIGHT };

typedef enum { ACT_PRESS, ACT_SLEEP, ACT_SCREENSHOT, ACT_OCR, ACT_HOME, ACT_GOTO, ACT_SCAN } ActKind;
enum { RP_CAT_GAME = 1, RP_CAT_MEDIA = 2, RP_CAT_AUTO = 3 };
enum { RP_SEARCH_ERROR = -1, RP_SEARCH_ABSENT = 0, RP_SEARCH_CONFIRMED = 1, RP_SEARCH_UNCONFIRMED = 2 };

typedef struct {
  ActKind kind;
  // ACT_PRESS: everything held together for hold_ms, then released; repeated `repeat` times, 50 ms apart.
  uint32_t buttons;
  int16_t lx, ly, rx, ry;  // sticks, -32767..32767 (negative y is up, as SDL and chiaki read it)
  int touch;               // RP_TOUCH_*: a finger on that part of the touchpad while held
  int hold_ms;             // 0 = the default press length
  int gap_ms;              // between repeats; 0 = 50 ms
  int repeat;              // >= 1
  int sleep_ms;            // ACT_SLEEP
  char path[512];          // ACT_SCREENSHOT: where to write the PNG ("" = a name with the date)
  int x1, y1, x2, y2;      // ACT_OCR: the box, in screen coordinates (see `rp getres`)
  int category;            // ACT_GOTO, ACT_SCAN: RP_CAT_GAME or RP_CAT_MEDIA
  int open;                // ACT_GOTO: 1 = press ✕ once the title is selected and confirmed
  char title[128];         // ACT_GOTO: the title to find
  int index;               // ACT_GOTO: its place in the library from a scan (1-based, "@9"); 0 = search for it
  char text[160];          // the words this action came from, for messages
} Action;

// Parses n words into at most max actions. Returns the count, or -1 with a message in err (an unknown word gets the
// closest names and the list of commands).
int rp_parse(char **words, int n, Action *out, int max, char *err, size_t err_size);

// The controller bits of one button name (any alias rp accepts), or 0 when the word is not a single button.
uint32_t rp_button_bits(const char *word);

// The list of commands and their main names, for help and errors.
void rp_print_commands(void *file);

#endif
