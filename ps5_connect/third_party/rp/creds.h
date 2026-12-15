// rp: the credentials file, ~/.credentials (or $RP_CREDENTIALS). One profile per line:
//   <profile> <AccountId base64> [<RegistKey hex> <RP-Key hex> [<passcode>]]
// The two keys come from pairing (rp add); without them the profile cannot connect. The passcode is the profile's
// 4-digit login passcode on the console, sent when Remote Play has to sign the profile in. Lines starting with '#'
// are kept.
// The file is written with mode 600 and the previous one is kept as ~/.credentials.bak.
#ifndef RP_CREDS_H
#define RP_CREDS_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef struct {
  char name[64];
  char account_b64[16];   // 8 bytes in base64: 12 characters
  bool paired;
  uint8_t regist_key[16]; // as the console gave it (ASCII hex, zero padded)
  uint8_t rp_key[16];
  char passcode[8];       // "" when none is saved; else 4 digits
} Profile;

// The profile's login passcode from what the user typed: 4 digits ("2250"), or 4 buttons by name as the console's
// passcode screen shows them ("up up r1 square", "↑ ↑ R1 □"): ←1 ↑2 →3 ↓4 R1 5 R2 6 L1 7 L2 8 △9 □0.
// Writes the 4 digits to out (5 bytes) and returns 0, or -1 with a message.
int creds_passcode_digits(const char *typed, char *out, char *err, size_t err_size);

const char *creds_path(void);

// Reads every profile; returns how many (0 when the file does not exist), or -1 with a message.
int creds_load(Profile *out, int max, char *err, size_t err_size);

// Adds or replaces the profile with the same name. Returns 0, or -1 with a message.
int creds_save(const Profile *p, char *err, size_t err_size);

// A profile name: letters, digits, '-', '_' and '.', up to 63 characters.
bool creds_valid_name(const char *name);

#endif
