// A visible signature or exact label is a candidate even if its other confirmation did not succeed.
// Do not treat that as absence and search another category; the caller may still finish this category's search.
static bool indexed_picture_is_confirmed(int visual_match, bool exact_name) {
  return visual_match == 1 && exact_name;
}

static bool youtube_candidate_unconfirmed(int category, const char *title, int visual_match,
                                          bool exact_name, int decision) {
  static const char want[] = "youtube";
  if (category != RP_CAT_MEDIA || !title || strlen(title) != sizeof(want) - 1 ||
      decision == RP_SEARCH_CONFIRMED)
    return false;
  for (size_t i = 0; i < sizeof(want) - 1; i++) {
    char c = title[i];
    if (c >= 'A' && c <= 'Z') c = (char)(c + ('a' - 'A'));
    if (c != want[i]) return false;
  }
  return visual_match == 1 || (exact_name && decision == RP_SEARCH_ABSENT);
}
