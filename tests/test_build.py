"""The built site as a whole: every page and file, the 404 and about pages, the deploy
workflow, site copy, analytics events, the footer and the output folder.

Run every test file: .venv/bin/python -B -m unittest discover -s tests -v
Shared helpers are in helpers.py.
"""

import json
import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urljoin

import yaml

from helpers import (build_site, CARS, instance_yaml, jsonld_blocks, make_fixture, NISSAN_LISTS, real_site, ROOT, temp_dir, unfold,
                     write_event, write_instance, write_site)
import build  # noqa: E402
import formatting  # noqa: E402
import rows  # noqa: E402
import settings  # noqa: E402
import validate  # noqa: E402


class BuildOutputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = temp_dir(cls)
        cls.data, cls.out = cls.tmp / "data", cls.tmp / "site"
        make_fixture(cls.data)
        build_site(cls.data, cls.out)
        cls.ics_raw = (cls.out / settings.FEED_FILE).read_bytes().decode("utf-8")
        cls.ics = unfold(cls.ics_raw)
        # The 404 page is not a page of the site (no sitemap entry, served at any depth),
        # so the "every page" checks leave it out and NotFoundPageTests covers it.
        cls.pages = {p.relative_to(cls.out).as_posix(): p.read_text(encoding="utf-8")
                     for p in cls.out.rglob("*.html") if p.name != "404.html"}


    def jsonld_by_name(self) -> dict:
        """Event blocks only: a page's breadcrumb trail is structured data too, but not an edition."""
        found = {}
        for page, html in self.pages.items():
            for block in jsonld_blocks(html):
                if block["@type"] == "Event":
                    found.setdefault(block["name"], []).append((page, block))
        return found

    # Structured data (offline proxy for the Rich Results Test)

    def test_timed_event_jsonld_uses_japan_offset(self):
        (page, block), = self.jsonld_by_name()["Autumn Rally, Shizuoka 2026"]
        self.assertEqual(block["startDate"], "2026-10-18T08:00:00+09:00")
        self.assertEqual(block["endDate"], "2026-10-19T16:00:00+09:00")

    def test_all_day_event_jsonld_is_date_only(self):
        (page, block), = self.jsonld_by_name()["Test Event 2026"]
        self.assertEqual((block["startDate"], block["endDate"]), ("2026-11-03", "2026-11-03"))

    def test_each_edition_has_exactly_one_jsonld_block_on_the_right_page(self):
        found = self.jsonld_by_name()
        self.assertEqual(set(found), {"Autumn Rally, Shizuoka 2026", "Test Event 2026", "Test Event 2027",
                                      "Hill Climb Spring 2026", "Hill Climb Autumn 2026"})
        for name, hits in found.items():
            self.assertEqual(len(hits), 1, f"{name} appears on {[p for p, _ in hits]}")
        self.assertEqual(found["Autumn Rally, Shizuoka 2026"][0][0], "events/autumn-rally/2026/index.html")
        self.assertEqual(found["Test Event 2026"][0][0], "events/culture-day-show/index.html")
        self.assertEqual(found["Hill Climb Spring 2026"][0][0], "events/hill-climb/index.html")
        self.assertEqual(found["Hill Climb Autumn 2026"][0][0], "events/hill-climb/2026-autumn/index.html")

    def test_jsonld_has_required_fields(self):
        for hits in self.jsonld_by_name().values():
            for _, b in hits:
                self.assertEqual(b["@type"], "Event")
                for key in ("name", "startDate", "location", "eventStatus", "url"):
                    self.assertIn(key, b)
                self.assertEqual(b["location"]["name"], "Test Park")
                self.assertEqual(b["location"]["address"]["addressCountry"], "JP")
                self.assertTrue(b["url"].startswith("https://classicmotoringjapan.com/"))

    def test_cancelled_maps_to_event_cancelled(self):
        (_, block), = self.jsonld_by_name()["Test Event 2027"]
        self.assertEqual(block["eventStatus"], "https://schema.org/EventCancelled")

    def test_free_flag_follows_fee(self):
        found = self.jsonld_by_name()
        self.assertTrue(found["Autumn Rally, Shizuoka 2026"][0][1]["isAccessibleForFree"])
        self.assertFalse(found["Test Event 2026"][0][1]["isAccessibleForFree"])

    def test_offer_carries_the_fee_in_yen(self):
        found = self.jsonld_by_name()
        self.assertEqual(found["Autumn Rally, Shizuoka 2026"][0][1]["offers"],
                         {"@type": "Offer", "price": 0, "priceCurrency": "JPY"})
        self.assertEqual(found["Test Event 2026"][0][1]["offers"],
                         {"@type": "Offer", "price": 1500, "priceCurrency": "JPY"})

    def test_home_page_alone_names_the_site(self):
        # Google reads the site name in its results from WebSite data on the home page.
        self.assertEqual(jsonld_blocks(self.pages["index.html"]),
                         [{"@context": "https://schema.org", "@type": "WebSite",
                           "name": "Classic Motoring Japan", "url": "https://classicmotoringjapan.com/"}])
        for page, html in self.pages.items():
            if page != "index.html":
                self.assertNotIn("WebSite", [b["@type"] for b in jsonld_blocks(html)], page)

    # Calendar feed (offline proxy for the phone subscription)

    def test_ics_uses_crlf_and_folds_at_75_octets(self):
        self.assertTrue(self.ics_raw.endswith("\r\n"))
        self.assertNotIn("\n", self.ics_raw.replace("\r\n", ""))
        for line in self.ics_raw.split("\r\n"):
            self.assertLessEqual(len(line.encode("utf-8")), 75, line)
        self.assertIn("\r\n ", self.ics_raw, "fixture should exercise folding")

    def test_ics_all_day_end_is_exclusive_and_never_utc(self):
        self.assertIn("DTSTART;VALUE=DATE:20261103", self.ics)
        self.assertIn("DTEND;VALUE=DATE:20261104", self.ics)

    def test_ics_timed_event_is_utc(self):
        self.assertIn("DTSTART:20261017T230000Z", self.ics)
        self.assertIn("DTEND:20261018T070000Z", self.ics)
        self.assertFalse(any(line.startswith("BEGIN:VTIMEZONE") for line in self.ics))

    def test_ics_timed_edition_over_several_days_repeats_its_hours_daily(self):
        # The times are each day's hours: one 32-hour block would claim the rally runs overnight.
        self.assertIn("RRULE:FREQ=DAILY;COUNT=2", self.ics)
        self.assertNotIn("DTEND:20261019T070000Z", self.ics)

    def test_ics_uid_dtstamp_sequence_status(self):
        self.assertIn("UID:autumn-rally-2026@classicmotoringjapan.com", self.ics)
        self.assertIn("DTSTAMP:20260920T000000Z", self.ics)
        self.assertIn("SEQUENCE:0", self.ics)
        self.assertIn("STATUS:CANCELLED", self.ics)
        self.assertEqual(self.ics.count("BEGIN:VEVENT"), 5)

    def test_ics_escapes_commas(self):
        self.assertIn("SUMMARY:Autumn Rally\\, Shizuoka", self.ics)

    def test_every_page_offers_a_live_subscription(self):
        for page, html in self.pages.items():
            self.assertIn('href="webcal://classicmotoringjapan.com/classic-car-events.ics"', html, page)
            self.assertIn("https://classicmotoringjapan.com/classic-car-events.ics", html, page)

    def test_the_feed_file_name_is_the_name_thunderbird_will_show(self):
        # Thunderbird has never read X-WR-CALNAME (bugzilla 168176, open since 2002). It
        # names a calendar after the last path segment, so the file name is the name.
        self.assertTrue((self.out / "classic-car-events.ics").is_file())
        self.assertFalse((self.out / "events.ics").exists())

    def test_the_calendar_names_itself_for_clients_that_do_read_it(self):
        self.assertIn("X-WR-CALNAME:Classic Motoring Japan", self.ics)
        self.assertIn("NAME:Classic Motoring Japan", self.ics)

    # Map links

    def test_a_venue_with_coordinates_gets_a_map_link(self):
        html = self.pages["events/autumn-rally/index.html"]
        self.assertIn('href="https://maps.apple.com/?ll=34.9756,138.3828&amp;q=Test%20Park"', html)
        self.assertIn(">Map</a>", html)

    def test_the_edition_page_pins_the_same_venue(self):
        html = self.pages["events/autumn-rally/2026/index.html"]
        self.assertIn("https://maps.apple.com/?ll=34.9756,138.3828&amp;q=Test%20Park", html)

    def test_a_venue_without_coordinates_shows_no_map_link(self):
        for page in ("events/hill-climb/index.html", "events/culture-day-show/index.html",
                     "index.html"):
            self.assertNotIn("maps.apple.com", self.pages[page], page)
            self.assertNotIn('class="map"', self.pages[page], page)

    def map_links(self) -> list[str]:
        found = [m for html in self.pages.values()
                 for m in re.findall(r'<a class="map".*?</a>', html, re.S)]
        self.assertTrue(found, "fixture should have map links to check")
        return found

    def test_every_map_link_is_drawn_with_a_pin_and_still_reads_as_text(self):
        for link in self.map_links():
            self.assertIn("<svg", link)
            self.assertTrue(link.endswith((">Map</a>", ">地図</a>")), link)

    def test_the_pin_is_decorative_and_never_reaches_a_screen_reader(self):
        for link in self.map_links():
            self.assertIn('aria-hidden="true"', link)
            self.assertIn('focusable="false"', link)

    def test_the_pin_follows_the_link_colour_instead_of_carrying_its_own(self):
        # currentColor is what makes one icon work in both themes.
        for link in self.map_links():
            svg = link[link.index("<svg"):link.index("</svg>")]
            self.assertIn('stroke="currentColor"', svg)
            self.assertNotIn("#", svg, "a baked-in colour would ignore dark mode")

    def test_the_pin_is_sized_in_the_markup_so_it_survives_a_missing_stylesheet(self):
        for link in self.map_links():
            svg = link[link.index("<svg"):link.index("</svg>")]
            self.assertIn('width="16"', svg)
            self.assertIn('height="16"', svg)

    def header_logos(self) -> list[str]:
        found = [re.search(r'<a class="brand".*?</a>', html, re.S).group(0)
                 for html in self.pages.values()]
        self.assertTrue(found)
        return [link[link.index("<svg"):link.index("</svg>")] for link in found]

    def test_the_header_logo_is_named_for_screen_readers(self):
        for svg in self.header_logos():
            self.assertIn('role="img"', svg)
            self.assertIn('aria-label="Classic Motoring Japan"', svg)

    def test_the_header_logo_takes_its_colours_from_the_stylesheet(self):
        # The swoosh gets a lighter red in dark mode and the wordmark follows the ink.
        for svg in self.header_logos():
            self.assertNotIn("#", svg, "a baked-in colour would ignore dark mode")
            self.assertIn('class="roof"', svg)
            self.assertIn('fill="currentColor"', svg)

    def test_the_header_logo_carries_no_background_or_metadata(self):
        for svg in self.header_logos():
            self.assertNotIn("<rect", svg)
            self.assertNotIn("<metadata", svg)

    def test_the_header_logo_is_sized_in_the_markup_so_it_survives_a_missing_stylesheet(self):
        for svg in self.header_logos():
            self.assertRegex(svg, r'<svg[^>]* width="\d+" height="\d+"')

    def test_the_calendar_entry_carries_the_pin(self):
        self.assertIn("GEO:34.9756;138.3828", self.ics)
        self.assertEqual(sum(line.startswith("GEO:") for line in self.ics), 1,
                         "only the venue with coordinates should carry one")

    def test_structured_data_carries_the_pin_only_where_there_is_one(self):
        found = self.jsonld_by_name()
        pinned = found["Autumn Rally, Shizuoka 2026"][0][1]["location"]
        self.assertEqual(pinned["geo"], {"@type": "GeoCoordinates",
                                         "latitude": 34.9756, "longitude": 138.3828})
        self.assertNotIn("geo", found["Test Event 2026"][0][1]["location"])

    # The year at a glance

    def test_the_home_page_opens_with_a_strip_per_year(self):
        html = self.pages["index.html"]
        self.assertIn(">2026: 4 events, Apr to Nov<", html)
        self.assertIn(">2027: 1 event, Nov<", html)

    def test_each_year_is_labelled_so_the_browser_can_drop_the_past_ones(self):
        # The build never reads the clock, so which years are past is decided in the browser,
        # the same way upcoming and past are. See tests/test_browser.py.
        html = self.pages["index.html"]
        self.assertIn('<li data-year="2026">', html)
        self.assertIn('<li data-year="2027">', html)
        self.assertIn('<div id="years">', html)

    def test_an_edition_sits_where_its_date_falls_in_the_year(self):
        # 12 Apr 2026 is day 102 of 365, so the bar starts 101 days in.
        self.assertIn("left: 27.67%", self.pages["index.html"])

    def test_a_one_day_edition_still_gets_a_visible_bar(self):
        self.assertIn("width: 1.0%", self.pages["index.html"])

    def test_a_cancelled_edition_is_drawn_apart_from_the_rest(self):
        self.assertEqual(self.pages["index.html"].count('<i class="off"'), 1)

    def test_the_year_strip_restates_the_list_and_stays_out_of_the_way(self):
        html = self.pages["index.html"]
        self.assertIn('<span class="chart-track" aria-hidden="true">', html)
        self.assertIn(">Jan<", html)
        self.assertIn(">Oct<", html)

    # Chips, dots and the column that earns its place

    def test_eras_render_as_chips(self):
        html = self.pages["events/hill-climb/index.html"]
        self.assertIn('<span class="chip">Prewar</span>', html)
        self.assertIn('<span class="chip">1950s</span>', html)
        self.assertIn("About 30 cars", html)

    def test_status_keeps_its_word_and_gains_a_dot(self):
        html = self.pages["events/culture-day-show/index.html"]
        self.assertIn('<span class="dot" aria-hidden="true"></span><span data-last-day="2026-11-03">Confirmed</span>', html)

    def test_cancelled_is_a_cross_so_its_shape_differs_from_the_confirmed_dot(self):
        # Both are red, so shape is what tells them apart, even in greyscale.
        html = self.pages["events/culture-day-show/index.html"]
        self.assertNotIn("dot cancelled", html)
        svg = re.search(r'<svg class="cross"[^>]*>.*?</svg>(?=Cancelled)', html, re.S).group(0)
        for attr in ('aria-hidden="true"', 'focusable="false"', 'stroke="currentColor"',
                     'width="8"', 'height="8"'):
            self.assertIn(attr, svg)
        self.assertNotIn("#", svg, "a baked-in colour would ignore dark mode")

    def test_the_details_column_goes_when_no_edition_has_a_page(self):
        no_pages = self.pages["events/culture-day-show/index.html"]
        self.assertEqual(no_pages.count("<th scope=\"col\" role=\"columnheader\">"), 3)
        self.assertNotIn('<span class="visually-hidden">Details</span>', no_pages)
        with_pages = self.pages["events/autumn-rally/index.html"]
        self.assertEqual(with_pages.count("<th scope=\"col\" role=\"columnheader\">"), 4)

    # Several editions in one year

    def test_editions_get_their_own_uid_and_calendar_name(self):
        self.assertIn("UID:hill-climb-2026-spring@classicmotoringjapan.com", self.ics)
        self.assertIn("UID:hill-climb-2026-autumn@classicmotoringjapan.com", self.ics)
        self.assertIn("SUMMARY:Hill Climb Spring", self.ics)
        self.assertIn("SUMMARY:Hill Climb Autumn", self.ics)
        # The word ends a name ("Kofu Station Automobile Expo New Year"), so every part is capitalised.
        self.assertEqual(formatting.fmt_edition("new-year"), "New Year")

    def test_editions_share_one_evergreen_page(self):
        html = self.pages["events/hill-climb/index.html"]
        self.assertIn("Spring 2026", html)
        self.assertIn("Autumn 2026", html)
        self.assertIn('href="../../events/hill-climb/2026-autumn/">Entry list</a>', html)

    def test_home_lists_each_edition_by_name(self):
        html = self.pages["index.html"]
        self.assertIn(">Hill Climb Spring</a>", html)
        self.assertIn(">Hill Climb Autumn</a>", html)

    # Every row carries its end date for the browser script (tests/test_browser.py has the other half)

    def test_home_rows_carry_end_dates_in_date_order(self):
        ends = re.findall(r'<li data-end="(\d{4}-\d{2}-\d{2})"', self.pages["index.html"])
        self.assertEqual(ends, ["2026-04-12", "2026-10-19", "2026-10-25", "2026-11-03", "2027-11-03"])

    # Old and budget devices: plain CSS only (see ~/.claude/DESIGN.md)

    def css(self) -> str:
        return (self.out / "static/style.css").read_text(encoding="utf-8")

    def test_stylesheet_declares_no_custom_properties(self):
        # var() is unsupported on IE and on Android browsers still in use.
        self.assertNotIn("var(--", self.css())
        self.assertIsNone(re.search(r"^\s*--[\w-]+\s*:", self.css(), re.M),
                          "custom property declared")

    def test_flex_containers_use_margins_not_gap(self):
        # Flex `gap` resolves to nothing on IE and Safari before 14.1: no fallback.
        for rule in re.findall(r"\{[^}]*display:\s*(?:inline-)?flex[^}]*\}", self.css()):
            self.assertNotIn("gap", rule, f"flex rule uses gap: {rule}")

    def test_dark_mode_is_defined_by_duplicating_colours(self):
        self.assertIn("@media (prefers-color-scheme: dark)", self.css())

    # Reproducibility and the home-page title

    def test_same_data_gives_identical_files(self):
        out2 = self.tmp / "site2"
        build_site(self.data, out2)
        files1 = sorted(p.relative_to(self.out) for p in self.out.rglob("*") if p.is_file())
        files2 = sorted(p.relative_to(out2) for p in out2.rglob("*") if p.is_file())
        self.assertEqual(files1, files2)
        for rel in files1:
            self.assertEqual((self.out / rel).read_bytes(), (out2 / rel).read_bytes(), str(rel))

    def test_home_title_is_fixed_text(self):
        self.assertIn("<title>Classic car events in Japan | Classic Motoring Japan</title>",
                      self.pages["index.html"])

    # Crawler and browser files

    def test_llms_txt_links_every_sitemap_page(self):
        # So a new kind of page cannot reach the sitemap and miss the index. The root is the
        # site llms.txt itself describes, so it is the one page not linked from it.
        llms = self.out_text("llms.txt")
        urls = re.findall(r"<loc>([^<]+)</loc>", self.out_text("sitemap.xml"))
        self.assertGreater(len(urls), 5)
        for url in urls:
            # llms.txt is in English: of the Japanese pages it lists the home page only (spec 6.6).
            if url != f"{settings.SITE_URL}/" and not url.startswith(f"{settings.SITE_URL}/ja/") or url == f"{settings.SITE_URL}/ja/":
                self.assertIn(f"({url})", llms)

    def test_robots_txt_allows_everything_and_points_at_the_sitemap(self):
        robots = (self.out / "robots.txt").read_text(encoding="utf-8")
        self.assertIn("User-agent: *", robots)
        self.assertIn("Allow: /", robots)
        self.assertIn("Sitemap: https://classicmotoringjapan.com/sitemap.xml", robots)

    def test_favicon_ico_sits_at_the_site_root_where_browsers_ask_for_it(self):
        ico = self.out / "favicon.ico"
        self.assertTrue(ico.is_file(), "browsers request /favicon.ico with no link tag")
        self.assertEqual(ico.read_bytes()[:4], b"\x00\x00\x01\x00", "not an ICO file")
        self.assertFalse((self.out / "static" / "favicon.ico").exists(),
                         "the .ico belongs at the root only, not copied into static/ as well")

    def test_every_page_offers_both_icon_formats(self):
        for page, html in self.pages.items():
            self.assertRegex(html, r'<link rel="icon" href="[^"]*favicon\.ico"', page)
            self.assertRegex(html, r'<link rel="icon" href="[^"]*static/favicon\.svg" type="image/svg\+xml">', page)

    # Content rules

    def test_edition_page_only_when_route_or_cars(self):
        self.assertIn("events/autumn-rally/2026/index.html", self.pages)
        self.assertNotIn("events/culture-day-show/2026/index.html", self.pages)
        self.assertNotIn("events/hill-climb/2026-spring/index.html", self.pages)

    def test_entry_list_labels_and_keeps_leading_zeros(self):
        html = self.pages["events/autumn-rally/2026/index.html"]
        self.assertIn('<h2 id="cars">Entry list</h2>', html)
        self.assertNotIn("Entry list as of", html, "the heading already says what the list is")
        self.assertIn("<p>As of 2026-09-15.", html)
        self.assertIn("Provisional: cars may withdraw or change.", html)
        self.assertIn(">037<", html)
        self.assertEqual(re.findall(r'<th scope="col">(.*?)</th>', html)[-4:],
                         ["No.", "Year", "Make", "Model"])

    def test_an_admission_fee_renders_as_yen(self):
        self.assertIn("\u00a51,500", self.pages["events/culture-day-show/index.html"])

    def test_every_page_shows_last_verified(self):
        # The About page describes the site and holds no event data to have checked. This fixture
        # has no museums, so neither does its museums page; test_museums.py checks their dates.
        for page, html in self.pages.items():
            if page in ("about/index.html", "museums/index.html", "ja/museums/index.html"):
                continue
            self.assertRegex(html, r"(Last verified</dt>\s*<dd>|Most recent check: )2026-09-20|最終確認(</dt>\s*<dd>|：)2026年9月20日", page)

    def test_internal_links_are_relative(self):
        for page, html in self.pages.items():
            self.assertNotRegex(html, r'(href|src)="/(?!/)', page)

    def test_sitemap_is_well_formed_and_lists_every_page(self):
        sitemap = (self.out / "sitemap.xml").read_text(encoding="utf-8")
        ET.fromstring(sitemap)
        for page in self.pages:
            url = "https://classicmotoringjapan.com/" + page.removesuffix("index.html")
            self.assertIn(f"<loc>{url}</loc>", sitemap)


    # Agent discovery files. GitHub Pages serves static files and nothing else, so the
    # checks that need response headers or content negotiation are out of reach; these
    # are the ones a file on disk can answer.

    def out_text(self, rel: str) -> str:
        return (self.out / rel).read_text(encoding="utf-8")

    def out_json(self, rel: str) -> dict:
        return json.loads(self.out_text(rel))

    def api_event(self, ident: str) -> dict:
        return next(e for e in self.out_json("api/events.json")["events"] if e["id"] == ident)

    def test_robots_txt_declares_content_signals_inside_the_wildcard_group(self):
        group = self.out_text("robots.txt").split("\n\n", 1)[0].splitlines()
        self.assertIn("User-agent: *", group)
        self.assertIn("Content-Signal: search=yes, ai-input=yes, ai-train=no", group)

    def test_robots_txt_states_the_same_preferences_in_the_ietf_vocabulary(self):
        # draft-ietf-aipref-attach's Content-Usage rule, in the same group as Content-Signal.
        group = self.out_text("robots.txt").split("\n\n", 1)[0].splitlines()
        self.assertIn("Content-Usage: search=y, ai-use=y, train-ai=n", group)

    def test_events_json_carries_one_record_per_edition_in_date_order(self):
        self.assertEqual([e["id"] for e in self.out_json("api/events.json")["events"]],
                         ["hill-climb-2026-spring", "autumn-rally-2026", "hill-climb-2026-autumn",
                          "culture-day-show-2026", "culture-day-show-2027"])

    def test_events_json_dates_are_strings_a_parser_can_read(self):
        rally = self.api_event("autumn-rally-2026")
        self.assertEqual(rally["start"], "2026-10-18")
        self.assertEqual(rally["end"], "2026-10-19")
        self.assertEqual(rally["start_time"], "08:00")
        self.assertEqual(rally["last_verified"], "2026-09-20")
        self.assertEqual(rally["status"], "confirmed")

    def test_events_json_keeps_a_free_event_distinct_from_one_with_no_fee_recorded(self):
        self.assertEqual(self.api_event("autumn-rally-2026")["spectator_fee_jpy"], 0)
        self.assertEqual(self.api_event("culture-day-show-2026")["spectator_fee_jpy"], 1500)

    def test_events_json_repeats_the_entry_list_the_page_tabulates(self):
        self.assertEqual(self.api_event("autumn-rally-2026")["cars"][1],
                         {"entry_no": "037", "year": 1934, "make": "Alfa Romeo", "model": "6C 1750 GS"})
        self.assertNotIn("cars", self.api_event("culture-day-show-2026"))

    def test_events_json_carries_a_prose_route_where_that_is_all_the_source_gave(self):
        rally = self.api_event("autumn-rally-2026")
        self.assertEqual(rally["route_en"], "Start Test Park 08:00, finish Test Harbour 16:00.")
        self.assertNotIn("route", rally)

    def test_events_json_gives_coordinates_only_where_the_pages_have_a_map_link(self):
        self.assertEqual(self.api_event("autumn-rally-2026")["lat"], 34.9756)
        self.assertNotIn("lat", self.api_event("culture-day-show-2026"))

    def test_events_json_points_at_the_page_a_reader_would_open(self):
        for e in self.out_json("api/events.json")["events"]:
            rel = e["url"].removeprefix(settings.SITE_URL + "/") + "index.html"
            self.assertIn(rel, self.pages, e["id"])

    def test_llms_txt_links_every_event_page_and_both_feeds(self):
        llms = self.out_text("llms.txt")
        linked = [page for page in self.pages if page.startswith("events/")]
        self.assertGreaterEqual(len(linked), 4)
        for page in linked:
            self.assertIn(f"{settings.SITE_URL}/{page.removesuffix('index.html')})", llms, page)
        self.assertIn(f"{settings.SITE_URL}/api/events.json", llms)
        self.assertIn(f"{settings.SITE_URL}/{settings.FEED_FILE}", llms)

    def test_llms_txt_names_an_edition_without_repeating_its_year(self):
        self.assertIn("): Shizuoka. Spring: 12 Apr 2026; Autumn: 25 Oct 2026.", self.out_text("llms.txt"))

    def test_llms_txt_marks_an_edition_that_is_not_going_ahead(self):
        self.assertIn("): Shizuoka. 3 Nov 2026; 3 Nov 2027 (cancelled).", self.out_text("llms.txt"))

    def test_the_manifest_is_served_at_both_well_known_names(self):
        """ARD v1.0 has a consumer fetch both names, and the document is the same at either."""
        current = self.out_text(".well-known/ard.json")
        self.assertEqual(current, self.out_text(".well-known/ai-catalog.json"))
        # The AI Catalog version ARD v1.0 pins, not ARD's own number.
        self.assertEqual(json.loads(current)["specVersion"], "0.9")

    def test_robots_txt_names_the_manifest_as_an_entry_source(self):
        self.assertIn(f"Agentmap: {settings.SITE_URL}/.well-known/ard.json",
                      self.out_text("robots.txt"))

    def test_every_page_advertises_the_manifest_under_both_relations(self):
        want = {"ard": ".well-known/ard.json", "ai-catalog": ".well-known/ai-catalog.json"}
        for page, html in self.pages.items():
            for rel, target in want.items():
                found = re.search(rf'<link rel="{rel}" href="([^"]*)"', html)
                self.assertIsNotNone(found, f"{page}: no rel={rel} link")
                self.assertEqual(urljoin(f"{settings.SITE_URL}/{page}", found.group(1)),
                                 f"{settings.SITE_URL}/{target}", page)

    def test_every_page_links_llms_txt_as_what_describes_it(self):
        for page, html in self.pages.items():
            found = re.search(r'<link rel="describedby" href="([^"]*)"', html)
            self.assertIsNotNone(found, page)
            self.assertEqual(urljoin(f"{settings.SITE_URL}/{page}", found.group(1)), f"{settings.SITE_URL}/llms.txt", page)

    def test_llms_txt_does_not_claim_every_record_is_the_organisers_own(self):
        # Some editions are sourced from a listing or a report, where the organiser has no page to link.
        self.assertNotIn("organiser's own page", self.out_text("llms.txt"))
        self.assertIn("otherwise a listing or report of the event", self.out_text("llms.txt"))

    def test_ard_manifest_matches_the_published_catalog_schema(self):
        catalog = self.out_json(".well-known/ai-catalog.json")
        self.assertEqual(set(catalog), {"specVersion", "host", "entries"})
        self.assertEqual(catalog["host"]["displayName"], settings.SITE_NAME)
        self.assertEqual(len(catalog["entries"]), 3)
        for entry in catalog["entries"]:
            where = entry["identifier"]
            self.assertRegex(where, r"^urn:air:classicmotoringjapan\.com:[a-z]+/[a-z]+$")
            self.assertTrue(entry["displayName"], where)
            self.assertRegex(entry["type"], r"^[a-z]+/[\w.+-]+$", where)
            # Pages types a file by its extension, and the entry has to declare what is served.
            served = {".json": "application/json", ".ics": "text/calendar", ".txt": "text/plain"}
            self.assertEqual(entry["type"], served[Path(entry["url"]).suffix], where)
            self.assertNotRegex(" ".join(entry["representativeQueries"]), r"\b20\d\d\b", "a year goes stale")
            self.assertNotIn("data", entry, "an entry carries url or data, never both")
            self.assertTrue(2 <= len(entry["representativeQueries"]) <= 5, where)

    def test_api_catalog_is_a_linkset_anchored_on_the_feeds(self):
        linkset = self.out_json(".well-known/api-catalog")["linkset"]
        self.assertEqual([e["anchor"] for e in linkset],
                         [f"{settings.SITE_URL}/api/events.json", f"{settings.SITE_URL}/{settings.FEED_FILE}"])
        for entry in linkset:
            self.assertEqual(entry["service-doc"][0]["type"], "text/html")

    def test_api_catalog_service_doc_is_a_page_that_links_the_feed(self):
        # service-doc is the feed's documentation: a page that never mentions it is not that.
        for entry in self.out_json(".well-known/api-catalog")["linkset"]:
            href = entry["service-doc"][0]["href"]
            page = href.removeprefix(settings.SITE_URL + "/") + "index.html"
            links = [urljoin(href, h) for h in re.findall(r'<a href="([^"]*)"', self.pages[page])]
            self.assertIn(entry["anchor"], links, href)

    def test_every_url_the_catalogs_advertise_is_a_file_the_build_wrote(self):
        linkset = self.out_json(".well-known/api-catalog")["linkset"]
        urls = [e["url"] for e in self.out_json(".well-known/ai-catalog.json")["entries"]]
        urls += [e["anchor"] for e in linkset]
        urls += [link["href"] for e in linkset for link in e["service-doc"]]
        self.assertEqual(len(urls), 7, "an advertised link that was never collected proves nothing")
        for url in urls:
            rel = url.removeprefix(settings.SITE_URL + "/")
            rel = rel + "index.html" if rel == "" or rel.endswith("/") else rel
            self.assertTrue((self.out / rel).is_file(), url)


