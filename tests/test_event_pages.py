"""Event and edition pages: entry lists, videos, fees, notes and page sections."""

import json
import re
import shutil
import unittest
from html.parser import HTMLParser

from helpers import (build_site, CARS, cars_yaml, display_cars_yaml, instance_yaml, jsonld_blocks, make_fixture, ROOT,
                     real_site, ROUTE, ROUTE_ONE_DAY, temp_dir, unfold, write_event, write_instance)
import build  # noqa: E402
import settings  # noqa: E402
import validate  # noqa: E402


class VerifiedPlacementTests(unittest.TestCase):
    """The check date and its source sit with the facts they vouch for, not under the lists."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = temp_dir(cls)
        cls.out = cls.tmp / "site"
        make_fixture(cls.tmp / "data")
        build_site(cls.tmp / "data", cls.out)
        cls.edition = (cls.out / "events/autumn-rally/2026/index.html").read_text(encoding="utf-8")
        cls.event = (cls.out / "events/autumn-rally/index.html").read_text(encoding="utf-8")


    def facts(self, html: str) -> str:
        return re.search(r'(?s)<dl class="facts">.*?</dl>', html).group(0)

    def test_an_edition_page_gives_the_date_and_links_the_source_among_its_facts(self):
        # Named by its domain: a source is often a listing, a blog or a video, not the organiser.
        self.assertRegex(self.facts(self.edition),
                         r'<dt>Last verified</dt>\s*<dd>2026-09-20, against '
                         r'<a href="https://example.com/autumn-rally/2026/">example.com</a></dd>')

    def test_on_an_edition_page_it_comes_before_the_entry_list_and_route(self):
        self.assertLess(self.edition.index("Last verified"), self.edition.index("<h2"))

    def test_an_event_page_gives_the_date_beside_the_source(self):
        # The date is the latest check of the event or any edition, so it names no one source.
        self.assertRegex(self.facts(self.event),
                         r'<dt>Source</dt>\s*<dd><a href="https://example.com/autumn-rally/">example.com</a> '
                         r'\(Japanese\)</dd>\s*<dt>Last verified</dt>\s*<dd>2026-09-20</dd>')

    def test_no_page_calls_a_source_the_organisers(self):
        # official_url and source_url are often a tourism listing, a blog post or a video.
        for path in self.out.rglob("*"):
            if path.suffix in (".html", ".json", ".txt"):
                text = path.read_text(encoding="utf-8")
                for claim in ("organiser's announcement", "official site", "organiser's page"):
                    self.assertNotIn(claim, text.lower(), path)

    def page(self, event_extra="", url="https://example.com/meet/", status="confirmed") -> tuple[str, str]:
        tmp = temp_dir(self)
        write_event(tmp / "data", "meet", extra=event_extra)
        text = instance_yaml("meet", 2026, "2026-10-18", "2026-10-18", status=status, extra=CARS)
        write_instance(tmp / "data", "meet", 2026, text.replace("https://example.com/meet/2026/", url))
        build_site(tmp / "data", tmp / "site")
        return ((tmp / "site/events/meet/index.html").read_text(encoding="utf-8"),
                (tmp / "site/events/meet/2026/index.html").read_text(encoding="utf-8"))

    def test_the_organiser_is_plain_text_not_the_source_link(self):
        event, _ = self.page("organizer: Test Club\n")
        self.assertRegex(self.facts(event), r'<dt>Organiser</dt>\s*<dd>Test Club</dd>\s*<dt>Source</dt>')
        self.assertNotIn(">Test Club</a>", event)

    def test_no_organiser_row_without_an_organiser(self):
        event, _ = self.page()
        self.assertNotIn("<dt>Organiser</dt>", event)

    def test_the_domain_drops_www(self):
        _, edition = self.page(url="https://www.listing.example.org/events/123")
        self.assertIn('against <a href="https://www.listing.example.org/events/123">listing.example.org</a>', edition)

    def test_a_tentative_edition_names_its_source_by_domain(self):
        _, edition = self.page(url="https://listing.example.org/1", status="tentative")
        self.assertIn('<p class="note"><a href="https://listing.example.org/1">listing.example.org</a> '
                      'does not confirm these dates yet.</p>', edition)

    def test_the_footer_no_longer_repeats_it(self):
        for html in (self.edition, self.event):
            self.assertNotIn("Last verified", html[html.index('<footer class="site-footer">'):])


class EntryListProvisionalTests(unittest.TestCase):
    """An entry list published before the event only warns while we have not re-checked."""

    def setUp(self):
        self.tmp = temp_dir(self)
        self.data = self.tmp / "data"
        write_event(self.data, "meet")


    def edition_page(self, verified: str) -> str:
        write_instance(self.data, "meet", 2026,
                       instance_yaml("meet", 2026, "2026-10-18", "2026-10-18",
                                     extra=CARS, verified=verified))
        out = self.tmp / "site"
        shutil.rmtree(out, ignore_errors=True)
        build_site(self.data, out)
        return (out / "events/meet/2026/index.html").read_text(encoding="utf-8")

    def test_list_is_provisional_while_the_event_is_still_ahead_of_our_last_check(self):
        html = self.edition_page("2026-09-20")
        self.assertIn("<p>As of 2026-09-15.", html)
        self.assertIn("cars may withdraw or change", html)

    def test_list_is_still_provisional_when_we_only_checked_on_the_closing_day(self):
        # Cars can withdraw during the event, so a same-day check does not settle the list.
        self.assertIn("cars may withdraw or change", self.edition_page("2026-10-18"))

    def test_list_is_settled_once_we_have_checked_after_the_event_ended(self):
        html = self.edition_page("2026-10-19")
        self.assertIn("<p>As of 2026-09-15.", html)
        self.assertNotIn("cars may withdraw or change", html)


VIDEOS = (
    "videos:\n"
    "  - youtube_id: t3UUnZ7g5P0\n"
    "    label_en: Day 1\n"
    "  - youtube_id: fIJCC_4IcE0\n"
    "    label_en: Day 2\n"
)


class VideoTests(unittest.TestCase):
    """A past edition embeds its videos; later editions link back to the latest of them."""

    def setUp(self):
        self.tmp = temp_dir(self)
        self.data = self.tmp / "data"
        write_event(self.data, "meet")
        write_instance(self.data, "meet", 2024, instance_yaml("meet", 2024, "2024-10-18", "2024-10-18",
                                                              extra=VIDEOS.replace("t3UUnZ7g5P0", "AAAAAAAAAAA")))
        write_instance(self.data, "meet", 2025, instance_yaml("meet", 2025, "2025-10-18", "2025-10-18",
                                                              extra=VIDEOS))
        write_instance(self.data, "meet", 2026, instance_yaml("meet", 2026, "2026-10-18", "2026-10-19",
                                                              extra=ROUTE))


    def page(self, stem) -> str:
        build_site(self.data, self.tmp / "site")
        return (self.tmp / f"site/events/meet/{stem}/index.html").read_text(encoding="utf-8")

    def test_videos_alone_earn_the_edition_its_own_page(self):
        self.assertIn("<h1>Test Event 2025</h1>", self.page(2025))

    def test_every_embed_uses_the_no_cookie_domain(self):
        srcs = re.findall(r'<iframe[^>]*\ssrc="([^"]+)"', self.page(2025))
        self.assertEqual(srcs, ["https://www.youtube-nocookie.com/embed/t3UUnZ7g5P0",
                                "https://www.youtube-nocookie.com/embed/fIJCC_4IcE0"])

    def test_every_embed_is_titled_and_lazy(self):
        frames = re.findall(r"<iframe[^>]*>", self.page(2025))
        self.assertEqual(len(frames), 2)
        self.assertIn('title="Test Event 2025, Day 1"', frames[0])
        for frame in frames:
            self.assertIn('loading="lazy"', frame)

    def test_each_video_links_to_youtube_by_its_label_alone(self):
        html = self.page(2025)
        self.assertIn('<a href="https://www.youtube.com/watch?v=fIJCC_4IcE0">Day 2</a>', html)
        self.assertNotIn("on YouTube", html)

    def test_a_later_edition_links_to_the_latest_earlier_videos(self):
        link = re.search(r'<a href="../../../events/meet/2025/#videos">(.*?)</a>', self.page(2026)).group(1)
        self.assertTrue(link.endswith("</svg>Videos of the 2025 event"), link)

    def test_the_videos_link_is_drawn_with_a_play_glyph_like_the_map_pin(self):
        link = re.search(r'<a href="[^"]*#videos">(.*?)</a>', self.page(2026)).group(1)
        svg = link[link.index("<svg"):link.index("</svg>")]
        for attr in ('class="icon"', 'aria-hidden="true"', 'focusable="false"',
                     'width="16"', 'height="16"', 'currentColor'):
            self.assertIn(attr, svg)
        self.assertNotIn("#", svg, "a baked-in colour would ignore dark mode")

    def test_an_edition_with_videos_links_to_the_one_before(self):
        self.assertIn("Videos of the 2024 event", self.page(2025))
        self.assertNotIn("Videos of the", self.page(2024))

    def test_an_edition_without_videos_embeds_the_first_earlier_one(self):
        srcs = re.findall(r'<iframe[^>]*\ssrc="([^"]+)"', self.page(2026))
        self.assertEqual(srcs, ["https://www.youtube-nocookie.com/embed/t3UUnZ7g5P0"])

    def test_the_borrowed_video_comes_last_under_a_heading_naming_its_edition(self):
        html = self.page(2026)
        heading = html.index(">From the 2025 event</h2>")
        self.assertGreater(heading, html.index('<h2 id="route">Route</h2>'))
        self.assertGreater(html.index("<iframe"), heading)

    def test_the_borrowed_video_is_titled_lazy_and_linked_like_an_own_one(self):
        html = self.page(2026)
        frame = re.search(r"<iframe[^>]*>", html).group(0)
        self.assertIn('title="Test Event 2025, Day 1"', frame)
        self.assertIn('loading="lazy"', frame)
        self.assertIn('<a href="https://www.youtube.com/watch?v=t3UUnZ7g5P0">Day 1</a>', html)

    def test_an_edition_with_its_own_videos_borrows_none(self):
        html = self.page(2025)
        self.assertNotIn("From the", html)
        self.assertNotIn("AAAAAAAAAAA", html)

    def test_the_borrowed_video_is_not_a_section_of_the_edition(self):
        html = self.page(2026)
        self.assertNotIn('id="videos"', html)
        title = re.search(r"<title>(.*?)</title>", html).group(1)
        self.assertNotIn("video", title.lower())
        event_page = (self.tmp / "site/events/meet/index.html").read_text(encoding="utf-8")
        self.assertIn('href="../../events/meet/2026/">Route</a>', event_page)

    def test_a_borrowed_video_alone_does_not_earn_an_edition_page(self):
        write_instance(self.data, "meet", 2027, instance_yaml("meet", 2027, "2027-10-18", "2027-10-18"))
        build_site(self.data, self.tmp / "site")
        self.assertFalse((self.tmp / "site/events/meet/2027").exists())

    def test_a_twice_yearly_event_names_the_season_as_well_as_the_year(self):
        write_instance(self.data, "meet", "2026-spring", instance_yaml(
            "meet", 2026, "2026-04-18", "2026-04-18", extra=VIDEOS))
        write_instance(self.data, "meet", "2026-autumn", instance_yaml(
            "meet", 2026, "2026-10-18", "2026-10-19", extra=ROUTE))
        (self.data / "events/meet/2026.yml").unlink()
        html = self.page("2026-autumn")
        self.assertIn("Videos of the Spring 2026 event", html)
        self.assertIn(">From the Spring 2026 event</h2>", html)

    def test_the_event_page_names_videos_among_the_edition_contents(self):
        build_site(self.data, self.tmp / "site")
        html = (self.tmp / "site/events/meet/index.html").read_text(encoding="utf-8")
        self.assertIn('href="../../events/meet/2025/">Videos</a>', html)

    def test_the_json_feed_carries_the_videos(self):
        build_site(self.data, self.tmp / "site")
        feed = json.loads((self.tmp / "site/api/events.json").read_text(encoding="utf-8"))
        by_year = {e["year"]: e for e in feed["events"]}
        self.assertEqual(by_year[2025]["videos"][1], {"youtube_id": "fIJCC_4IcE0", "label_en": "Day 2"})
        self.assertNotIn("videos", by_year[2026])

    def test_a_full_url_in_place_of_the_id_is_rejected(self):
        write_instance(self.data, "meet", 2025, instance_yaml(
            "meet", 2025, "2025-10-18", "2025-10-18",
            extra=VIDEOS.replace("t3UUnZ7g5P0", "https://www.youtube.com/watch?v=t3UUnZ7g5P0")))
        with self.assertRaises(validate.ValidationError) as ctx:
            build_site(self.data, self.tmp / "site")
        self.assertIn("videos item 1: youtube_id", str(ctx.exception))

    def test_a_video_without_a_label_is_rejected(self):
        write_instance(self.data, "meet", 2025, instance_yaml(
            "meet", 2025, "2025-10-18", "2025-10-18", extra=VIDEOS.replace("    label_en: Day 1\n", "")))
        with self.assertRaises(validate.ValidationError) as ctx:
            build_site(self.data, self.tmp / "site")
        self.assertIn("videos item 1: missing required field 'label_en'", str(ctx.exception))


GUIDE = ("videos:\n  - youtube_id: GGGGGGGGGGG\n    label_en: Parking guide\n    guide: true\n")
FILM = "  - youtube_id: FFFFFFFFFFF\n    label_en: Film\n"


class EventPageVideoTests(unittest.TestCase):
    """The main event page ends with one video of the latest edition filmed, never a guide (spec 4.5)."""

    def setUp(self):
        self.tmp = temp_dir(self)
        self.data = self.tmp / "data"
        write_event(self.data, "meet")
        self.edition(2024, VIDEOS.replace("t3UUnZ7g5P0", "AAAAAAAAAAA"))
        self.edition(2025, VIDEOS)
        self.edition(2026, ROUTE, end="2026-10-19")

    def edition(self, year, extra, end=None):
        write_instance(self.data, "meet", year, instance_yaml(
            "meet", year, f"{year}-10-18", end or f"{year}-10-18", extra=extra))

    def page(self, rel="events/meet") -> str:
        build_site(self.data, self.tmp / "site")
        return (self.tmp / "site" / rel / "index.html").read_text(encoding="utf-8")

    def embeds(self, html) -> list[str]:
        return re.findall(r'<iframe[^>]*\ssrc="https://www.youtube-nocookie.com/embed/([^"]+)"', html)

    def test_it_shows_the_first_video_of_the_latest_edition_with_any(self):
        html = self.page()
        self.assertEqual(self.embeds(html), ["t3UUnZ7g5P0"])
        self.assertIn(">From the 2025 event</h2>", html)
        self.assertIn('title="Test Event 2025, Day 1"', html)
        self.assertIn('<a href="https://www.youtube.com/watch?v=t3UUnZ7g5P0">Day 1</a>', html)

    def test_it_comes_last_in_the_main_column(self):
        html = self.page()
        self.assertRegex(html, r'(?s)<div class="page-main">.*</dl>\s*<h2>From the 2025 event</h2>\s*'
                               r'<figure class="video">.*?</figure>\s*</div>\s*</div>\s*</main>')

    def test_the_japanese_page_shows_the_same_video(self):
        html = self.page("ja/events/meet")
        self.assertEqual(self.embeds(html), ["t3UUnZ7g5P0"])
        self.assertIn("<h2>2025年の様子</h2>", html)

    def test_an_event_without_videos_shows_none(self):
        for year in (2024, 2025):
            self.edition(year, CARS)
        html = self.page()
        self.assertEqual(self.embeds(html), [])
        self.assertNotIn("From the", html)

    def test_an_edition_with_only_a_guide_is_passed_over(self):
        self.edition(2026, GUIDE)
        self.edition(2027, ROUTE.replace("2026-", "2027-"), end="2027-10-19")
        for rel in ("events/meet", "ja/events/meet", "events/meet/2027", "ja/events/meet/2027"):
            self.assertEqual(self.embeds(self.page(rel)), ["t3UUnZ7g5P0"], rel)
        self.assertIn("Videos of the 2025 event", self.page("events/meet/2027"))

    def test_a_guide_listed_before_footage_is_skipped(self):
        self.edition(2026, GUIDE + FILM)
        self.edition(2027, ROUTE.replace("2026-", "2027-"), end="2027-10-19")
        for rel in ("events/meet", "ja/events/meet", "events/meet/2027", "ja/events/meet/2027"):
            self.assertEqual(self.embeds(self.page(rel)), ["FFFFFFFFFFF"], rel)

    def test_an_event_with_only_a_guide_shows_none(self):
        for year in (2024, 2025):
            self.edition(year, CARS)
        self.edition(2026, GUIDE)
        self.assertEqual(self.embeds(self.page()), [])

    def test_an_editions_own_page_shows_its_guide(self):
        self.edition(2026, GUIDE)
        self.assertEqual(self.embeds(self.page("events/meet/2026")), ["GGGGGGGGGGG"])

    def test_guide_is_true_or_left_out(self):
        for value in ("false", "'true'", "1"):
            self.edition(2026, GUIDE.replace("guide: true", f"guide: {value}"))
            with self.assertRaises(validate.ValidationError, msg=value) as ctx:
                build_site(self.data, self.tmp / "site")
            self.assertIn("videos item 1: guide", str(ctx.exception))


class PastEditionTests(unittest.TestCase):
    """Videos exist only once an edition has run, so they mark the page as a look back."""

    def setUp(self):
        self.tmp = temp_dir(self)
        self.data = self.tmp / "data"
        write_event(self.data, "meet")
        write_instance(self.data, "meet", 2026, instance_yaml("meet", 2026, "2026-10-18", "2026-10-19",
                                                              extra=ROUTE + CARS + VIDEOS))
        write_instance(self.data, "meet", 2027, instance_yaml("meet", 2027, "2027-10-18", "2027-10-19",
                                                              extra=ROUTE.replace("2026-10-1", "2027-10-1")
                                                              + CARS))


    def page(self, stem) -> str:
        build_site(self.data, self.tmp / "site")
        return (self.tmp / f"site/events/meet/{stem}/index.html").read_text(encoding="utf-8")

    def test_an_edition_with_videos_leads_with_them_then_the_cars(self):
        self.assertEqual(re.findall(r"<h2[^>]*>(.*?)</h2>", self.page(2026)), ["Videos", "Entry list", "Route"])

    def test_an_edition_without_videos_keeps_the_route_first(self):
        self.assertEqual(re.findall(r"<h2[^>]*>(.*?)</h2>", self.page(2027)),
                         ["Route", "Entry list", "From the 2026 event"])

    def test_the_title_names_the_sections_in_page_order(self):
        self.assertIn("<title>Test Event 2026: Videos, entry list and route</title>", self.page(2026))

    def nav(self, stem) -> str:
        found = re.search(r'<nav class="edition-steps" aria-label="Other events">(.*?)</nav>', self.page(stem), re.S)
        return re.sub(r"\s+", " ", found.group(1)).strip() if found else ""

    def test_an_edition_links_forward_to_the_next_one_by_its_label(self):
        self.assertIn('<a href="../../../events/meet/2027/">Next event: 2027'
                      '<span aria-hidden="true"> →</span></a>', self.nav(2026))

    def test_an_edition_links_back_to_the_previous_one_by_its_label(self):
        self.assertIn('<a href="../../../events/meet/2026/"><span aria-hidden="true">← </span>'
                      'Previous event: 2026</a>', self.nav(2027))

    def test_both_links_share_one_line_back_first_with_a_bar_screen_readers_skip(self):
        write_instance(self.data, "meet", 2028, instance_yaml("meet", 2028, "2028-10-15", "2028-10-15"))
        nav = self.nav(2027)
        self.assertLess(nav.index("Previous event"), nav.index("Next event"))
        self.assertIn('<span class="bar" aria-hidden="true">|</span>', nav)

    def test_the_latest_edition_says_the_next_is_not_announced(self):
        # Spec v71: it links the event page's dates rather than ending the line.
        nav = self.nav(2027)
        self.assertIn('<a href="../../../events/meet/#dates">Next event: not announced', nav)
        self.assertIn('class="bar"', nav)

    def test_the_earliest_edition_has_no_back_link(self):
        self.assertNotIn("Previous event", self.nav(2026))

    def test_a_lone_edition_has_only_the_not_announced_step(self):
        shutil.rmtree(self.data / "events" / "meet")
        write_instance(self.data, "meet", 2026, instance_yaml("meet", 2026, "2026-10-18", "2026-10-19",
                                                              extra=CARS))
        nav = self.nav(2026)
        self.assertIn("Next event: not announced", nav)
        self.assertNotIn("Previous event", nav)
        self.assertNotIn('class="bar"', nav)

    def test_a_neighbour_without_a_page_links_to_the_event_page(self):
        write_instance(self.data, "meet", 2025, instance_yaml("meet", 2025, "2025-10-19", "2025-10-19"))
        write_instance(self.data, "meet", 2027, instance_yaml("meet", 2027, "2027-10-17", "2027-10-17"))
        nav = self.nav(2026)
        self.assertIn('<a href="../../../events/meet/"><span aria-hidden="true">← </span>Previous event: 2025</a>', nav)
        self.assertIn('<a href="../../../events/meet/">Next event: 2027', nav)

    def test_the_links_carry_their_edition_status(self):
        write_instance(self.data, "meet", 2027, instance_yaml("meet", 2027, "2027-10-17", "2027-10-17",
                                                              status="tentative"))
        self.assertIn("</a> (dates not confirmed)", self.nav(2026))
        write_instance(self.data, "meet", 2027, instance_yaml("meet", 2027, "2027-10-17", "2027-10-17",
                                                              status="cancelled"))
        self.assertIn("</a> (cancelled)", self.nav(2026))
        write_instance(self.data, "meet", 2025, instance_yaml("meet", 2025, "2025-10-19", "2025-10-19",
                                                              status="cancelled"))
        self.assertIn("Previous event: 2025</a> (cancelled)", self.nav(2026))

    def test_each_link_is_kept_whole_and_a_phone_stacks_them_without_the_bar(self):
        css = (ROOT / "static" / "style.css").read_text(encoding="utf-8")
        self.assertRegex(css, r"\.edition-steps \.step \{[^}]*display: inline-block")
        narrow = re.search(r"@media \(max-width: 480px\) \{(.*?)\n\}", css, re.S).group(1)
        self.assertRegex(narrow, r"\.edition-steps \.step \{[^}]*display: block")
        self.assertRegex(narrow, r"\.edition-steps \.bar \{[^}]*display: none")


class EnteringACarTests(unittest.TestCase):
    """What an owner pays and needs to know, in its own row (owner, 2026-12-24)."""

    def page(self, extra: str, prefix: str = "") -> str:
        tmp = temp_dir(self)
        write_event(tmp / "data", "meet", extra=extra)
        write_instance(tmp / "data", "meet", 2026, instance_yaml("meet", 2026, "2026-10-18", "2026-10-18"))
        build_site(tmp / "data", tmp / "site")
        return (tmp / f"site/{prefix}events/meet/index.html").read_text(encoding="utf-8")

    def test_the_fee_and_the_notes_share_a_row(self):
        html = self.page("entry_fee_jpy: 3500\nentry_notes_en: Places go by lot.\n")
        self.assertRegex(html, r"<dt>Entering a car</dt>\s*<dd>¥3,500 a car<br>Places go by lot\.</dd>")

    def test_either_stands_alone(self):
        self.assertRegex(self.page("entry_fee_jpy: 0\n"), r"<dt>Entering a car</dt>\s*<dd>Free</dd>")
        self.assertRegex(self.page("entry_notes_en: Places go by lot.\n"),
                         r"<dt>Entering a car</dt>\s*<dd>Places go by lot\.</dd>")

    def test_no_row_when_nothing_is_known(self):
        self.assertNotIn("Entering a car", self.page(""))

    def test_the_japanese_page_gives_the_fee_and_leaves_out_the_english_notes(self):
        html = self.page("entry_fee_jpy: 3500\nentry_notes_en: Places go by lot.\n", "ja/")
        self.assertRegex(html, r"<dt>車両エントリー</dt>\s*<dd>1台3,500円</dd>")
        self.assertNotIn("by lot", html)


class EventNotesLinkTests(unittest.TestCase):
    """The edition page's link to the event page names only the notes that page has."""

    def page(self, extra: str) -> str:
        tmp = temp_dir(self)
        write_event(tmp / "data", "meet", extra=extra)
        write_instance(tmp / "data", "meet", 2026,
                       instance_yaml("meet", 2026, "2026-10-18", "2026-10-18", extra=CARS))
        build_site(tmp / "data", tmp / "site")
        return (tmp / "site/events/meet/2026/index.html").read_text(encoding="utf-8")

    def test_every_kind_of_note_is_named(self):
        html = self.page("nearest_station: Test\nspectator_notes_en: Free.\nphotography_notes_en: Not allowed.\n")
        self.assertIn('<a href="../../../events/meet/">Access, spectator and photography notes</a>', html)

    def test_access_notes_alone_count_as_access(self):
        self.assertIn(">Access notes</a>", self.page("access_notes_en: Walk.\n"))

    def test_notes_the_event_lacks_are_not_promised(self):
        html = self.page("spectator_notes_en: Free.\n")
        self.assertIn('<a href="../../../events/meet/">Spectator notes</a>', html)
        self.assertNotIn("photography", html.lower())
        self.assertNotIn("viewing spots", html)

    def test_no_link_when_the_event_has_no_notes(self):
        # The breadcrumb still leads there.
        self.assertNotIn(" notes</a>", self.page(""))


