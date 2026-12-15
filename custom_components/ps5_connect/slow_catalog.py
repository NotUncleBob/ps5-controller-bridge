"""Map the bundled Remote Play scanner's inventory to PS5 Connect titles."""


def from_remote_play(result):
    titles = []
    for row in result.get("titles", []):
        prefix = {"game": "RPGM", "media": "RPMD"}.get(row.get("category"))
        index = row.get("index")
        if prefix is None or type(index) is not int or not 1 <= index <= 2000:
            continue
        titles.append({
            "title_id": f"{prefix}{index:05d}",
            "title_name": row["name"], "category": row["category"],
            "index": index, "cover": row.get("cover"),
            "certain": row.get("certain") is True, "system": False,
        })
    return {"titles": titles, "source": "remote_play",
            "incomplete": result.get("complete") is not True,
            "registered_unavailable": False}