class FeedMatchesPagesTests(unittest.TestCase):
    """api/events.json states what the edition's page states, value for value.

    build_api once worked out the address itself and lent an event's to an edition at
    another venue, while the page showed none (json-feed-and-agent-files review, 2026-11-24).
    """

    # Feed key -> how the page's row gives the same fact.
    SHARED = {
        "name": lambda r: r["full_name"], "url": lambda r: r["abs_url"],
        "venue": lambda r: r["venue"], "prefecture": lambda r: r["prefecture"],
        "street_address": lambda r: r["street_address"], "cutoff_year": lambda r: r["cutoff_year"],
        "lat": lambda r: r["pin"] and r["pin"]["lat"], "lon": lambda r: r["pin"] and r["pin"]["lon"],
        "venue_ja": lambda r: r["venue_ja"], "spectator_fee_jpy": lambda r: r["fee"],
    }

    @classmethod
    def setUpClass(cls):
        tmp = temp_dir(cls)
        data = tmp / "data"
        write_event(data, "meet", extra="venue_ja: テスト公園\nstreet_address: 1-1 Test, Shizuoka (静岡県テスト市1-1)\n"
                                         "lat: 34.9756\nlon: 138.3828\ncutoff_year: 1975\n")
        write_instance(data, "meet", 2026, instance_yaml("meet", 2026, "2026-11-03", "2026-11-03"))
        # Its own venue and nothing else: inherits no address and no pin.
        write_instance(data, "meet", 2027, instance_yaml("meet", 2027, "2027-11-03", "2027-11-03",
                                                         extra="venue_en: Other Field\n"))
        write_instance(data, "meet", 2028, instance_yaml("meet", 2028, "2028-11-03", "2028-11-03", extra=(
            'start_time: "09:00"\nend_time: "15:00"\nvenue_en: Far Field\nprefecture: Aichi\n'
            "street_address: 2-2 Far, Aichi (愛知県遠市2-2)\nlat: 35.1752\nlon: 137.0911\ncutoff_year: 1989\n"
            "spectator_fee_jpy: 800\n")))
        build_site(data, tmp / "site")
        events, editions = validate.load_and_validate(data)
        cls.rows = {f"{r['slug']}-{r['id']}": r for r in rows.make_rows(events, editions)}
        cls.feed = {e["id"]: e for e in json.loads((tmp / "site/api/events.json").read_text(encoding="utf-8"))["events"]}

    def test_the_fixture_gives_every_shared_field_two_different_values(self):
        # Otherwise a feed that ignored the edition's own value would pass unnoticed. Name and
        # URL are not inherited from the event, so they have no edition value to ignore.
        for key, page_value in self.SHARED.items():
            if key in ("name", "url"):
                continue
            self.assertGreater(len({repr(page_value(r)) for r in self.rows.values()}), 1, key)

    def test_every_record_states_what_its_page_states(self):
        self.assertEqual(set(self.feed), set(self.rows))
        for ident, r in self.rows.items():
            for key, page_value in self.SHARED.items():
                self.assertEqual(self.feed[ident].get(key), page_value(r), f"{ident}: {key}")


