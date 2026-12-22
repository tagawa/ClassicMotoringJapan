"""The museums list page, /museums/ and /ja/museums/ (spec 4.13 and section 5)."""
import re
import unittest
from pathlib import Path

from helpers import build_site, NISSAN_LISTS, temp_dir, write_site
import build  # noqa: E402
import validate  # noqa: E402

# One word per prose field that no template contains, so each can be found or missed on a page.
MARKERS = {"summary_en": "Xylosummary", "visiting_en": "Xylovisiting", "admission_en": "Xyloadmission",
           "nearest_station": "Xylostation", "access_notes_en": "Xyloaccess"}


def museum_yaml(slug: str, name_en: str, prefecture: str, extra: str = "", markers: bool = False) -> str:
    prose = {key: f"{word} text." if markers else "Plain text." for key, word in MARKERS.items()}
    return (f"- slug: {slug}\n"
            f"  name_en: {name_en}\n"
            f"  official_url: https://www.{slug}.example.jp/visit/\n"
            f"  prefecture: {prefecture}\n"
            f"  street_address: 1-1 Test, Testville ({prefecture}テスト1-1)\n"
            f"  visiting_en: {prose['visiting_en']}\n"
            f"  admission_en: {prose['admission_en']}\n"
            f"  summary_en: {prose['summary_en']}\n"
            + (f"  nearest_station: {prose['nearest_station']}\n"
               f"  access_notes_en: {prose['access_notes_en']}\n" if markers else "")
            + "  last_verified: 2026-12-01\n" + extra)


# In file order Kochi, Aichi (Zeta), Ishikawa, Aichi (Alpha): the page must reorder them.
MUSEUMS = (museum_yaml("kochi-hall", "Kochi Hall", "Kochi", "  makes: [Lotus]\n")
           + museum_yaml("zeta-hall", "Zeta Hall", "Aichi", "  makes: [Datsun]\n")
           + museum_yaml("ishikawa-hall", "Ishikawa Hall", "Ishikawa")
           + museum_yaml("alpha-hall", "Alpha Hall", "Aichi",
                         "  name_ja: アルファ館\n  lat: 35.1700\n  lon: 137.0600\n  events: [meet-a]\n",
                         markers=True))


def write_museums(data: Path, text: str = MUSEUMS) -> None:
    (data / "museums.yml").write_text(text, encoding="utf-8")