class EntryListHeadingTests(unittest.TestCase):
    """The two strips look alike, so each part of an entry list says what it counts."""

    def page(self, cars: str) -> str:
        tmp = temp_dir(self)
        data = tmp / "data"
        write_event(data, "meet")
        write_instance(data, "meet", 2026, instance_yaml("meet", 2026, "2026-10-18", "2026-10-18", extra=cars))
        build_site(data, tmp / "site")
        return (tmp / "site" / "events" / "meet" / "2026" / "index.html").read_text(encoding="utf-8")

    def subheadings(self, html: str) -> list[str]:
        return re.findall(r"<h3>(.*?)</h3>", html)

    def test_each_strip_has_its_own_heading_and_the_table_its_own_summary_in_page_order(self):
        html = self.page(cars_yaml([1929, 1955, 1955]))
        self.assertEqual(self.subheadings(html), ["By decade", "By make"])
        order = [html.index(mark) for mark in ("<h3>By decade</h3>", '<ol class="chart decades">',
                                               "<h3>By make</h3>", '<ol class="chart makes">',
                                               "<summary>All 3 cars</summary>", "<table>")]
        self.assertEqual(order, sorted(order), "each heading should sit directly above what it names")

    def test_the_two_strips_share_one_row_so_wide_screens_can_set_them_side_by_side(self):
        html = self.page(cars_yaml([1929, 1955, 1955]))
        row = re.search(r'(?s)<div class="strips">(.*?)<details', html)
        self.assertIsNotNone(row)
        self.assertIn('class="chart decades"', row.group(1))
        self.assertIn('class="chart makes"', row.group(1))

    def test_the_table_folds_away_under_the_strips_that_summarise_it(self):
        html = self.page(cars_yaml([1929, 1955, 1955]))
        folded = re.search(r'(?s)<details class="all-cars">\s*<summary>All 3 cars</summary>.*?</details>', html)
        self.assertIsNotNone(folded)
        self.assertIn("<table>", folded.group(0))

    def test_a_list_of_one_car_is_not_called_all_of_them(self):
        self.assertIn("<summary>1 car</summary>", self.page(cars_yaml([1955])))

    def test_a_numbered_list_without_years_has_no_decade_heading(self):
        html = self.page('list_as_of: 2026-09-15\ncars:\n  - entry_no: "01"\n    make: Test\n    model: Car\n')
        self.assertEqual(self.subheadings(html), ["By make"])
        self.assertIn('<details class="all-cars">', html)

    def test_a_line_up_with_no_strips_shows_its_table_open(self):
        # Nothing above it says what is in it, so folding it would hide the whole list.
        html = self.page(display_cars_yaml([("Toyota", "2000GT"), ("Honda", "S500")]))
        self.assertEqual(self.subheadings(html), [])
        self.assertIn("<table>", html)
        self.assertNotIn('class="all-cars"', html)
        self.assertNotIn('class="strips"', html)