class FeedFieldsTests(unittest.TestCase):
    """What the feed says about hours, entering a car and Japanese (spec 8.1; review of 2026-12-25)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = temp_dir(cls)
        data = cls.tmp / "data"
        hours = 'start_time: "10:00"\nend_time: "17:00"\n'
        write_event(data, "meet", extra="entry_fee_jpy: 0\nentry_notes_en: |\n  Entry fees:\n  - Car: ¥2,000\n  - Motorcycle: ¥1,000\n")
        write_instance(data, "meet", 2026, instance_yaml("meet", 2026, "2026-11-03", "2026-11-03", extra=hours))
        write_instance(data, "meet", 2027, instance_yaml("meet", 2027, "2027-11-03", "2027-11-04", extra=hours))
        write_instance(data, "meet", 2028, instance_yaml("meet", 2028, "2028-11-03", "2028-11-03", status="cancelled"))
        write_event(data, "plain")
        write_instance(data, "plain", 2027, instance_yaml("plain", 2027, "2027-05-01", "2027-05-01"))
        build_site(data, cls.tmp / "site")
        feed = json.loads((cls.tmp / "site/api/events.json").read_text(encoding="utf-8"))
        cls.feed = {e["id"]: e for e in feed["events"]}

    def test_an_edition_with_no_hours_recorded_is_not_called_all_day(self):
        for ident, e in self.feed.items():
            self.assertNotIn("all_day", e, ident)
        self.assertNotIn("start_time", self.feed["plain-2027"])

    def test_hours_over_several_days_are_marked_as_each_days(self):
        self.assertIs(self.feed["meet-2027"]["hours_each_day"], True)
        self.assertNotIn("hours_each_day", self.feed["meet-2026"])
        self.assertNotIn("hours_each_day", self.feed["plain-2027"])

    def test_entry_fee_and_notes_are_on_the_latest_edition_going_ahead_only(self):
        self.assertEqual(self.feed["meet-2027"]["entry_fee_jpy"], 0)
        self.assertEqual(self.feed["meet-2027"]["entry_notes_en"], "Entry fees: Car: ¥2,000; Motorcycle: ¥1,000.")
        for ident in ("meet-2026", "meet-2028", "plain-2027"):
            self.assertNotIn("entry_fee_jpy", self.feed[ident], ident)
            self.assertNotIn("entry_notes_en", self.feed[ident], ident)

    def test_every_record_links_a_japanese_page_the_build_wrote(self):
        for ident, e in self.feed.items():
            self.assertTrue(e["url_ja"].startswith(f"{settings.SITE_URL}/ja/"), ident)
            self.assertTrue((self.tmp / "site" / e["url_ja"].removeprefix(settings.SITE_URL + "/") / "index.html").is_file(), ident)


class NotFoundPageTests(unittest.TestCase):
    """Pages serves /404.html for any missing path, at whatever depth was asked for."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = temp_dir(cls)
        cls.out = cls.tmp / "site"
        make_fixture(cls.tmp / "data")
        build_site(cls.tmp / "data", cls.out)
        cls.html = (cls.out / "404.html").read_text(encoding="utf-8")

    def test_no_lede_restating_the_heading(self):
        # "Page not found" already says there is no page here (owner, 2026-12-05).
        self.assertNotIn('class="lede"', self.html)

    def test_every_internal_link_is_root_absolute(self):
        # A relative link would resolve against the broken URL and 404 in turn.
        links = re.findall(r'(?:href|src)="([^"]*)"', self.html)
        internal = [u for u in links if not re.match(r"(https?:|webcal:)", u)]
        self.assertTrue(internal)
        for url in internal:
            self.assertTrue(url.startswith("/") and not url.startswith("//"), url)

    def test_links_every_event_page(self):
        slugs = sorted(p.name for p in (self.out / "events").iterdir() if p.is_dir())
        self.assertTrue(slugs)
        for slug in slugs:
            self.assertIn(f'href="/events/{slug}/"', self.html)

    def test_is_kept_out_of_search_results(self):
        self.assertIn('<meta name="robots" content="noindex">', self.html)
        self.assertNotIn('rel="canonical"', self.html)
        self.assertNotIn("application/ld+json", self.html)
        self.assertNotIn("404", (self.out / "sitemap.xml").read_text(encoding="utf-8"))

    def test_records_a_fathom_event(self):
        # Fathom event names cannot be renamed once created: a new name starts a new count.
        self.assertIn("fathom.trackEvent('404 page shown')", self.html)
        self.assertIn("if (window.fathom)", self.html)