class MuseumsSiteCase(unittest.TestCase):
    """Nissan's group (Datsun among it) has a page and Lotus does not (helpers.NISSAN_LISTS)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = temp_dir(cls)
        data = cls.tmp / "data"
        write_site(data, NISSAN_LISTS)
        write_museums(data)
        cls.out = cls.tmp / "site"
        build_site(data, cls.out)

    def page(self, rel: str) -> str:
        return (self.out / rel).read_text(encoding="utf-8")

    def section(self, rel: str, slug: str) -> str:
        html = self.page(rel)
        start = html.index(f'<h2 id="{slug}">')
        end = html.find("</section>", start)
        return html[start:end]


class OrderTests(MuseumsSiteCase):
    def test_prefecture_order_then_name_in_both_languages(self):
        for rel in ("museums/index.html", "ja/museums/index.html"):
            with self.subTest(page=rel):
                ids = re.findall(r'<h2 id="([a-z-]+)">', self.page(rel))
                self.assertEqual(ids, ["ishikawa-hall", "alpha-hall", "zeta-hall", "kochi-hall"])

    def test_no_lede_restating_the_heading(self):
        # The heading already says what the page holds (owner, 2026-12-05).
        for rel in ("museums/index.html", "ja/museums/index.html"):
            self.assertNotIn('class="lede"', self.page(rel), rel)

    def test_count_line_gives_the_number_of_museums(self):
        self.assertIn("4 museums, listed by prefecture from Hokkaido to Okinawa.", self.page("museums/index.html"))
        self.assertIn("4館。都道府県順（北海道から沖縄）に掲載。", self.page("ja/museums/index.html"))


class JapaneseProseTests(MuseumsSiteCase):
    def test_english_page_shows_every_prose_field(self):
        html = self.page("museums/index.html")
        for word in MARKERS.values():
            self.assertIn(word, html)

    def test_japanese_page_shows_none(self):
        html = self.page("ja/museums/index.html")
        for word in MARKERS.values():
            self.assertNotIn(word, html)

    def test_the_where_row_gives_the_prefecture_once(self):
        for where in re.findall(r"(?s)<dt>所在地</dt>\s*<dd>(.*?)(?:<br>|</dd>)", self.page("ja/museums/index.html")):
            self.assertRegex(where, "テスト1-1")

    def test_japanese_page_still_shows_name_prefecture_and_source(self):
        entry = self.section("ja/museums/index.html", "alpha-hall")
        self.assertIn("アルファ館", entry)
        self.assertIn("愛知県", entry)
        self.assertIn('href="https://www.alpha-hall.example.jp/visit/"', entry)


class EntryTests(MuseumsSiteCase):
    def test_source_row_names_the_domain_with_no_language(self):
        entry = self.section("museums/index.html", "alpha-hall")
        self.assertIn('<a href="https://www.alpha-hall.example.jp/visit/">alpha-hall.example.jp</a>', entry)
        self.assertNotIn("(Japanese)", entry)

    def test_rows_in_order(self):
        entry = self.section("museums/index.html", "alpha-hall")
        labels = re.findall(r"<dt>([^<]+)</dt>", entry)
        self.assertEqual(labels, ["Where", "Getting there", "Visiting", "Admission", "Events", "Source",
                                  "Last verified"])

    def test_japanese_rows(self):
        entry = self.section("ja/museums/index.html", "zeta-hall")
        self.assertEqual(re.findall(r"<dt>([^<]+)</dt>", entry), ["所在地", "メーカー", "情報元", "最終確認"])

    def test_map_only_with_coordinates(self):
        self.assertIn('class="venue-map"', self.section("museums/index.html", "alpha-hall"))
        self.assertNotIn('class="venue-map"', self.section("museums/index.html", "zeta-hall"))

    def test_events_link_to_event_pages(self):
        self.assertIn('<a href="../events/meet-a/">Meet A</a>', self.section("museums/index.html", "alpha-hall"))

    def test_a_make_with_a_group_page_links_to_it(self):
        self.assertIn('<a href="../cars/nissan/">Datsun</a>', self.section("museums/index.html", "zeta-hall"))

    def test_a_make_without_a_group_page_is_plain_text(self):
        entry = self.section("museums/index.html", "kochi-hall")
        self.assertIn("Lotus", entry)
        self.assertNotIn("cars/lotus", entry)


class LinksInTests(MuseumsSiteCase):
    def test_event_page_has_a_museum_row_after_organiser_and_before_source(self):
        for rel, label, target in (("events/meet-a/index.html", "Museum", "../../museums/#alpha-hall"),
                                   ("ja/events/meet-a/index.html", "博物館", "../../museums/#alpha-hall")):
            with self.subTest(page=rel):
                html = self.page(rel)
                labels = re.findall(r"<dt>([^<]+)</dt>", html)
                self.assertEqual(labels[labels.index(label) + 1], "情報元" if rel.startswith("ja") else "Source")
                self.assertEqual(html.count(f'href="{target}"'), 1)

    def test_an_event_in_no_museum_has_no_row(self):
        self.assertNotIn("museums/#", self.page("events/meet-b/index.html"))

    def test_make_page_links_its_museum(self):
        for rel in ("cars/nissan/index.html", "ja/cars/nissan/index.html"):
            with self.subTest(page=rel):
                self.assertEqual(len(re.findall(r'href="../../museums/#zeta-hall"', self.page(rel))), 1)

    def test_no_page_gets_a_link_from_a_make_without_a_group_page(self):
        for page in self.out.rglob("*.html"):
            if "museums" not in page.parts:
                self.assertNotIn("#kochi-hall", page.read_text(encoding="utf-8"), page)


class HeaderTests(MuseumsSiteCase):
    def nav(self, rel: str) -> str:
        html = self.page(rel)
        navs = re.findall(r'<nav class="header-links"[^>]*>(.*?)</nav>', html, re.S)
        self.assertEqual(len(navs), 1, rel)
        return navs[0]

    def test_every_page_links_its_languages_museums_page(self):
        pages = [p for p in self.out.rglob("*.html") if p.name != "404.html"]
        self.assertGreater(len(pages), 5)
        for page in pages:
            rel = page.relative_to(self.out)
            with self.subTest(page=str(rel)):
                href = re.search(r'<a class="site-nav" href="([^"]*museums/)"', self.nav(str(rel))).group(1)
                target = self.out / ("ja/" if rel.parts[0] == "ja" else "") / "museums/index.html"
                self.assertEqual((page.parent / href / "index.html").resolve(), target.resolve())

    def test_first_link_is_events_to_its_languages_home(self):
        for page in self.out.rglob("*.html"):
            rel = page.relative_to(self.out)
            with self.subTest(page=str(rel)):
                first = re.search(r'<a class="site-nav" href="([^"]*)"[^>]*>([^<]+)</a>', self.nav(str(rel)))
                ja = rel.parts[0] == "ja"
                self.assertEqual(first.group(2), "イベント" if ja else "Events")
                if rel.name == "404.html":
                    self.assertEqual(first.group(1), "/")
                    continue
                target = self.out / ("ja/" if ja else "") / "index.html"
                self.assertEqual((page.parent / first.group(1) / "index.html").resolve(), target.resolve())

    def test_about_and_404(self):
        self.assertIn('href="../museums/"', self.nav("about/index.html"))
        self.assertIn('href="/museums/"', self.nav("404.html"))

    def test_every_header_link_is_inside_the_nav(self):
        for rel in ("index.html", "ja/index.html", "about/index.html", "museums/index.html"):
            with self.subTest(page=rel):
                header = re.search(r'<header class="site-header">(.*?)</header>', self.page(rel), re.S).group(1)
                outside = re.sub(r'<nav class="header-links".*?</nav>', "", header, flags=re.S)
                self.assertEqual(re.findall(r"<a ", outside), ['<a '], "only the logo sits outside")

    def test_current_page_is_marked_and_nothing_else(self):
        expected = {"index.html": "Events", "ja/index.html": "イベント",
                    "cars/index.html": "Cars", "ja/cars/index.html": "車種",
                    "museums/index.html": "Museums", "ja/museums/index.html": "博物館"}
        for page in self.out.rglob("*.html"):
            rel = page.relative_to(self.out).as_posix()
            with self.subTest(page=rel):
                current = re.findall(r'<a [^>]*aria-current="page"[^>]*>([^<]+)</a>', self.nav(rel))
                self.assertEqual(current, [expected[rel]] if rel in expected else [])


class MachineFileTests(MuseumsSiteCase):
    def test_both_pages_in_sitemap(self):
        sitemap = self.page("sitemap.xml")
        for path in ("museums/", "ja/museums/"):
            self.assertIn(f"<loc>https://classicmotoringjapan.com/{path}</loc><lastmod>2026-12-01</lastmod>", sitemap)

    def test_each_page_lists_the_other_as_its_alternate(self):
        for rel in ("museums/index.html", "ja/museums/index.html"):
            html = self.page(rel)
            self.assertIn('<link rel="alternate" hreflang="en" href="https://classicmotoringjapan.com/museums/">', html)
            self.assertIn('<link rel="alternate" hreflang="ja" href="https://classicmotoringjapan.com/ja/museums/">', html)

    def test_listed_in_llms_txt(self):
        self.assertIn("(https://classicmotoringjapan.com/museums/)", self.page("llms.txt"))

    def test_not_in_the_feed_or_api(self):
        for rel in ("classic-car-events.ics", "api/events.json"):
            self.assertNotIn("Alpha Hall", self.page(rel))


class ValidationTests(unittest.TestCase):
    def refusal(self, museums: str) -> str:
        data = temp_dir(self) / "data"
        write_site(data, NISSAN_LISTS)
        write_museums(data, museums)
        with self.assertRaises(validate.ValidationError) as caught:
            build_site(data, data.parent / "site")
        return "\n".join(caught.exception.errors)

    def test_each_problem_fails_the_build_and_names_the_museum(self):
        good = museum_yaml("good-hall", "Good Hall", "Aichi")
        cases = {
            "unknown field": museum_yaml("bad-hall", "Bad Hall", "Aichi", "  driver: Someone\n"),
            "missing required field": museum_yaml("bad-hall", "Bad Hall", "Aichi").replace("  admission_en: Plain text.\n", ""),
            "lat and lon": museum_yaml("bad-hall", "Bad Hall", "Aichi", "  lat: 35.1\n"),
            "PREFECTURES_JA": museum_yaml("bad-hall", "Bad Hall", "Hyōgo"),
            "no event": museum_yaml("bad-hall", "Bad Hall", "Aichi", "  events: [no-such-event]\n"),
            "makes.yml": museum_yaml("bad-hall", "Bad Hall", "Aichi", "  makes: [Zastava]\n"),
            "listed twice": museum_yaml("bad-hall", "Bad Hall", "Aichi") + museum_yaml("bad-hall", "Bad Hall", "Kochi"),
        }
        for words, bad in cases.items():
            with self.subTest(problem=words):
                errors = self.refusal(good + bad)
                self.assertIn("bad-hall", errors)
                self.assertIn(words, errors)
                self.assertNotIn("good-hall", errors)

    def test_prose_rules_apply(self):
        errors = self.refusal(museum_yaml("bad-hall", "Bad Hall", "Aichi").replace(
            "summary_en: Plain text.", "summary_en: A collection worth a visit, in every color."))
        self.assertIn("worth a visit", errors)
        self.assertIn("colour", errors)

    def test_station_and_access_notes_are_capped_together(self):
        words = " ".join(["word"] * 40) + "."
        errors = self.refusal(museum_yaml("bad-hall", "Bad Hall", "Aichi",
                                          f"  nearest_station: {words}\n  access_notes_en: {words}\n"))
        self.assertIn("80 words together", errors)

    def test_no_file_builds_an_empty_page(self):
        data = temp_dir(self) / "data"
        write_site(data, NISSAN_LISTS)
        build_site(data, data.parent / "site")
        self.assertIn("0 museums", (data.parent / "site" / "museums" / "index.html").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
