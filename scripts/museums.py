"""The museums page, /museums/ and /ja/museums/ (spec 4.13 and section 5)."""
from __future__ import annotations

from maps import map_point, venue_pin
from settings import PREFECTURES_JA

MUSEUMS_LEDE = "Classic cars on permanent display: where, when and how to get there."
MUSEUMS_DESCRIPTION = ("Where to see classic cars in Japan on any day: museums with opening times, "
                       "admission and access.")

# PREFECTURES_JA is written in JIS code order, Hokkaido first.
_PREFECTURE_ORDER = {name: i for i, name in enumerate(PREFECTURES_JA)}


def in_order(museums: list[dict]) -> list[dict]:
    return sorted(museums, key=lambda m: (_PREFECTURE_ORDER[m["prefecture"]], m["name_en"].casefold()))


def museum_entries(museums: list[dict], events: dict, make_pages: dict[str, str]) -> list[dict]:
    """Each museum as the page shows it, with its map dot and what its entry links to."""
    entries = []
    for m in in_order(museums):
        # venue_pin labels the Map link's pin with the venue's name, which here is the museum's.
        pin = venue_pin({**m, "venue_en": m["name_en"]})
        entries.append({**m, "pin": pin, "dot": map_point(pin["lat"], pin["lon"]) if pin else None,
                        "event_links": [events[slug] for slug in m.get("events") or []],
                        # A make with no group page stays plain text (path None).
                        "make_links": [(make, make_pages.get(make)) for make in m.get("makes") or []]})
    return entries


def links_in(museums: list[dict], make_pages: dict[str, str]) -> tuple[dict, dict]:
    """The museums each event page and each make page links to, keyed by event slug and by page path."""
    by_event: dict[str, list[dict]] = {}
    by_page: dict[str, list[dict]] = {}
    for m in in_order(museums):
        for slug in m.get("events") or []:
            by_event.setdefault(slug, []).append(m)
        # Two of a museum's makes can share one group page; it names the museum once.
        for path in dict.fromkeys(make_pages[make] for make in m.get("makes") or [] if make in make_pages):
            by_page.setdefault(path, []).append(m)
    return by_event, by_page