class DeployWorkflowTests(unittest.TestCase):
    """The build writes site/.well-known/; the workflow has to carry it as far as Pages."""

    def test_the_artifact_step_keeps_dot_directories(self):
        workflow = yaml.safe_load((ROOT / ".github/workflows/build.yml").read_text(encoding="utf-8"))
        steps = workflow["jobs"]["build"]["steps"]
        step, = [s for s in steps if "upload-pages-artifact" in s.get("uses", "")]
        self.assertIs(step["with"].get("include-hidden-files"), True,
                      "v4 and v5 of the action exclude every dot-path unless told otherwise, "
                      "which drops site/.well-known/ and 404s the agent catalogs")


class ForecastCreditTests(unittest.TestCase):
    """Spec 6.7: Open-Meteo's licence asks for credit; it sits in the footer of every page (owner, 2026-12-07)."""

    def credit(self, page):
        footer = re.search(r'(?s)<footer class="site-footer">(.*?)</footer>', page.read_text(encoding="utf-8")).group(1)
        return re.search(r'<p class="forecast-credit">(.*?)</p>', footer).group(1)

    def test_every_page_credits_open_meteo_in_its_footer(self):
        site = real_site()
        pages = list(site.rglob("*.html"))
        self.assertGreater(len(pages), 50)
        for page in pages:
            self.assertIn('href="https://open-meteo.com/"', self.credit(page), page)

    def test_the_wording_in_each_language(self):
        # real_site() strips Fathom attributes; FathomEventTests pins the link's event.
        site = real_site()
        self.assertEqual(self.credit(site / "index.html"),
                         'Weather forecasts by <a href="https://open-meteo.com/">Open-Meteo.com</a>')
        self.assertEqual(self.credit(site / "ja" / "index.html"),
                         '天気予報：<a href="https://open-meteo.com/" lang="en">Open-Meteo.com</a>')