class EntryListFlagTests(unittest.TestCase):
    """A car's country, where the organiser's list gives one, as a small flag beside its make."""

    FLAGGED = ('list_as_of: 2026-09-15\ncars:\n'
               '  - entry_no: "01"\n    year: 1955\n    make: Alfa Romeo\n    model: Car\n    country: IT\n'
               '  - entry_no: "02"\n    year: 1956\n    make: MG\n    model: Car\n    country: GB\n'
               '  - entry_no: "03"\n    year: 1957\n    make: Lancia\n    model: Car\n    country: IT\n'
               '  - entry_no: "04"\n    year: 1958\n    make: Test\n    model: Car\n')

    def site(self, cars: str, makes: str = "") -> dict:
        """makes, when given, is the text of data/makes.yml: each make's home country."""
        tmp = temp_dir(self)
        data = tmp / "data"
        write_event(data, "meet")
        if makes:
            (data / "makes.yml").write_text(makes, encoding="utf-8")
        write_instance(data, "meet", 2026, instance_yaml("meet", 2026, "2026-10-18", "2026-10-18", extra=cars))
        build_site(data, tmp / "site")
        return {"page": (tmp / "site" / "events" / "meet" / "2026" / "index.html").read_text(encoding="utf-8"),
                "json": (tmp / "site" / "api" / "events.json").read_text(encoding="utf-8")}

    def test_the_flag_sits_before_the_make_and_names_its_country_for_those_who_cannot_see_it(self):
        html = self.site(self.FLAGGED)["page"]
        self.assertRegex(html, r'<td class="flagged"><svg class="flag"[^>]* role="img" aria-label="Italy"[^>]*><title>Italy</title>'
                               r'<use xlink:href="#flag-it"/></svg>Alfa Romeo</td>')
        self.assertRegex(html, r'aria-label="Britain"[^>]*><title>Britain</title><use xlink:href="#flag-gb"/></svg>MG</td>')

    def test_each_flag_on_the_page_is_drawn_once_and_no_others_are_shipped(self):
        html = self.site(self.FLAGGED)["page"]
        self.assertEqual(html.count('id="flag-it"'), 1)
        self.assertEqual(html.count('id="flag-gb"'), 1)
        self.assertNotIn('id="flag-de"', html)
        self.assertLess(html.index('id="flag-it"'), html.index('xlink:href="#flag-it"'),
                        "the drawings should be defined before the rows that use them")

    def test_a_car_without_a_country_keeps_the_indent_so_the_makes_still_line_up(self):
        # The cell is indented by the flag's width either way, so a make that wraps hangs clear of it.
        self.assertIn('<td class="unflagged">Test</td>', self.site(self.FLAGGED)["page"])

    def test_a_list_with_no_countries_has_no_flags_and_no_slots(self):
        html = self.site(cars_yaml([1955, 1956]))["page"]
        self.assertNotIn("flag", html)
        self.assertIn("<td>Test</td>", html)

    def test_the_json_carries_the_country_code(self):
        self.assertIn('"country": "IT"', self.site(self.FLAGGED)["json"])

    def numbered(self, *cars: str) -> str:
        return "list_as_of: 2026-09-15\ncars:\n" + "".join(
            f'  - entry_no: "{i:02d}"\n    year: 1960\n    model: Car\n{car}' for i, car in enumerate(cars, 1))

    def test_a_list_that_prints_no_country_takes_each_flag_from_the_make(self):
        site = self.site(self.numbered("    make: Lancia\n", "    make: Honda\n"), makes="Honda: JP\nLancia: IT\n")
        self.assertRegex(site["page"], r'aria-label="Italy"[^>]*><title>Italy</title><use xlink:href="#flag-it"/></svg>Lancia</td>')
        self.assertRegex(site["page"], r'aria-label="Japan"[^>]*><title>Japan</title><use xlink:href="#flag-jp"/></svg>Honda</td>')
        self.assertIn('"country": "IT"', site["json"], "the JSON should say what the page shows")

    def test_a_cars_own_country_beats_its_makes(self):
        # A BMW Isetta built at Brighton: the organiser's list says Britain, the make says Germany.
        page = self.site(self.numbered("    make: BMW\n    country: GB\n"), makes="BMW: DE\n")["page"]
        self.assertRegex(page, r'aria-label="Britain"[^>]*><title>Britain</title><use xlink:href="#flag-gb"/></svg>BMW</td>')
        self.assertNotIn('id="flag-de"', page)

    def test_a_make_with_no_single_country_has_no_flag_until_a_car_is_given_one(self):
        # Ford built Mustangs in America and Anglias in Britain, so the make alone settles nothing.
        page = self.site(self.numbered("    make: Ford\n", "    make: Ford\n    country: US\n", "    make: Lancia\n"),
                         makes="Ford: null  # Mustangs in America, Anglias in Britain\nLancia: IT\n")["page"]
        self.assertIn('<td class="unflagged">Ford</td>', page)
        self.assertRegex(page, r'<use xlink:href="#flag-us"/></svg>Ford</td>')

    def test_a_make_the_table_does_not_know_has_no_flag(self):
        page = self.site(self.numbered("    make: Lancia\n", "    make: Honda\n"), makes="Honda: JP\n")["page"]
        self.assertIn('<td class="unflagged">Lancia</td>', page)

    def test_a_site_with_no_make_table_still_builds(self):
        self.assertNotIn("flag", self.site(self.numbered("    make: Lancia\n"))["page"])

    def assert_makes_rejected(self, makes: str, expected: str):
        with self.assertRaises(validate.ValidationError) as caught:
            self.site(self.numbered("    make: Lancia\n"), makes=makes)
        self.assertIn(expected, str(caught.exception))

    def test_a_make_with_a_country_the_site_cannot_draw_is_rejected(self):
        self.assert_makes_rejected("Lancia: Italy\n", "makes.yml: Lancia: must be one of")

    def test_a_make_listed_twice_is_rejected_rather_than_the_last_one_winning(self):
        self.assert_makes_rejected("Lancia: IT\nHonda: JP\nLancia: FR\n", "makes.yml: Lancia is listed twice")

    def test_a_table_that_is_not_make_then_country_is_rejected(self):
        self.assert_makes_rejected("- Lancia\n- Honda\n", "makes.yml: must be a list of makes, each with a country")

    def test_the_real_table_is_valid_and_carries_both_kinds_of_decision(self):
        makes = validate.load_makes(ROOT / "data")
        self.assertEqual(makes["Alfa Romeo"], "IT")
        self.assertIsNone(makes["Ford"], "Ford is in the table as a make with no single country")

    def test_brazil_has_a_flag_for_the_beetle_built_there(self):
        # Volkswagen's table entry is DE, so without its own code a Fusca would show Germany's flag.
        self.assertEqual(settings.COUNTRIES["BR"][0], "Brazil")

    def test_china_has_a_flag_for_the_byd_on_the_2026_coppa_di_tokyo_list(self):
        name, art = settings.COUNTRIES["CN"]
        self.assertEqual(name, "China")
        self.assertEqual(art.count("#FFDE00"), 5, "one large star and four small ones")

    def test_every_country_has_a_name_and_a_drawing_with_ids_of_its_own(self):
        ids = []
        for code, (name, art) in settings.COUNTRIES.items():
            self.assertRegex(code, r"^[A-Z]{2}$")
            self.assertTrue(name and art.startswith("<"), code)
            ids += re.findall(r'id="([^"]+)"', art)
        self.assertEqual(len(ids), len(set(ids)), "an id repeated across drawings would clash on a page with both")
        self.assertTrue(all(i.startswith("flag-") for i in ids), ids)


