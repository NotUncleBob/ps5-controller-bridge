"""Preserve last-known titles while AVA1 reports a partial inventory."""


def retain_titles(previous, current):
    """Keep known IDs visible until a complete inventory can replace them."""
    if not previous or not (current.get("incomplete") or current.get("registered_unavailable")):
        return current
    known = {row["title_id"]: row for row in previous.get("titles", [])
             if row.get("title_id")}
    for row in current.get("titles", []):
        if row.get("title_id"):
            known[row["title_id"]] = row
    return {**current, "titles": sorted(known.values(), key=lambda row: row["title_id"]),
            "retained_from_previous": True}