class ForecastWorkflowTests(unittest.TestCase):
    """Spec 6.7: a daily run carries a fresh forecast, and a failed fetch deploys anyway but goes red."""

    @classmethod
    def setUpClass(cls):
        cls.workflow = yaml.safe_load((ROOT / ".github/workflows/build.yml").read_text(encoding="utf-8"))
        cls.steps = cls.workflow["jobs"]["build"]["steps"]

    def test_runs_daily_the_evening_before_in_japan(self):
        # PyYAML reads the bare key "on" as True.
        triggers = self.workflow.get("on", self.workflow.get(True))
        self.assertEqual(triggers["schedule"], [{"cron": "17 8 * * *"}])
        self.assertIn("push", triggers)

    def test_the_fetch_runs_after_the_build_and_cannot_block_the_deploy(self):
        runs = [s.get("run", "") + s.get("uses", "") for s in self.steps]
        step, = [s for s in self.steps if s.get("id") == "forecast"]
        self.assertEqual(step["run"], "python scripts/forecast.py site")
        self.assertIs(step.get("continue-on-error"), True)
        position = self.steps.index(step)
        self.assertLess(runs.index("python scripts/build.py"), position)
        self.assertLess(position, [i for i, r in enumerate(runs) if "upload-pages-artifact" in r][0])

    def test_a_failed_fetch_turns_the_run_red_after_the_deploy(self):
        self.assertEqual(self.workflow["jobs"]["build"]["outputs"]["forecast"], "${{ steps.forecast.outcome }}")
        job = self.workflow["jobs"]["forecast-failed"]
        self.assertEqual(job["needs"], ["build", "deploy"])
        self.assertEqual(job["if"], "needs.build.outputs.forecast == 'failure'")
        self.assertIn("exit 1", job["steps"][-1]["run"])