class LatinOnlyNameTests(unittest.TestCase):
    """Plenty of Japanese car events are named only in Latin script, so name_ja is optional.

    An empty line in its place would print the name twice and tag Latin text lang="ja",
    which tells a screen reader to read it with Japanese pronunciation rules.
    """

    def setUp(self):
        self.tmp = temp_dir(self)
        data = self.tmp / "data"
        write_event(data, "latin-fes", name_en="Latin Fes", name_ja=None)
        write_instance(data, "latin-fes", 2026,
                       instance_yaml("latin-fes", 2026, "2026-11-22", "2026-11-22", extra=ROUTE_ONE_DAY))
        build_site(data, self.tmp / "site")
        out = self.tmp / "site"
        self.event_html = (out / "events" / "latin-fes" / "index.html").read_text(encoding="utf-8")
        self.edition_html = (out / "events" / "latin-fes" / "2026" / "index.html").read_text(encoding="utf-8")
        self.home_html = (out / "index.html").read_text(encoding="utf-8")
        self.ics = unfold((out / settings.FEED_FILE).read_bytes().decode("utf-8"))


    def test_no_page_carries_an_empty_japanese_line(self):
        for name, html in (("event", self.event_html), ("edition", self.edition_html),
                           ("home", self.home_html)):
            with self.subTest(page=name):
                # Whitespace first, so the home page's hreflang="ja" link is not taken for one.
                self.assertNotRegex(html, r'\slang="ja"[^>]*>\s*<')

    def test_the_name_is_not_printed_twice_in_the_body(self):
        main = re.search(r"<main.*?</main>", self.event_html, re.S).group(0)
        self.assertEqual(main.count("Latin Fes"), 1, main)

    def test_the_calendar_description_does_not_open_with_a_blank_line(self):
        line = next(l for l in self.ics if l.startswith("DESCRIPTION:"))
        self.assertTrue(line.startswith("DESCRIPTION:https://"), line)

    def test_a_japanese_name_is_still_shown_when_there_is_one(self):
        self.assertIn('lang="ja">テストイベント', self.pages_with_ja())

    def pages_with_ja(self) -> str:
        tmp = temp_dir(self)
        data = tmp / "data"
        write_event(data, "meet")
        write_instance(data, "meet", 2026, instance_yaml("meet", 2026, "2026-11-22", "2026-11-22"))
        build_site(data, tmp / "site")
        return (tmp / "site" / "events" / "meet" / "index.html").read_text(encoding="utf-8")