class AboutPageTests(unittest.TestCase):
    """Where the facts come from, what the site is not, and where to report a mistake."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = temp_dir(cls)
        cls.out = cls.tmp / "site"
        make_fixture(cls.tmp / "data")
        build_site(cls.tmp / "data", cls.out)
        cls.html = (cls.out / "about/index.html").read_text(encoding="utf-8")


    def test_has_one_heading_and_a_brand_suffixed_title(self):
        self.assertEqual(self.html.count("<h1>"), 1)
        self.assertIn("<title>About | Classic Motoring Japan</title>", self.html)

    def test_says_the_site_is_not_the_official_channel(self):
        # Wording is left free; the one claim a visitor must not miss is pinned.
        self.assertIn("Not affiliated with any event or organiser.", self.html)

    def test_does_not_claim_every_source_is_the_organisers_own(self):
        self.assertNotIn("organiser's own site, flyer or announcement.", self.html)
        self.assertIn("a listing or report of it", self.html)

    def test_says_where_to_report_an_error(self):
        self.assertIn('href="https://github.com/tagawa/ClassicMotoringJapan/issues"', self.html)

    def test_links_to_the_sites_own_youtube_channel(self):
        self.assertIn('href="https://www.youtube.com/@ClassicMotoringJapan"', self.html)

    def test_every_page_links_to_it(self):
        pages = [p for p in self.out.rglob("*.html") if p.name != "404.html"]
        self.assertGreater(len(pages), 4)
        for p in pages:
            rel = p.relative_to(self.out).as_posix()
            hrefs = re.findall(r'href="([^"]*about/)"', p.read_text(encoding="utf-8"))
            self.assertIn(f"{settings.SITE_URL}/about/",
                          [urljoin(f"{settings.SITE_URL}/{rel}", h) for h in hrefs], rel)

    def test_the_404_page_links_to_it_from_the_root(self):
        self.assertIn('href="/about/"', (self.out / "404.html").read_text(encoding="utf-8"))

    def test_is_listed_in_the_sitemap_and_llms_txt(self):
        self.assertIn(f"<loc>{settings.SITE_URL}/about/</loc>", (self.out / "sitemap.xml").read_text(encoding="utf-8"))
        self.assertIn(f"({settings.SITE_URL}/about/)", (self.out / "llms.txt").read_text(encoding="utf-8"))


class SiteCopyTests(unittest.TestCase):
    """Fixed wording that states facts, not advice, and keeps visitors' pages free of machine furniture."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = temp_dir(cls)
        cls.out = cls.tmp / "site"
        make_fixture(cls.tmp / "data")
        write_instance(cls.tmp / "data", "hill-climb", "2027-spring",
                       instance_yaml("hill-climb", 2027, "2027-04-11", "2027-04-11", status="tentative",
                                     extra=CARS))
        build_site(cls.tmp / "data", cls.out)


    def html(self, rel: str) -> str:
        return (self.out / rel).read_text(encoding="utf-8")

    def test_a_tentative_edition_says_so_without_advising(self):
        html = self.html("events/hill-climb/2027-spring/index.html")
        self.assertIn('<a href="https://example.com/hill-climb/2027/">example.com</a> '
                      "does not confirm these dates yet.", html)
        self.assertNotIn("booking", html)

    def test_the_lede_stands_alone_as_a_description(self):
        # It is also the search snippet, the share text and the llms.txt summary, where no
        # heading sits above it to say what the site covers.
        for phrase in ("Classic car events", "Japan"):
            self.assertIn(phrase, settings.SITE_LEDE)

    def test_the_about_page_says_both_japanese_and_imported_cars(self):
        # "Classic" alone does not tell an imported-car reader the site covers their cars.
        self.assertIn("Japanese and imported", self.html("about/index.html"))

    def test_the_about_page_does_not_list_the_language_model_index(self):
        # What a visitor reads: every page's head links it, for agents.
        self.assertNotIn("llms.txt", self.html("about/index.html").split("<main>", 1)[1])

    def test_google_calendar_steps_are_folded_away(self):
        self.assertRegex(self.html("index.html"),
                         r"(?s)<details[^>]*>\s*<summary>Google Calendar</summary>.*Other calendars.*</details>")

    def test_the_404_page_does_not_guess_why(self):
        self.assertNotIn("typo", self.html("404.html"))


FILM_VIDEOS = (
    "videos:\n"
    "  - youtube_id: t3UUnZ7g5P0\n"
    "    label_en: Day 1\n"
)