class UnannouncedFeeTests(unittest.TestCase):
    """An admission the organizer has not published yet is absent, not zero.

    Writing 0 would tell a visitor the day is free and a guess would be worse, so the
    field takes null and every surface says only that the number is not known.
    """

    def setUp(self):
        self.tmp = temp_dir(self)
        data = self.tmp / "data"
        write_event(data, "fee-pending", name_en="Fee Pending", fee=None)
        write_instance(data, "fee-pending", 2026,
                       instance_yaml("fee-pending", 2026, "2026-11-03", "2026-11-03"))
        build_site(data, self.tmp / "site")
        self.out = self.tmp / "site"
        self.event_html = (self.out / "events/fee-pending/index.html").read_text(encoding="utf-8")
        self.home_html = (self.out / "index.html").read_text(encoding="utf-8")


    def test_the_pages_say_the_admission_is_unannounced_rather_than_free(self):
        for name, html in (("event", self.event_html), ("home", self.home_html)):
            with self.subTest(page=name):
                self.assertIn("Admission not announced", html)
                self.assertNotIn("Free to watch", html)

    # Once the day has passed, "not announced" says nothing useful, so past entries drop it.
    # The build never reads the clock: the home page hides it under Past events in CSS, and an
    # edition page removes it in the browser once the edition has ended in Japan.

    def test_the_past_list_on_the_home_page_hides_it(self):
        self.assertRegex(self.home_html, r'<span class="fact fee-unannounced"><svg [^>]*>.*?</svg>Admission not announced<')
        css = (ROOT / "static/style.css").read_text(encoding="utf-8")
        self.assertRegex(css, r"(?m)^#past-list \.fee-unannounced \{ display: none; \}")

    def pages_with_entry_list(self, fee) -> dict:
        tmp = temp_dir(self)
        write_event(tmp / "data", "meet", fee=fee)
        write_instance(tmp / "data", "meet", 2026,
                       instance_yaml("meet", 2026, "2026-11-03", "2026-11-03", extra=CARS))
        build_site(tmp / "data", tmp / "site")
        return {rel: (tmp / "site" / rel).read_text(encoding="utf-8")
                for rel in ("index.html", "events/meet/2026/index.html")}

    def test_an_edition_page_drops_the_cost_once_the_edition_has_ended(self):
        html = self.pages_with_entry_list(None)["events/meet/2026/index.html"]
        self.assertIn('<dt class="fee-unannounced">Cost to watch</dt>', html)
        self.assertIn('<dd class="fee-unannounced">Admission not announced</dd>', html)
        self.assertIn('if ("2026-11-03" < todayInJapan)', html)

    def test_a_published_fee_stays_on_past_entries(self):
        for rel, html in self.pages_with_entry_list(1500).items():
            with self.subTest(page=rel):
                self.assertIn("\u00a51,500", html)
                self.assertNotIn("fee-unannounced", html)

    def test_the_json_feed_leaves_the_fee_out_rather_than_calling_it_zero(self):
        feed = json.loads((self.out / "api/events.json").read_text(encoding="utf-8"))
        self.assertNotIn("spectator_fee_jpy", feed["events"][0])

    def test_the_structured_data_claims_neither_free_nor_paid(self):
        block = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>',
                                     self.event_html, re.S).group(1))
        self.assertNotIn("isAccessibleForFree", block)
        self.assertNotIn("offers", block)



class EditionFeeTests(unittest.TestCase):
    """An edition's own admission replaces the event's wherever that edition is printed (spec 4.2).

    Without it, British Car Festival's 2026 page took 2027's "Free to watch", which no source gave.
    """

    @classmethod
    def setUpClass(cls):
        cls.tmp = temp_dir(cls)
        data = cls.tmp / "data"
        write_event(data, "meet", fee=0)
        for year, extra in ((2024, "spectator_fee_jpy: 1500\n"), (2025, "spectator_fee_jpy: null\n"), (2026, "")):
            write_instance(data, "meet", year, instance_yaml("meet", year, f"{year}-11-03", f"{year}-11-03",
                                                             extra=CARS + extra))
        build_site(data, cls.tmp / "site")

    def page(self, rel: str) -> str:
        return (self.tmp / "site" / rel / "index.html").read_text(encoding="utf-8")

    def facts(self, html: str) -> list[str]:
        return re.findall(r"Free to watch|Admission not announced|\u00a51,500",
                          " ".join(re.findall(r'(?s)<span class="fact-list">(.*?)</p>', html)))

    def test_each_edition_page_gives_its_own_admission(self):
        shown = {2024: "\u00a51,500", 2025: "Admission not announced", 2026: "Free to watch"}
        for year, words in shown.items():
            with self.subTest(year=year):
                self.assertRegex(self.page(f"events/meet/{year}"), rf"<dt[^>]*>Cost to watch</dt>\s*<dd[^>]*>{words}</dd>")

    def test_an_unannounced_one_is_dropped_once_over_though_the_event_has_a_price(self):
        html = self.page("events/meet/2025")
        self.assertIn('<dt class="fee-unannounced">Cost to watch</dt>', html)
        self.assertIn('if ("2025-11-03" < todayInJapan)', html)

    def test_the_home_page_gives_each_entry_its_own(self):
        self.assertEqual(sorted(self.facts(self.page("."))),
                         sorted(["\u00a51,500", "Admission not announced", "Free to watch"]))

    def test_the_event_page_keeps_the_events_own_cost(self):
        self.assertRegex(self.page("events/meet"), r"<dt>Cost to watch</dt>\s*<dd>Free to watch</dd>")

    def test_the_structured_data_follows_the_edition(self):
        prices = {}
        for year in (2024, 2025, 2026):
            blocks = [json.loads(b) for b in re.findall(r'(?s)<script type="application/ld\+json">(.*?)</script>',
                                                        self.page(f"events/meet/{year}"))]
            event = next(b for b in blocks if b["@type"] == "Event")
            prices[year] = event.get("offers", {}).get("price"), event.get("isAccessibleForFree")
        self.assertEqual(prices, {2024: (1500, False), 2025: (None, None), 2026: (0, True)})


class HeldEditionTests(unittest.TestCase):
    """A confirmed edition that has run reads "Held" in the event page's Dates table.

    The build never reads the clock, so the page carries each confirmed edition's last day
    and the browser swaps the word once that day has ended in Japan. Without the script the
    cell still says Confirmed, which stays true.
    """

    def setUp(self):
        self.tmp = temp_dir(self)
        data = self.tmp / "data"
        write_event(data, "meet")
        write_instance(data, "meet", 2025, instance_yaml("meet", 2025, "2025-10-18", "2025-10-19"))
        write_instance(data, "meet", 2026, instance_yaml("meet", 2026, "2026-10-18", "2026-10-18",
                                                         status="cancelled"))
        write_instance(data, "meet", 2027, instance_yaml("meet", 2027, "2027-10-17", "2027-10-17",
                                                         status="tentative"))
        build_site(data, self.tmp / "site")
        self.html = (self.tmp / "site/events/meet/index.html").read_text(encoding="utf-8")


    def test_a_confirmed_edition_carries_its_last_day(self):
        self.assertIn('<span data-last-day="2025-10-19">Confirmed</span>', self.html)

    def test_cancelled_and_tentative_editions_keep_their_words(self):
        table = re.search(r'(?s)<table class="dates-table".*?</table>', self.html).group(0)
        self.assertEqual(table.count("data-last-day="), 1)
        self.assertIn("Cancelled</td>", self.html)
        self.assertIn("Not confirmed</td>", self.html)

    def test_the_browser_relabels_it_once_the_last_day_has_ended_in_japan(self):
        script = next(s for s in re.findall(r"<script>(.*?)</script>", self.html, re.S) if "data-last-day" in s)
        self.assertIn("new Date(Date.now() + 9 * 3600 * 1000).toISOString().slice(0, 10)", script)
        self.assertIn('getAttribute("data-last-day") < todayInJapan', script)
        self.assertIn('textContent = "Held"', script)
        # The cell's class is what turns the dot grey.
        self.assertIn('cells[i].parentNode.className += " held";', script)