class FathomEventTests(unittest.TestCase):
    """Fathom counts only what the page reports, and an event's name can never be changed:
    a renamed one starts a new count. So the names are pinned here, and each sits on the
    element whose use it counts."""

    # The opening tag each name sits on. A name sent from a script instead maps to None.
    ELEMENTS = {
        "Calendar file downloaded: Event": r'<a href=\"[^\"]+\.ics\"',
        "Google Calendar form opened: Event": r'<a href=\"https://calendar\.google\.com/',
        "Calendar file downloaded: Edition": r'<a href=\"[^\"]+\.ics\"',
        "Google Calendar form opened: Edition": r'<a href=\"https://calendar\.google\.com/',
        "Calendar feed subscribe clicked": r'<a href=\"webcal://',
        "Google Calendar feed help opened": r"<details data-fathom=",
        "Entry list opened": r'<details class=\"all-cars\"',
        "Entry list opened: Make page": r'<details class=\"all-cars\"',
        "Source opened: Event": r'<a href=\"https://example\.com/',
        "Source opened: Edition": r'<a href=\"https://example\.com/',
        "Source opened: Edition not confirmed": r'<a href=\"https://example\.com/',
        "Source opened: Museum": r'<a href=\"https://www\.museum-hall\.example\.jp/',
        "Map opened: Event": r'<a class=\"map\" href=\"https://maps\.apple\.com/',
        "Map opened: Edition": r'<a class=\"map\" href=\"https://maps\.apple\.com/',
        "Map opened: Museum": r'<a class=\"map\" href=\"https://maps\.apple\.com/',
        "Make link used: Edition car table": r'<a href=\"(\.\./)+cars/[a-z-]+/\"',
        "Make link used: Edition make chart": r'<a href=\"(\.\./)+cars/[a-z-]+/\"',
        "Make link used: Edition car photos": r'<a href=\"(\.\./)+cars/[a-z-]+/\"',
        "Museum link used: Event": r'<a href=\"(\.\./)+museums/#museum-hall\"',
        "Museum link used: Make page": r'<a href=\"(\.\./)+museums/#museum-hall\"',
        "Header link used: Events": r'<a class=\"site-nav\" data-fathom=\"[^\"]+\" href=\"[./]*\"',
        "Header link used: Cars": r'<a class=\"site-nav\" data-fathom=\"[^\"]+\" href=\"[./]*cars/\"',
        "Header link used: Museums": r'<a class=\"site-nav\" data-fathom=\"[^\"]+\" href=\"[./]*museums/\"',
        "Language switched": r'<a class=\"language\"',
        "Past events shown": r"<details data-fathom=",
        "YouTube channel opened: Footer": r'<a href=\"https://www\.youtube\.com/',
        "Error report opened: Footer": r'<a href=\"https://github\.com/',
        "YouTube channel opened: About": r'<a href=\"https://www\.youtube\.com/',
        "Error report opened: About": r'<a href=\"https://github\.com/',
        "Video opened on YouTube": r'<a href=\"https://www\.youtube\.com/watch',
        "Course map opened": r'<a href=\"https://example\.com/course\.pdf\"',
        "Later event link used: Ended band": r'<a href=\"(\.\./)+events/[a-z-]+/([0-9a-z-]+/)?\"',
        "Section link used": r'<a href=\"#(videos|cars|route|course)\"',
        "Month link used": r'<a href=\"#m-\d{4}-\d{2}\"',
        "Past events link used": r'<a href=\"#past-h\"',
        "Video opened on YouTube: Event": r'<a href=\"https://www\.youtube\.com/watch',
        "Video played": None,
        "Video played: Event": None,
        "404 page shown": None,
        "Forecast source opened: Footer": r'<a href=\"https://open-meteo\.com/\"',
    }
    # Car photos need a make-page photo, which this fixture lacks; test_photos.py checks that link.
    NOT_IN_FIXTURE = {"Make link used: Edition car photos"}
    NAMES = set(ELEMENTS)

    @classmethod
    def setUpClass(cls):
        cls.tmp = temp_dir(cls)
        data = cls.tmp / "data"
        make_fixture(data)
        # make_fixture has no videos, and no tentative edition with a page of its own.
        write_event(data, "film-meet", name_en="Film Meet")
        write_instance(data, "film-meet", 2025,
                       instance_yaml("film-meet", 2025, "2025-10-18", "2025-10-18", extra=FILM_VIDEOS))
        write_instance(data, "film-meet", 2027,
                       instance_yaml("film-meet", 2027, "2027-10-17", "2027-10-17", status="tentative",
                                     extra=CARS))
        cls.write_museum(data)
        # Nissan's group gets a make page (helpers.NISSAN_LISTS), and a course map links the organiser's PDF.
        write_site(data, NISSAN_LISTS)
        write_event(data, "time-trial", name_en="Time Trial")
        write_instance(data, "time-trial", 2026, instance_yaml(
            "time-trial", 2026, "2026-11-08", "2026-11-08",
            extra="course:\n  map_url: https://example.com/course.pdf\n  line:\n"
                  "    - [300.0, 700.0]\n    - [300.0, 700.0]\n    - [300.0, 200.0]\n    - [300.0, 200.0]\n"))
        out = cls.tmp / "site"
        build.build(data, out)
        cls.pages = {str(p.relative_to(out)): p.read_text(encoding="utf-8") for p in out.rglob("*.html")}

    @staticmethod
    def write_museum(data):
        (data / "museums.yml").write_text(
            "- slug: museum-hall\n  name_en: Museum Hall\n  official_url: https://www.museum-hall.example.jp/\n"
            "  prefecture: Aichi\n  street_address: 1-1 Test, Testville (愛知県テスト1-1)\n"
            "  visiting_en: Plain text.\n  admission_en: Plain text.\n  summary_en: Plain text.\n"
            "  lat: 35.1700\n  lon: 137.0600\n  events: [autumn-rally]\n  makes: [Nissan]\n"
            "  last_verified: 2026-12-01\n", encoding="utf-8")

    def counted(self, html: str) -> list[tuple[str, str]]:
        """Each counted element's opening tag, with the event it reports."""
        return [(tag, name) for tag, name in re.findall(r'(<(?:a|details)\b[^>]*data-fathom="([^"]+)"[^>]*>)', html)]

    def sent(self, html: str) -> set[str]:
        """Names a page's own script sends by name rather than reading them from an element."""
        return {name for _, name in re.findall(r'trackEvent\((["\'])([^"\']+)\1\)', html)}

    def test_no_name_but_the_pinned_ones_is_reported(self):
        found = {name for html in self.pages.values() for _, name in self.counted(html)}
        found |= {name for html in self.pages.values() for name in self.sent(html)}
        self.assertEqual(found, self.NAMES - self.NOT_IN_FIXTURE)

    def test_each_name_is_on_the_element_it_counts(self):
        for rel, html in self.pages.items():
            for tag, name in self.counted(html):
                self.assertIsNotNone(self.ELEMENTS[name], f"{rel}: {name} is sent by a script, not an element")
                self.assertRegex(tag, self.ELEMENTS[name], f"{rel}: {name}")
        footer_and_header = {"Calendar feed subscribe clicked", "Google Calendar feed help opened", "Language switched",
                             "Error report opened: Footer", "YouTube channel opened: Footer", "Header link used: Cars",
                             "Header link used: Museums", "Header link used: Events", "Forecast source opened: Footer"}
        self.assertEqual({name for _, name in self.counted(self.pages["events/autumn-rally/2026/index.html"])},
                         footer_and_header | {"Calendar file downloaded: Edition", "Google Calendar form opened: Edition",
                                              "Entry list opened", "Make link used: Edition car table",
                                              "Map opened: Edition", "Section link used", "Source opened: Edition"})
        self.assertEqual({name for _, name in self.counted(self.pages["events/autumn-rally/index.html"])},
                         footer_and_header | {"Calendar file downloaded: Event", "Google Calendar form opened: Event",
                                              "Map opened: Event",
                                              "Museum link used: Event", "Source opened: Event"})
        self.assertIn("Month link used", {n for _, n in self.counted(self.pages["index.html"])})

    def test_new_events_sit_on_english_and_japanese_pages_alike(self):
        for home in ("", "ja/"):
            edition = self.counted(self.pages[f"{home}events/autumn-rally/2026/index.html"])
            self.assertEqual([tag for tag, name in edition if name == "Entry list opened"],
                             ['<details class="all-cars" data-fathom="Entry list opened">'], home)
            self.assertIn("Video played", self.sent(self.pages[f"{home}events/film-meet/2025/index.html"]), home)

    def test_each_source_link_has_its_own_name(self):
        def sources(rel):
            return [(tag, name) for tag, name in self.counted(self.pages[rel]) if name.startswith("Source opened")]
        for home in ("", "ja/"):
            self.assertEqual(sources(f"{home}events/autumn-rally/index.html"), [
                ('<a href="https://example.com/autumn-rally/" data-fathom="Source opened: Event">', "Source opened: Event")],
                home)
            self.assertEqual(sources(f"{home}events/autumn-rally/2026/index.html"), [
                ('<a href="https://example.com/autumn-rally/2026/" data-fathom="Source opened: Edition">',
                 "Source opened: Edition")], home)
            # A tentative edition's note links the same source as its "Last verified" row.
            self.assertEqual([name for _, name in sources(f"{home}events/film-meet/2027/index.html")],
                             ["Source opened: Edition not confirmed", "Source opened: Edition"], home)

    def test_each_place_name_is_on_its_own_pages_alone(self):
        # The part after the colon says where the click happened, so it must match the page.
        where = {"Event": r"events/[^/]+/index\.html", "Museum": r"museums/index\.html",
                 "Edition": r"events/[^/]+/\d{4}[^/]*/index\.html", "Make page": r"cars/[^/]+/index\.html",
                 "About": r"about/index\.html"}
        seen = set()
        for rel, html in self.pages.items():
            for _, name in self.counted(html):
                place = name.partition(": ")[2]
                key = place if place in where else place.split(" ")[0]
                if key in where:
                    seen.add(name)
                    self.assertRegex(rel.removeprefix("ja/"), f"^{where[key]}$", name)
        self.assertEqual(len(seen), 19)

    def test_museums_source_links_report_their_own_name(self):
        for home in ("", "ja/"):
            museums = self.counted(self.pages[f"{home}museums/index.html"])
            self.assertEqual([tag for tag, name in museums if name.startswith("Source opened")],
                             ['<a href="https://www.museum-hall.example.jp/" data-fathom="Source opened: Museum">'], home)

    def test_the_make_pages_fold_reports_its_own_name(self):
        for home in ("", "ja/"):
            fold = [tag for tag, name in self.counted(self.pages[f"{home}cars/nissan/index.html"])
                    if tag.startswith('<details class="all-cars"')]
            self.assertEqual(fold, ['<details class="all-cars" data-fathom="Entry list opened: Make page">'], home)

    def test_video_played_is_sent_only_from_pages_with_an_embed(self):
        for rel, html in self.pages.items():
            # A main event page and an edition page each report under their own name.
            name = ("Video played: Event" if re.fullmatch(r"(ja/)?events/[^/]+/index\.html", rel) else "Video played")
            self.assertEqual({n for n in self.sent(html) if n.startswith("Video played")},
                             {name} if 'class="video-frame"' in html else set(), rel)
        for home in ("", "ja/"):
            self.assertIn("Video played: Event", self.sent(self.pages[f"{home}events/film-meet/index.html"]), home)
        self.assertIn('if (window.fathom) window.fathom.trackEvent("Video played")',
                      self.pages["events/film-meet/2025/index.html"])

    def test_the_footer_counts_on_every_page(self):
        for rel, html in self.pages.items():
            names = {name for _, name in self.counted(html)}
            self.assertIn("Calendar feed subscribe clicked", names, rel)
            self.assertIn("Google Calendar feed help opened", names, rel)

    def test_every_page_reports_them_and_survives_fathom_being_blocked(self):
        for rel, html in self.pages.items():
            self.assertIn('querySelectorAll("[data-fathom]")', html, rel)
            self.assertIn("if (window.fathom) window.fathom.trackEvent(", html, rel)

    def test_the_help_counts_when_opened_not_when_closed(self):
        script = self.pages["index.html"]
        self.assertIn('addEventListener("toggle", function (e) { if (e.target.open) report(e.target); })', script)