class DisplayListTests(unittest.TestCase):
    """A show that names the models it will have on the floor, not the cars that will fill them.

    There are no entry numbers to give, and a model's production span is not the age of the
    car standing on the stand, so neither column can be filled without inventing the contents.
    """

    def setUp(self):
        self.tmp = temp_dir(self)
        data = self.tmp / "data"
        write_event(data, "meet")
        write_instance(data, "meet", 2026,
                       instance_yaml("meet", 2026, "2026-10-18", "2026-10-18",
                                     extra=display_cars_yaml([("Toyota", "2000GT"), ("Honda", "S500")])))
        build_site(data, self.tmp / "site")
        self.html = (self.tmp / "site" / "events" / "meet" / "2026" / "index.html").read_text(encoding="utf-8")
        self.event_html = (self.tmp / "site" / "events" / "meet" / "index.html").read_text(encoding="utf-8")


    def headers(self) -> list[str]:
        return re.findall(r'<th scope="col">(.*?)</th>', self.html)

    def test_columns_nothing_can_fill_are_dropped_rather_than_left_blank(self):
        self.assertEqual(self.headers(), ["Make", "Model"])

    def test_the_rows_still_render(self):
        self.assertIn("<td>Toyota</td><td>2000GT</td>", self.html)

    def test_it_is_not_called_an_entry_list(self):
        self.assertIn('<h2 id="cars">Cars on display</h2>', self.html)
        self.assertNotIn("Entry list", self.html)

    def test_the_as_of_line_does_not_repeat_the_heading_above_it(self):
        self.assertIn("<p>As of 2026-09-15.", self.html)
        self.assertNotIn("Cars on display as of", self.html)

    def test_a_list_that_can_still_change_says_so_without_calling_them_entrants(self):
        self.assertIn("Provisional: the line-up may change.", self.html)
        self.assertNotIn("withdraw", self.html)

    def test_the_link_to_it_is_labelled_for_what_it_holds(self):
        self.assertIn("Cars on display", self.event_html)
        self.assertNotIn("Entry list", self.event_html)

    def test_no_decade_strip_without_years_to_count(self):
        self.assertNotIn("chart decades", self.html)


class EditionPrefectureTests(unittest.TestCase):
    """An event that moves between prefectures: each edition is printed with the one it ran in."""

    def setUp(self):
        self.tmp = temp_dir(self)
        self.out = self.tmp / "site"

    def build_with(self, edition_extra: str) -> None:
        # write_event puts the event at Test Park, Shizuoka.
        write_event(self.tmp / "data", "meet")
        write_instance(self.tmp / "data", "meet", 2026,
                       instance_yaml("meet", 2026, "2026-10-18", "2026-10-18", extra=edition_extra))
        build_site(self.tmp / "data", self.out)

    def page(self, rel: str) -> str:
        return (self.out / rel).read_text(encoding="utf-8")

    def test_the_edition_page_names_the_edition_s_prefecture(self):
        self.build_with("venue_en: Another Field\nprefecture: Gifu\n" + CARS)
        html = self.page("events/meet/2026/index.html")
        self.assertIn("<dd>Another Field, Gifu</dd>", html)
        self.assertIn("Another Field, Gifu.", re.search(r'<meta name="description" content="([^"]*)"', html).group(1))
        self.assertNotIn("Shizuoka", html)

    def test_the_event_page_keeps_the_event_s_prefecture(self):
        self.build_with("venue_en: Another Field\nprefecture: Gifu\n" + CARS)
        self.assertIn("Test Park, Shizuoka", self.page("events/meet/index.html"))

    def test_the_home_page_lists_the_edition_under_its_own_prefecture(self):
        self.build_with("venue_en: Another Field\nprefecture: Gifu\n" + CARS)
        html = self.page("index.html")
        self.assertIn("</svg>Gifu<", html)
        self.assertNotIn("Shizuoka", html)

    def test_the_calendar_structured_data_and_feed_agree_with_the_page(self):
        self.build_with("venue_en: Another Field\nprefecture: Gifu\n" + CARS)
        self.assertIn("LOCATION:Another Field\\, Gifu\\, Japan", self.page("classic-car-events.ics"))
        events = [b for b in jsonld_blocks(self.page("events/meet/2026/index.html")) if b["@type"] == "Event"]
        self.assertEqual([b["location"]["address"]["addressRegion"] for b in events], ["Gifu"])
        self.assertEqual([e["prefecture"] for e in json.loads(self.page("api/events.json"))["events"]], ["Gifu"])

    def test_llms_txt_names_the_prefecture_beside_an_edition_held_elsewhere(self):
        self.build_with("venue_en: Another Field\nprefecture: Gifu\n" + CARS)
        self.assertIn("): Shizuoka. 18 Oct 2026 (Gifu).", self.page("llms.txt"))

    def test_without_one_the_edition_takes_the_event_s(self):
        self.build_with(CARS)
        self.assertIn("<dd>Test Park, Shizuoka</dd>", self.page("events/meet/2026/index.html"))
        self.assertEqual([e["prefecture"] for e in json.loads(self.page("api/events.json"))["events"]], ["Shizuoka"])

    def test_a_prefecture_without_a_venue_is_refused(self):
        # It would print the event's venue in a prefecture it is not in.
        with self.assertRaises(validate.ValidationError) as ctx:
            self.build_with("prefecture: Gifu\n" + CARS)
        self.assertIn("venue_en", str(ctx.exception))


class OnThisPageTests(unittest.TestCase):
    """A jump to each section of a long edition page, counted from what the section shows."""

    def page(self, extra: str, home: str = "") -> str:
        tmp = temp_dir(self)
        data = tmp / "data"
        write_event(data, "meet")
        write_instance(data, "meet", 2026, instance_yaml("meet", 2026, "2026-10-18", "2026-10-19", extra=extra))
        build_site(data, tmp / "site")
        return (tmp / "site" / home / "events" / "meet" / "2026" / "index.html").read_text(encoding="utf-8")

    def jumps(self, html: str) -> list[tuple[str, str]]:
        nav = re.search(r'(?s)<nav class="on-this-page" aria-label="On this page">(.*?)</nav>', html)
        return re.findall(r'<a href="(#[^"]+)"[^>]*>([^<]+)</a>', nav.group(1)) if nav else []

    def test_each_section_in_page_order_with_what_it_holds(self):
        html = self.page(VIDEOS + CARS + ROUTE)
        self.assertEqual(self.jumps(html), [("#videos", "Videos (2)"), ("#cars", "Entry list (2 cars)"),
                                            ("#route", "Route (2 days)")])

    def test_every_jump_lands_on_a_heading(self):
        html = self.page(VIDEOS + CARS + ROUTE)
        for href, _ in self.jumps(html):
            self.assertRegex(html, rf'<h2 id="{href[1:]}">')

    def test_a_show_line_up_counts_models_and_a_described_route_counts_nothing(self):
        html = self.page(display_cars_yaml([("Toyota", "2000GT"), ("Honda", "S500")])
                         + "route_en: From the town hall along the high street.\n")
        self.assertEqual(self.jumps(html), [("#route", "Route"), ("#cars", "Cars on display (2 models)")])

    def test_a_line_up_with_years_counts_cars(self):
        # Concorso d'Eleganza Japan 2026 read "70 models" above "All 70 cars" (review of 2026-12-22).
        dated = display_cars_yaml([("Toyota", "2000GT"), ("Honda", "S500")]).replace("  - make: ", "  - year: 1967\n    make: ")
        html = self.page(VIDEOS + dated)
        self.assertIn(("#cars", "Cars on display (2 cars)"), self.jumps(html))
        self.assertIn("展示車両（2台）", self.page(VIDEOS + dated, "ja/"))

    def test_a_page_with_one_section_needs_no_jumps(self):
        self.assertEqual(self.jumps(self.page(CARS)), [])
        self.assertNotIn('class="on-this-page"', self.page(CARS))

    def test_several_videos_share_a_row_that_wide_screens_can_split(self):
        html = self.page(VIDEOS + CARS)
        row = re.search(r'(?s)<div class="videos">(.*?)</div>\s*(?:<h2|$)', html)
        self.assertIsNotNone(row)
        self.assertEqual(row.group(1).count('<figure class="video">'), 2)


if __name__ == "__main__":
    unittest.main()


class _TableTags(HTMLParser):
    """Collects the Dates table's tags, with the raw text of each cell."""

    def __init__(self):
        super().__init__()
        self.tags, self.cell, self.depth = [], None, 0

    def handle_starttag(self, tag, attrs):
        if tag == "table" and ("class", "dates-table") in attrs:
            self.depth = 1
        elif tag == "table" and self.depth:
            self.depth += 1
        if not self.depth:
            return
        self.tags.append([tag, dict(attrs), ""])
        if tag in ("td", "th"):
            self.cell = self.tags[-1]

    def handle_endtag(self, tag):
        if tag in ("td", "th"):
            self.cell = None
        if tag == "table" and self.depth:
            self.depth -= 1

    def handle_data(self, data):
        if self.cell is not None:
            self.cell[2] += data


CELL_CLASSES = {"edition", "dates", "status", "details"}


def dates_table_problems(html: str) -> list:
    """Everything the stacked layout relies on in an event page's Dates table."""
    parser = _TableTags()
    parser.feed(html)
    tags = parser.tags
    if not tags:
        return ["no table with class dates-table"]
    problems = []
    roles = {"table": "table", "thead": "rowgroup", "tbody": "rowgroup", "tr": "row",
             "th": "columnheader", "td": "cell"}
    for tag, attrs, _ in tags:
        # Each edition's row starts with its header, which names the row (WCAG 2.4.4).
        if tag == "th" and attrs.get("scope") == "row":
            if attrs.get("role") != "rowheader":
                problems.append(f"<th scope=row> has role {attrs.get('role')!r}")
        elif tag in roles and attrs.get("role") != roles[tag]:
            problems.append(f"<{tag}> has role {attrs.get('role')!r}")
    row = None
    for tag, attrs, text in tags:
        if tag == "tr":
            row = {"first": True}
            continue
        if tag != "td" and not (tag == "th" and attrs.get("scope") == "row"):
            continue
        classes = set(attrs.get("class", "").split())
        if row["first"] and tag != "th":
            problems.append("an edition's row does not start with a row header")
        named = classes & CELL_CLASSES
        if len(named) != 1:
            problems.append(f"an event cell has classes {sorted(classes)}")
        # :empty fails on whitespace, so an empty Details cell must hold nothing at all.
        if "details" in classes and text and not text.strip():
            problems.append("a Details cell holds only whitespace")
        row["first"] = False
    return problems


class DatesTableMarkupTests(unittest.TestCase):
    """Below 660px CSS stacks the Dates table, so its cells are named and its roles explicit.

    Safari drops a table's semantics once CSS changes its display, so the roles keep
    screen readers announcing a table. The cells are named by class rather than position,
    because the Details column is absent when no edition has a page.
    """

    @classmethod
    def setUpClass(cls):
        cls.tmp = temp_dir(cls)
        make_fixture(cls.tmp / "data")
        build_site(cls.tmp / "data", cls.tmp / "site")
        cls.pages = {}
        for lang in ("", "ja/"):
            for slug in ("autumn-rally", "culture-day-show", "hill-climb"):
                path = cls.tmp / "site" / f"{lang}events/{slug}/index.html"
                cls.pages[f"{lang}{slug}"] = path.read_text(encoding="utf-8")

    def test_every_event_page_in_both_languages_names_its_cells_and_roles(self):
        for name, html in self.pages.items():
            with self.subTest(page=name):
                self.assertEqual(dates_table_problems(html), [])

    def test_the_fixture_covers_rows_with_and_without_details(self):
        html = self.pages["hill-climb"]
        self.assertIn('<td class="details" role="cell"></td>', html)
        self.assertIn('<td class="details" role="cell"><a ', html)
        self.assertNotIn('class="details"', self.pages["culture-day-show"])

    def test_the_check_fires_on_a_table_missing_what_it_needs(self):
        bad = ('<table class="dates-table" role="table"><thead role="rowgroup"><tr role="row">'
               '<th>Event</th></tr></thead><tbody role="rowgroup"><tr role="row">'
               '<td class="edition" role="cell">A</td><td role="cell">B</td>'
               '<td class="details" role="cell"> </td></tr></tbody></table>')
        self.assertEqual(dates_table_problems(bad), [
            "<th> has role None",
            "an edition's row does not start with a row header",
            "an event cell has classes []",
            "a Details cell holds only whitespace",
        ])
        self.assertEqual(dates_table_problems("<table></table>"), ["no table with class dates-table"])


class ComingUpTests(unittest.TestCase):
    """The event page leads with its next date, one block per edition, the browser showing one (spec 5)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = temp_dir(cls)
        data, cls.out = cls.tmp / "data", cls.tmp / "site"
        write_event(data, "next-test", extra="summary_en: A test meeting.\n")
        write_instance(data, "next-test", 2026, instance_yaml(
            "next-test", 2026, "2026-05-10", "2026-05-10",
            extra='start_time: "10:00"\nend_time: "14:30"\n' + cars_yaml([1965])))
        write_instance(data, "next-test", 2027, instance_yaml("next-test", 2027, "2027-05-09", "2027-05-09",
                                                              status="tentative", verified="2026-10-01"))
        write_event(data, "cancelled-last")
        for stem, day, status in ((2024, "2024-05-11", "confirmed"), (2025, "2025-05-10", "confirmed"),
                                  (2026, "2026-05-10", "cancelled")):
            write_instance(data, "cancelled-last", stem, instance_yaml(
                "cancelled-last", stem, day, day, status=status, extra=cars_yaml([1965]) if stem == 2024 else ""))
        write_event(data, "quiet-meet")
        build_site(data, cls.out)

    def page(self, slug: str, home: str = "") -> str:
        return (self.out / f"{home}events/{slug}/index.html").read_text(encoding="utf-8")

    def block(self, html: str) -> str:
        return re.search(r'(?s)<section class="coming-up".*?</section>', html).group(0)

    def items(self, html: str) -> list[tuple[str, bool, str]]:
        """Each item as (data-ends, hidden, its markup)."""
        return [(m.group(1), m.group(2) is not None, m.group(3)) for m in re.finditer(
            r'(?s)<div class="coming-up-item" data-ends="([^"]+)"( hidden)?>(.*?)\n</div>', self.block(html))]

    def none(self, html: str) -> str:
        return re.search(r'(?s)<div class="coming-up-none" hidden>.*?\n</div>', self.block(html)).group(0)

    def test_block_comes_before_photo_and_summary(self):
        html = self.page("next-test")
        self.assertLess(html.index('<section class="coming-up"'), html.index('class="lede"'))
        # A Japanese page leaves English prose out (spec 6.6), so it has no summary to follow.
        for home in ("", "ja/"):
            html = self.page("next-test", home)
            self.assertLess(html.index('<section class="coming-up"'), html.index("<h2"), home)

    def test_one_item_per_edition_oldest_first_all_but_last_hidden(self):
        for home in ("", "ja/"):
            html = self.page("cancelled-last", home)
            self.assertEqual([(ends, hidden) for ends, hidden, _ in self.items(html)],
                             [("2024-05-11", True), ("2025-05-10", True), ("2026-05-10", False)], home)
            self.assertIn('<div class="coming-up-none" hidden>', html, home)

    def test_item_shows_date_status_facts_and_calendar_links(self):
        timed, tentative = self.items(self.page("next-test"))
        markup = timed[2]
        self.assertIn("Sun 10 May 2026, 10:00 to 14:30 Japan time", markup)
        self.assertIn('<span data-last-day="2026-05-10">Confirmed</span>', markup)
        self.assertIn('<span class="fact-list">', markup)
        self.assertRegex(markup, r'<p class="calendar-links" data-hide-after="2026-05-10">'
                                 r'<a href="[^"]+\.ics"[^>]*>.*?</a><a href="https://calendar\.google\.com/')
        self.assertIn("Not confirmed", tentative[2])
        self.assertNotIn("calendar-links", tentative[2])
        self.assertIn("2026年5月10日", self.items(self.page("next-test", "ja/"))[0][2])

    def test_not_announced_block(self):
        none = self.none(self.page("cancelled-last"))
        self.assertIn("Next date not announced", none)
        # The page's own Last verified row gives the check (owner, 2026-12-25).
        self.assertNotIn("Checked", none)
        self.assertNotIn("確認日", self.none(self.page("cancelled-last", "ja/")))
        self.assertNotIn("https://example.com/cancelled-last/", none)
        held = re.findall(r'<p class="last-held" data-ends="([^"]+)" hidden>Last held (.*?)</p>', none)
        self.assertEqual([ends for ends, _ in held], ["2024-05-11", "2025-05-10"])
        self.assertRegex(held[0][1], r'^<a href="[./]*events/cancelled-last/2024/">Sat 11 May 2024</a>$')
        self.assertEqual(held[1][1], "Sat 10 May 2025")
        self.assertIn('<span class="fact-list">', none)
        self.assertIn("次回日程は未発表", self.none(self.page("cancelled-last", "ja/")))

    def test_one_editions_year_limit_is_not_given_for_the_next(self):
        tmp = temp_dir(self)
        data = tmp / "data"
        write_event(data, "meet")
        write_instance(data, "meet", 2026, instance_yaml("meet", 2026, "2026-05-10", "2026-05-10",
                                                         extra="cutoff_year: 1996\n"))
        build_site(data, tmp / "site")
        html = (tmp / "site/events/meet/index.html").read_text(encoding="utf-8")
        self.assertIn("Cars to 1996", html)
        self.assertNotIn("Cars to", self.none(html))

    def test_no_block_without_editions(self):
        self.assertNotIn("coming-up", self.page("quiet-meet"))


class EditionStatusTests(unittest.TestCase):
    """An edition page's When row carries its status, and the last edition says what comes next (spec 5)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = temp_dir(cls)
        cls.out = cls.tmp / "site"
        make_fixture(cls.tmp / "data")
        # A later edition, so 2026-autumn has a next event to link.
        write_instance(cls.tmp / "data", "hill-climb", "2027-spring",
                       instance_yaml("hill-climb", 2027, "2027-04-11", "2027-04-11"))
        build_site(cls.tmp / "data", cls.out)

    def page(self, path: str) -> str:
        return (self.out / path / "index.html").read_text(encoding="utf-8")

    def steps(self, html: str) -> str:
        return re.search(r'(?s)<nav class="edition-steps".*?</nav>', html).group(0)

    def test_when_row_carries_status(self):
        html = self.page("events/autumn-rally/2026")
        when = re.search(r"(?s)<dt>When</dt>\s*<dd>(.*?)</dd>", html).group(1)
        self.assertRegex(when, r'Japan time each day<br><span class="edition-status"><span class="dot" aria-hidden="true">'
                               r'</span><span data-last-day="2026-10-19">Confirmed</span></span>')

    def test_last_edition_says_next_not_announced(self):
        for home, words in (("", "Next event: not announced"), ("ja/", "次回：未発表")):
            steps = self.steps(self.page(f"{home}events/autumn-rally/2026"))
            self.assertRegex(steps, r'<a href="[./]*(ja/)?events/autumn-rally/#dates">' + words, home)
        # An edition with a later one keeps its link to it.
        steps = self.steps(self.page("events/hill-climb/2026-autumn"))
        self.assertIn("Next event: Spring 2027", steps)
        self.assertNotIn("not announced", steps)

    def test_dates_heading_has_its_anchor(self):
        for home in ("", "ja/"):
            self.assertIn('<h2 id="dates">', self.page(f"{home}events/autumn-rally"), home)