class SiteFooterLinkTests(unittest.TestCase):
    """The channel and the way to report an error, on every page and not only on About."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = temp_dir(cls)
        make_fixture(cls.tmp / "data")
        out = cls.tmp / "site"
        build_site(cls.tmp / "data", out)
        cls.pages = {str(p.relative_to(out)): p.read_text(encoding="utf-8") for p in out.rglob("*.html")}


    def test_every_footer_links_the_channel_the_issues_and_about(self):
        for rel, html in self.pages.items():
            footer = html[html.index('<footer class="site-footer"'):]
            links = re.search(r'(?s)<p class="site-links">(.*?)</p>', footer)
            self.assertIsNotNone(links, rel)
            texts = [re.sub(r"<[^>]+>", "", text) for _, text in re.findall(r'<a href="([^"]+)"[^>]*>(.*?)</a>', links.group(1))]
            expected = (["YouTubeチャンネル", "誤りをGitHubで報告", "このサイトについて（英語）"] if rel.startswith("ja/")
                        else ["YouTube channel", "Report an error on GitHub", "About this site"])
            self.assertEqual(texts, expected, rel)
            self.assertIn(f'<a href="{settings.YOUTUBE_CHANNEL_URL}">', links.group(1))
            self.assertIn(f'<a href="{settings.ISSUES_URL}">', links.group(1))


class OutputFolderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = temp_dir(self)
        self.data = self.tmp / "data"
        write_event(self.data, "meet")


    def test_refuses_to_delete_a_folder_that_is_not_a_build(self):
        precious = self.tmp / "precious"
        precious.mkdir()
        (precious / "notes.txt").write_text("keep me", encoding="utf-8")
        with self.assertRaises(validate.BuildError):
            build_site(self.data, precious)
        self.assertEqual((precious / "notes.txt").read_text(encoding="utf-8"), "keep me")

    def test_rebuilds_over_a_build_that_used_an_older_feed_name(self):
        out = self.tmp / "site"
        out.mkdir()
        (out / "index.html").write_text("old", encoding="utf-8")
        (out / "events.ics").write_text("old", encoding="utf-8")
        build_site(self.data, out)
        self.assertFalse((out / "events.ics").exists())

    def test_rebuilds_over_what_a_failed_build_left(self):
        # 2026-12-22: a word with no Japanese form stopped a build partway, and the next one refused to run.
        data, out = self.data, self.tmp / "site"
        write_instance(data, "meet", "2026-winter", instance_yaml("meet", 2026, "2026-12-06", "2026-12-06", extra=CARS))
        with self.assertRaises(validate.BuildError):
            build_site(data, out)
        self.assertTrue(any(out.iterdir()), "the build failed before writing anything, so this tests nothing")
        (data / "events" / "meet" / "2026-winter.yml").rename(data / "events" / "meet" / "2026-autumn.yml")
        build_site(data, out)
        self.assertTrue((out / "index.html").is_file())
        self.assertFalse((out / ".building").exists(), "the marker would be published")

    def test_rebuilds_over_a_previous_build(self):
        out = self.tmp / "site"
        build_site(self.data, out)
        (out / "stale.html").write_text("old", encoding="utf-8")
        build_site(self.data, out)
        self.assertFalse((out / "stale.html").exists())


if __name__ == "__main__":
    unittest.main()