class EditionColumnsTests(unittest.TestCase):
    """An edition page has a side column only beside a photo (spec 5, 6.5)."""

    def test_no_photo_no_columns(self):
        tmp = temp_dir(self)
        make_fixture(tmp / "data")
        build_site(tmp / "data", tmp / "site")
        html = (tmp / "site/events/autumn-rally/2026/index.html").read_text(encoding="utf-8")
        self.assertIn('<dl class="facts">', html)
        self.assertNotIn("page-columns", html)


class EventForecastSlotTests(unittest.TestCase):
    """Spec 6.7: the next-date block carries the same forecast slot as the home list."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = temp_dir(cls)
        data = cls.tmp / "data"
        write_event(data, "fest", name_en="Fest", extra="lat: 35.0\nlon: 139.0\n")
        write_instance(data, "fest", 2026, instance_yaml("fest", 2026, "2026-12-13", "2026-12-13"))
        write_instance(data, "fest", 2027, instance_yaml("fest", 2027, "2027-02-20", "2027-02-21"))
        write_event(data, "nowhere", name_en="Nowhere")
        write_instance(data, "nowhere", 2026, instance_yaml("nowhere", 2026, "2026-12-14", "2026-12-14"))
        build_site(data, cls.tmp / "site")
        site = cls.tmp / "site"
        cls.html = {(lang, slug): (site / prefix / "events" / slug / "index.html").read_text(encoding="utf-8")
                    for lang, prefix in (("en", ""), ("ja", "ja")) for slug in ("fest", "nowhere")}

    def slots(self, lang, slug):
        return {m.group(1): m.group(0) for m in re.finditer(r'<p class="forecast" data-forecast="([^"]+)"[^>]*>',
                                                             self.html[lang, slug])}

    def test_a_slot_in_each_editions_block_after_its_facts(self):
        for lang in ("en", "ja"):
            self.assertEqual(set(self.slots(lang, "fest")), {"fest/2026", "fest/2027"}, lang)
        self.assertRegex(self.html["en", "fest"], r'<p class="meta">.*?</p>\s*<p class="forecast" data-forecast="fest/2026"')

    def test_no_slot_without_coordinates(self):
        self.assertEqual(self.slots("en", "nowhere"), {})

    def test_a_multi_day_edition_names_its_days_in_japanese(self):
        days = json.loads(re.search(r"data-days='([^']+)'", self.slots("ja", "fest")["fest/2027"]).group(1))
        self.assertEqual(days, {"2027-02-20": "20日(土)", "2027-02-21": "21日(日)"})

    def test_the_script_is_on_the_page_once(self):
        self.assertEqual(self.html["en", "fest"].count('forecast.json"'), 1)


class EndedBandTests(unittest.TestCase):
    """A past edition's band under the heading, pointing on to the next date (spec 4.5)."""

    def setUp(self):
        self.tmp = temp_dir(self)
        self.data = self.tmp / "data"
        write_event(self.data, "meet")
        self.edition(2025, "2025-12-13", "2025-12-14", extra=CARS)

    def edition(self, year, start, end=None, status="confirmed", extra=""):
        write_instance(self.data, "meet", year, instance_yaml("meet", year, start, end or start, status=status,
                                                              extra=extra))

    def page(self, rel="events/meet/2025/index.html") -> str:
        build_site(self.data, self.tmp / "site")
        return (self.tmp / "site" / rel).read_text(encoding="utf-8")

    def band(self, html: str) -> str:
        found = re.search(r'(?s)<div class="coming-up ended-band" hidden>.*?\n</div>\n</div>\n', html)
        return found.group(0) if found else ""

    @staticmethod
    def text(fragment: str) -> str:
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", fragment)).strip()

    def leads(self, html: str) -> list[str]:
        return [self.text(p) for p in re.findall(r'<p class="coming-up-lead" data-lead="[a-z]+" hidden>.*?</p>',
                                                 self.band(html))]

    def test_band_sits_between_the_names_and_the_facts(self):
        self.edition(2026, "2026-12-13")
        html = self.page()
        band = html.index('<div class="coming-up ended-band" hidden>')
        self.assertLess(html.index('<p class="ja" lang="ja">'), band)
        self.assertLess(band, html.index('<dl class="facts">'))

    def test_band_precedes_the_photo_columns(self):
        html = (real_site() / "events/coppa-di-tokyo/2024/index.html").read_text(encoding="utf-8")
        self.assertLess(html.index('<div class="coming-up ended-band" hidden>'), html.index('<div class="page-columns">'))

    def test_one_hidden_item_per_later_edition_not_cancelled(self):
        self.edition(2026, "2026-12-13", status="cancelled")
        self.edition(2027, "2027-12-12")
        self.edition(2028, "2028-12-10", status="tentative")
        band = self.band(self.page())
        self.assertEqual(re.findall(r'<div class="coming-up-item" data-ends="([^"]+)" hidden>', band),
                         ["2027-12-12", "2028-12-10"])
        self.assertEqual(band.count('<div class="coming-up-item"'), 2)
        self.assertEqual(band.count('<p class="coming-up-lead"'), 2)

    def test_no_band_without_a_later_edition(self):
        self.assertNotIn("ended-band", self.page())
        self.edition(2026, "2026-12-13", extra=CARS)
        self.assertNotIn("ended-band", self.page("events/meet/2026/index.html"))

    def test_a_later_edition_without_a_page_links_the_event_page(self):
        self.edition(2026, "2026-12-13")
        self.assertIn('<a href="../../../events/meet/">Sun 13 Dec 2026</a>', self.band(self.page()))

    def test_a_later_edition_with_a_page_links_it(self):
        self.edition(2026, "2026-12-13", extra=CARS)
        self.assertIn('<a href="../../../events/meet/2026/">Sun 13 Dec 2026</a>', self.band(self.page()))

    def test_leads_read_as_designed(self):
        self.edition(2026, "2026-12-13")
        self.assertEqual(self.leads(self.page()),
                         ["This event has ended. Next date:", "This event has ended. Latest event:"])
        self.edition(2025, "2025-12-13", "2025-12-14", status="cancelled", extra=CARS)
        self.assertEqual(self.leads(self.page()), ["Next date:", "Latest event:"])

    def test_japanese_band_reads_in_japanese(self):
        self.edition(2026, "2026-12-13", extra='start_time: "10:00"\nend_time: "14:00"\n')
        html = self.page("ja/events/meet/2025/index.html")
        band = self.band(html)
        self.assertEqual(self.leads(html)[0], "この回は終了しました。次の開催：")
        self.assertIn(">2026年12月13日(日) 10:00〜14:00</a>", band)
        self.assertNotIn("Sun", band)

    def test_lead_and_latest_styles(self):
        css = (ROOT / "static" / "style.css").read_text(encoding="utf-8")
        self.assertRegex(css, r"\n\.ended-band \.coming-up-lead \{[^}]*margin-bottom: 8px;[^}]*color: #5C5C5C;")
        self.assertRegex(css, r"\n\.ended-band \.coming-up-latest \.leaf-day \{ background: #5C5C5C; \}")
        dark = re.search(r"@media \(prefers-color-scheme: dark\) \{(.*?)\n\}", css, re.S).group(1)
        self.assertRegex(dark, r"\.ended-band \.coming-up-lead \{ color: #A8A8A8; \}")
        self.assertRegex(dark, r"\.ended-band \.coming-up-latest \.leaf-day \{ background: #A8A8A8; \}")
