"""Past events move under "Past" on page load, judged by Japan's date.

Needs Playwright with Chromium. Skipped when Playwright isn't installed, which is
the normal case here and on GitHub (see the README's local checks).
"""
import json
import re
import sys
import threading
import unittest
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import CARS, instance_yaml, real_site, temp_dir, write_event, write_instance  # noqa: E402
import build  # noqa: E402

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


def start_browser(cls) -> None:
    """Chromium for a test class, closed after it; the class is skipped where Chromium won't start."""
    try:
        cls.pw = sync_playwright().start()
        cls.addClassCleanup(cls.pw.stop)
        cls.browser = cls.pw.chromium.launch()
    except Exception as e:
        raise unittest.SkipTest(f"chromium unavailable: {e}")
    cls.addClassCleanup(cls.browser.close)


@unittest.skipIf(sync_playwright is None, "playwright not installed")
class PastEventsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = temp_dir(cls)
        data = cls.tmp / "data"
        write_event(data, "past-meet", name_en="Past Meet")
        write_instance(data, "past-meet", 2026, instance_yaml("past-meet", 2026, "2026-10-19", "2026-10-19"))
        write_event(data, "next-meet", name_en="Next Meet")
        write_instance(data, "next-meet", 2026, instance_yaml("next-meet", 2026, "2026-11-01", "2026-11-01"))
        build.build(data, cls.tmp / "site")
        cls.home = (cls.tmp / "site" / "index.html").as_uri()
        start_browser(cls)

    def sections_at(self, utc_instant: str) -> dict:
        ctx = self.browser.new_context(timezone_id="Europe/London")
        page = ctx.new_page()
        page.clock.set_fixed_time(utc_instant)
        page.goto(self.home)
        result = {
            "upcoming": page.locator("#upcoming-list a").all_inner_texts(),
            # textContent: Past is folded, and a closed details renders none of its text.
            "past": page.locator("#past-list a").all_text_contents(),
            "past_summary": page.locator("#past-show").text_content(),
            "past_visible": page.locator("#past").is_visible(),
            "heading": page.locator("#upcoming-h").inner_text(),
        }
        ctx.close()
        return result

    def test_moves_to_past_once_the_day_has_ended_in_japan(self):
        # 16:30 on 19 Oct in London is already 00:30 on 20 Oct in Japan.
        s = self.sections_at("2026-10-19T15:30:00Z")
        self.assertEqual(s["past"], ["Past Meet"])
        self.assertEqual(s["upcoming"], ["Next Meet"])
        self.assertTrue(s["past_visible"])
        self.assertEqual(s["past_summary"], "Show 1 event")

    def test_the_sorted_list_is_headed_upcoming(self):
        # The markup says Events, for a reader whose browser never runs the script.
        self.assertEqual(self.sections_at("2026-10-19T15:30:00Z")["heading"], "Upcoming")

    def test_stays_upcoming_until_midnight_in_japan(self):
        # 23:00 on 19 Oct in Japan: the event day is not over yet.
        s = self.sections_at("2026-10-19T14:00:00Z")
        self.assertEqual(s["upcoming"], ["Past Meet", "Next Meet"])
        self.assertEqual(s["past"], [])
        self.assertFalse(s["past_visible"])


@unittest.skipIf(sync_playwright is None, "playwright not installed")
class MonthSplitTest(unittest.TestCase):
    """A month heading follows its dates: into Past, out of Upcoming, or into both."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = temp_dir(cls)
        data = cls.tmp / "data"
        for slug, day in (("early", "2026-10-04"), ("late", "2026-10-25"), ("next", "2026-11-01")):
            write_event(data, slug, name_en=slug.capitalize())
            write_instance(data, slug, 2026, instance_yaml(slug, 2026, day, day))
        build.build(data, cls.tmp / "site")
        cls.home = (cls.tmp / "site" / "index.html").as_uri()
        start_browser(cls)

    def headings_at(self, utc_instant: str) -> dict:
        ctx = self.browser.new_context(timezone_id="Europe/London")
        page = ctx.new_page()
        page.clock.set_fixed_time(utc_instant)
        page.goto(self.home)
        result = {where: page.locator(f"#{where}-list h3").all_text_contents() for where in ("upcoming", "past")}
        result["past_events"] = page.locator("#past-list a").all_text_contents()
        ctx.close()
        return result

    def test_a_month_with_dates_on_both_sides_of_today_is_headed_in_both(self):
        s = self.headings_at("2026-10-10T03:00:00Z")
        self.assertEqual(s["upcoming"], ["October 2026", "November 2026"])
        self.assertEqual(s["past"], ["October 2026"])

    def test_a_month_left_with_no_dates_loses_its_upcoming_heading(self):
        s = self.headings_at("2026-10-28T03:00:00Z")
        self.assertEqual(s["upcoming"], ["November 2026"])
        self.assertEqual(s["past"], ["October 2026"])

    def test_past_runs_newest_first_by_month_and_by_date(self):
        s = self.headings_at("2026-11-02T03:00:00Z")
        self.assertEqual(s["past"], ["November 2026", "October 2026"])
        self.assertEqual(s["past_events"], ["Next", "Late", "Early"])


@unittest.skipIf(sync_playwright is None, "playwright not installed")
class WeekendAndTodayTest(unittest.TestCase):
    """The badge and the strip's Today mark, both judged by Japan's date."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = temp_dir(cls)
        data = cls.tmp / "data"
        # 2026-10-17 is a Saturday.
        for slug, start, end in (("friday", "2026-10-16", "2026-10-16"), ("sunday", "2026-10-18", "2026-10-18"),
                                 ("across", "2026-10-16", "2026-10-17"), ("monday", "2026-10-19", "2026-10-19"),
                                 ("later", "2026-10-25", "2026-10-25")):
            write_event(data, slug, name_en=slug.capitalize())
            write_instance(data, slug, 2026, instance_yaml(slug, 2026, start, end))
        build.build(data, cls.tmp / "site")
        cls.home = (cls.tmp / "site" / "index.html").as_uri()
        start_browser(cls)

    def at(self, utc_instant: str) -> dict:
        ctx = self.browser.new_context(timezone_id="Europe/London")
        page = ctx.new_page()
        page.clock.set_fixed_time(utc_instant)
        page.goto(self.home)
        result = {
            "badged": page.locator("#upcoming-list li[data-end]:has(.weekend) a").all_text_contents(),
            "today": page.locator("#years .chart-today").evaluate_all("els => els.map(el => el.style.left)"),
            "greyed": page.locator("#years i.past").count(),
        }
        ctx.close()
        return result

    def test_on_a_weekday_the_coming_weekend_is_badged(self):
        # Wednesday 14 Oct in Japan.
        self.assertEqual(self.at("2026-10-14T03:00:00Z")["badged"], ["Across", "Sunday"])

    def test_on_a_sunday_it_is_the_weekend_in_progress(self):
        # Sunday 18 Oct, 09:00 in Japan: Saturday's events have gone to Past, Sunday's stay badged.
        self.assertEqual(self.at("2026-10-18T00:00:00Z")["badged"], ["Sunday"])

    def test_on_a_monday_it_moves_on_to_the_next_one(self):
        self.assertEqual(self.at("2026-10-19T03:00:00Z")["badged"], ["Later"])

    def test_today_is_marked_where_the_build_would_put_that_date(self):
        # 17 Oct is day 290 of 365: 289 days in, as the bars are placed.
        self.assertEqual(self.at("2026-10-17T03:00:00Z")["today"], ["79.18%"])

    def test_bars_whose_last_day_has_passed_are_greyed(self):
        self.assertEqual(self.at("2026-10-17T15:30:00Z")["greyed"], 2)


@unittest.skipIf(sync_playwright is None, "playwright not installed")
class CalendarLinksTest(unittest.TestCase):
    """Add to calendar is offered until the edition's last day has ended in Japan."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = temp_dir(cls)
        data = cls.tmp / "data"
        write_event(data, "meet")
        write_instance(data, "meet", 2026, instance_yaml("meet", 2026, "2026-10-19", "2026-10-19"))
        build.build(data, cls.tmp / "site")
        cls.page = (cls.tmp / "site" / "events" / "meet" / "index.html").as_uri()
        start_browser(cls)

    def links_at(self, utc_instant: str) -> int:
        ctx = self.browser.new_context(timezone_id="Europe/London")
        page = ctx.new_page()
        page.clock.set_fixed_time(utc_instant)
        page.goto(self.page)
        count = page.locator(".calendar-links a").count()
        ctx.close()
        return count

    def test_offered_until_midnight_in_japan(self):
        # One pair, in the next-date block.
        self.assertEqual(self.links_at("2026-10-19T14:00:00Z"), 2)

    def test_gone_once_the_day_has_ended_in_japan(self):
        self.assertEqual(self.links_at("2026-10-19T15:30:00Z"), 0)


@unittest.skipIf(sync_playwright is None, "playwright not installed")
class YearStripTest(unittest.TestCase):
    """The strip shows this year and the ones ahead. Past years are the list's job, not its."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = temp_dir(cls)
        data = cls.tmp / "data"
        write_event(data, "meet")
        for year in (2025, 2026, 2027):
            write_instance(data, "meet", year,
                           instance_yaml("meet", year, f"{year}-05-10", f"{year}-05-10"))
        build.build(data, cls.tmp / "site")
        cls.home = (cls.tmp / "site" / "index.html").as_uri()
        start_browser(cls)

    def strip_at(self, utc_instant: str) -> dict:
        ctx = self.browser.new_context(timezone_id="Europe/London")
        page = ctx.new_page()
        page.clock.set_fixed_time(utc_instant)
        page.goto(self.home)
        result = {
            "years": page.locator("#years li[data-year]:visible").evaluate_all(
                "els => els.map(el => el.dataset.year)"),
            "strip_visible": page.locator("#years").is_visible(),
        }
        ctx.close()
        return result

    def test_a_past_year_drops_off_but_this_one_stays_all_year(self):
        # 1 Dec 2026: 2026 is still current even though its only event is long gone.
        s = self.strip_at("2026-12-01T03:00:00Z")
        self.assertEqual(s["years"], ["2026", "2027"])

    def test_the_new_year_moves_the_line_on_japan_time(self):
        # 16:30 on 31 Dec in London is already 01:30 on 1 Jan in Japan.
        s = self.strip_at("2026-12-31T15:30:00Z")
        self.assertEqual(s["years"], ["2027"])

    def test_a_strip_with_nothing_left_to_show_goes_away(self):
        s = self.strip_at("2028-01-02T03:00:00Z")
        self.assertEqual(s["years"], [])
        self.assertFalse(s["strip_visible"])



@unittest.skipIf(sync_playwright is None, "playwright not installed")
class NextDateTest(unittest.TestCase):
    """A make page splits its events by whether a date is still to come in Japan (spec section 5)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = temp_dir(cls)
        data = cls.tmp / "data"
        (data / "events").mkdir(parents=True)
        (data / "makes.yml").write_text("Nissan: JP\n", encoding="utf-8")
        later = {"bravo": [("2027", "2027-05-08", "2027-05-08", "confirmed")],
                 "charlie": [("2027", "2027-03-13", "2027-03-14", "confirmed")],
                 "echo": [("2027", "2027-02-01", "2027-02-01", "cancelled"),
                          ("2028", "2028-04-01", "2028-04-01", "confirmed")],
                 "foxtrot": [("2027", "2027-03-13", "2027-03-13", "confirmed")]}
        for slug in ("alpha", "bravo", "charlie", "delta", "echo", "foxtrot"):
            write_event(data, slug, name_en=slug.capitalize())
            day = "2026-03-14" if slug == "alpha" else "2026-05-10"
            write_instance(data, slug, 2026, instance_yaml(slug, 2026, day, day, extra=(
                f"list_as_of: {day[:8]}20\ncars:\n  - entry_no: \"1\"\n    make: Nissan\n    model: Skyline\n")))
            for stem, start, end, status in later.get(slug, []):
                write_instance(data, slug, stem, instance_yaml(slug, int(stem), start, end, status=status))
        build.build(data, cls.tmp / "site")
        cls.url = (cls.tmp / "site" / "cars" / "nissan" / "index.html").as_uri()
        start_browser(cls)

    def tables_at(self, utc_instant: str) -> dict:
        """Each heading's text and visibility, and each table's rows as (event, visible dates, cell count, last cell)."""
        ctx = self.browser.new_context(timezone_id="Europe/London")
        page = ctx.new_page()
        page.clock.set_fixed_time(utc_instant)
        page.goto(self.url)
        found = {}
        for key, box in (("next-dates", "dated-events"), ("no-date", "undated-events")):
            heading, wrap = page.locator(f"#{key}"), page.locator(f"#{box}")
            rows = [(tr.locator("a").first.inner_text(), tr.locator(".next-date:visible").all_inner_texts(),
                     tr.locator("th, td").count(), tr.locator("th, td").last.inner_text())
                    for tr in wrap.locator("tbody tr").all()]
            found[key] = (heading.inner_text() if heading.is_visible() else None, wrap.is_visible(), rows)
        ctx.close()
        return found

    def row(self, rows, name):
        return next(item for item in rows if item[0] == name)

    def test_first_table_holds_dated_events_soonest_first(self):
        heading, shown, rows = self.tables_at("2026-12-01T03:00:00Z")["next-dates"]
        self.assertEqual((heading, shown), ("Next dates", True))
        self.assertEqual([item[0] for item in rows], ["Charlie", "Foxtrot", "Bravo", "Echo"])

    def test_shows_first_date_not_ended(self):
        rows = self.tables_at("2026-12-01T03:00:00Z")["next-dates"][2]
        self.assertEqual(self.row(rows, "Bravo")[1:3], (["Sat 8 May 2027"], 3))
        self.assertEqual(self.row(rows, "Echo")[1:3], (["Sat 1 Apr 2028"], 3))

    def test_undated_events_move_to_second_table_a_to_z(self):
        heading, shown, rows = self.tables_at("2026-12-01T03:00:00Z")["no-date"]
        self.assertEqual((heading, shown), ("No date announced yet", True))
        # Their Next date cell is gone, matching the second table's two columns, and the latest list stays.
        self.assertEqual(rows, [("Alpha", [], 2, "1 in 2026"), ("Delta", [], 2, "1 in 2026")])

    def test_same_next_date_keeps_a_to_z(self):
        # Passes without the script too, since the build's order is A to Z: a guard on the final order.
        names = [item[0] for item in self.tables_at("2026-12-01T03:00:00Z")["next-dates"][2]]
        self.assertLess(names.index("Charlie"), names.index("Foxtrot"))

    def test_still_shown_on_last_day_in_japan(self):
        # 23:30 on 14 March in Japan: Charlie's second day is still running.
        rows = self.tables_at("2027-03-14T14:30:00Z")["next-dates"][2]
        self.assertEqual(self.row(rows, "Charlie")[1:3], (["Sat 13 to Sun 14 Mar 2027"], 3))

    def test_date_drops_once_ended_in_japan(self):
        # 00:30 on 15 March in Japan.
        tables = self.tables_at("2027-03-14T15:30:00Z")
        self.assertEqual([item[0] for item in tables["next-dates"][2]], ["Bravo", "Echo"])
        self.assertEqual([item[0] for item in tables["no-date"][2]], ["Alpha", "Charlie", "Delta", "Foxtrot"])

    def test_every_event_dated_leaves_second_table_hidden(self):
        # 1 March 2026: every event's 2026 date is still to come.
        tables = self.tables_at("2026-03-01T03:00:00Z")
        self.assertEqual(len(tables["next-dates"][2]), 6)
        self.assertEqual(tables["no-date"][:2], (None, False))

    def test_no_event_dated_hides_first_table(self):
        # After Echo's 2028 date, nothing is left to come.
        tables = self.tables_at("2028-05-01T03:00:00Z")
        self.assertEqual(tables["next-dates"][:2], (None, False))
        self.assertEqual(tables["no-date"][:2], ("No date announced yet", True))
        self.assertEqual(len(tables["no-date"][2]), 6)


@unittest.skipIf(sync_playwright is None, "playwright not installed")
class EndedBandBrowserTest(unittest.TestCase):
    """A past edition's band shows once that edition has ended in Japan, pointing on (spec 4.5)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = temp_dir(cls)
        data = cls.tmp / "data"
        editions = {
            "soon-meet": [(2025, "2025-12-13", "2025-12-14", "confirmed"), (2026, "2026-12-13", None, "confirmed"),
                          (2027, "2027-12-12", None, "tentative")],
            "all-run": [(2024, "2024-11-23", None, "confirmed"), (2025, "2025-11-22", None, "confirmed"),
                        (2026, "2026-11-21", None, "confirmed")],
            "skip-cancelled": [(2025, "2025-05-10", None, "confirmed"), (2026, "2026-05-09", None, "cancelled"),
                               (2027, "2027-05-08", None, "confirmed")],
            "cancelled-self": [(2025, "2025-05-10", None, "cancelled"), (2026, "2026-05-09", None, "confirmed")],
        }
        for slug, eds in editions.items():
            write_event(data, slug)
            for n, (year, start, end, status) in enumerate(eds):
                # The first edition gets a page of its own; that page is the one under test.
                write_instance(data, slug, year, instance_yaml(slug, year, start, end or start, status=status,
                                                               extra=CARS if n == 0 else ""))
        build.build(data, cls.tmp / "site")
        start_browser(cls)

    def shown(self, slug: str, utc_instant: str, javascript: bool = True, home: str = "") -> dict:
        ctx = self.browser.new_context(timezone_id="Europe/London", java_script_enabled=javascript)
        page = ctx.new_page()
        page.clock.set_fixed_time(utc_instant)
        stem = 2024 if slug == "all-run" else 2025
        page.goto((self.tmp / "site" / f"{home}events/{slug}/{stem}/index.html").as_uri())
        leaf = page.locator(".ended-band .coming-up-item:visible .leaf-day")
        result = {
            "band": page.locator(".ended-band").is_visible(),
            "lead": page.locator(".ended-band .coming-up-lead:visible").all_inner_texts(),
            "items": [i.get_attribute("data-ends") for i in page.locator(".ended-band .coming-up-item:visible").all()],
            "status": page.locator(".ended-band .coming-up-item:visible .coming-up-status").all_inner_texts(),
            "leaf_bg": leaf.evaluate("el => getComputedStyle(el).backgroundColor") if leaf.count() else None,
            "steps": page.locator(".edition-steps").is_visible(),
        }
        ctx.close()
        return result

    def test_hidden_before_the_edition_has_ended(self):
        self.assertFalse(self.shown("soon-meet", "2025-12-10T03:00:00Z")["band"])

    def test_waits_for_the_last_day_of_a_multi_day_edition(self):
        # 00:30 on the 14th in Japan, then 23:00 on the 14th, then 00:30 on the 15th.
        self.assertFalse(self.shown("soon-meet", "2025-12-13T15:30:00Z")["band"])
        self.assertFalse(self.shown("soon-meet", "2025-12-14T14:00:00Z")["band"])
        shown = self.shown("soon-meet", "2025-12-14T15:30:00Z")
        self.assertEqual((shown["band"], shown["items"], shown["lead"]),
                         (True, ["2026-12-13"], ["This event has ended. Next date:"]))

    def test_moves_on_to_the_first_not_ended(self):
        shown = self.shown("soon-meet", "2026-12-14T03:00:00Z")
        self.assertEqual((shown["items"], shown["status"]), (["2027-12-12"], ["Not confirmed"]))

    def test_latest_once_every_later_edition_has_run(self):
        shown = self.shown("all-run", "2026-12-10T03:00:00Z")
        self.assertEqual((shown["items"], shown["lead"], shown["status"], shown["leaf_bg"]),
                         (["2026-11-21"], ["This event has ended. Latest event:"], ["Held"], "rgb(92, 92, 92)"))

    def test_an_upcoming_next_date_keeps_the_brand_red_leaf(self):
        # The control for the grey leaf above: the colour check can fail.
        self.assertEqual(self.shown("all-run", "2025-11-01T03:00:00Z")["leaf_bg"], "rgb(140, 28, 36)")

    def test_a_cancelled_later_edition_is_skipped(self):
        self.assertEqual(self.shown("skip-cancelled", "2026-01-01T03:00:00Z")["items"], ["2027-05-08"])

    def test_a_cancelled_page_leaves_out_has_ended(self):
        self.assertEqual(self.shown("cancelled-self", "2025-06-01T03:00:00Z")["lead"], ["Next date:"])

    def test_japanese_lead(self):
        self.assertEqual(self.shown("soon-meet", "2025-12-20T03:00:00Z", home="ja/")["lead"],
                         ["この回は終了しました。次の開催："])

    def test_no_band_without_javascript(self):
        shown = self.shown("soon-meet", "2026-01-01T03:00:00Z", javascript=False)
        self.assertEqual((shown["band"], shown["steps"]), (False, True))


class CarsIndexWidthTest(unittest.TestCase):
    """The /cars/ table fits a 320px phone without sideways scrolling."""

    @classmethod
    def setUpClass(cls):
        # The real data, since its longest make names are what could overflow.
        cls.site = real_site(fathom=True)
        start_browser(cls)

    def test_table_box_does_not_scroll_at_320px(self):
        page = self.browser.new_page(viewport={"width": 320, "height": 800})
        page.goto((self.site / "cars" / "index.html").as_uri())
        box = page.locator(".table-wrap").first
        rows = page.locator(".table-wrap tbody tr").count()
        thumbs = page.locator(".table-wrap .make-thumb").count()
        scroll, client = box.evaluate("el => [el.scrollWidth, el.clientWidth]")
        page.close()
        self.assertGreater(rows, 50, "expected the real list of makes")
        self.assertGreater(thumbs, 0, "expected a make's thumbnail, the widest thing a make cell can hold")
        self.assertLessEqual(scroll, client)


# Each status cell's word against its dot or cross: true where the word starts below the
# mark's bottom edge, which is a status split across two lines.
SPLIT_STATUSES = """() => {
  var cells = document.querySelectorAll('.dates-table .status'), split = [];
  for (var i = 0; i < cells.length; i++) {
    var mark = cells[i].firstElementChild, word = document.createRange();
    word.setStartAfter(mark);
    word.setEnd(cells[i], cells[i].childNodes.length);
    if (word.getBoundingClientRect().top >= mark.getBoundingClientRect().bottom) split.push(cells[i].textContent);
  }
  return split;
}"""

OVERFLOW = """() => {
  var wrap = document.querySelector('.dates-table').parentNode, root = document.documentElement;
  return [root.scrollWidth - root.clientWidth, wrap.scrollWidth - wrap.clientWidth];
}"""


@unittest.skipIf(sync_playwright is None, "playwright not installed")
class DatesTableLayoutTest(unittest.TestCase):
    """Below 620px the event page's Dates table stacks each event; wider, it stays a table."""

    # SHCC's table, stacked at 390px with the status on the name's line. The sandbox measured
    # 887px with a stand-in font.
    HEIGHT_LIMIT = 950

    @classmethod
    def setUpClass(cls):
        # The real data: SHCC's long rows are what the layout was measured on.
        cls.site = real_site(fathom=True)
        cls.shcc = (cls.site / "events" / "shcc" / "index.html").as_uri()
        start_browser(cls)

    def open(self, width: int, style: str = ""):
        page = self.browser.new_page(viewport={"width": width, "height": 800})
        page.goto(self.shcc)
        if style:
            page.add_style_tag(content=style)
        self.addCleanup(page.close)
        return page

    def test_no_status_splits_from_its_dot_on_a_phone(self):
        self.assertEqual(self.open(390).evaluate(SPLIT_STATUSES), [])

    def test_the_split_check_fires_on_a_wrapped_status(self):
        page = self.open(390, ".dates-table .status { display: block; width: 40px; white-space: normal; }")
        self.assertGreater(len(page.evaluate(SPLIT_STATUSES)), 0)

    def test_nothing_scrolls_sideways_on_a_phone(self):
        self.assertEqual(self.open(390).evaluate(OVERFLOW), [0, 0])

    def test_the_overflow_check_fires_on_a_wide_table(self):
        page = self.open(390, ".dates-table { width: 1000px; display: table; }")
        self.assertGreater(page.evaluate(OVERFLOW)[1], 0)

    def test_the_stacked_table_is_under_its_height_limit(self):
        height = self.open(390).evaluate("() => document.querySelector('.dates-table').getBoundingClientRect().height")
        self.assertLessEqual(height, self.HEIGHT_LIMIT)

    def test_each_status_sits_on_its_event_name_line_on_a_phone(self):
        tops = self.open(390).evaluate("""() => {
          var rows = document.querySelectorAll('.dates-table tbody tr'), tops = [];
          for (var i = 0; i < rows.length; i++) {
            tops.push([rows[i].querySelector('.edition').getBoundingClientRect().top,
                       rows[i].querySelector('.status').getBoundingClientRect().top]);
          }
          return tops;
        }""")
        self.assertGreater(len(tops), 5)
        for name, status in tops:
            self.assertLessEqual(abs(name - status), 4)

    def test_it_stays_a_table_on_a_wide_screen(self):
        shown = self.open(1280).evaluate(
            "() => Array.prototype.map.call(document.querySelectorAll('.dates-table td'),"
            " function (td) { return getComputedStyle(td).display; })")
        self.assertGreater(len(shown), 10)
        self.assertEqual(set(shown), {"table-cell"})


@unittest.skipIf(sync_playwright is None, "playwright not installed")
class GreyWhenGoneTest(unittest.TestCase):
    """Once an event has run, its Held dot and its home-page map dot turn the muted colour."""

    BRAND = {"light": "rgb(140, 28, 36)", "dark": "rgb(208, 99, 106)"}
    MUTED = {"light": "rgb(92, 92, 92)", "dark": "rgb(168, 168, 168)"}

    @classmethod
    def setUpClass(cls):
        cls.tmp = temp_dir(cls)
        data = cls.tmp / "data"
        write_event(data, "meet", name_en="Meet", extra="lat: 34.9756\nlon: 138.3828\n")
        # An entry list gives the edition a page of its own, whose When row also turns Held.
        write_instance(data, "meet", 2026, instance_yaml("meet", 2026, "2026-10-19", "2026-10-19", extra=(
            'list_as_of: 2026-09-15\ncars:\n  - entry_no: "01"\n    make: Test\n    model: Car\n')))
        build.build(data, cls.tmp / "site")
        cls.site = cls.tmp / "site"
        start_browser(cls)

    def open(self, path: str, utc_instant: str, scheme: str):
        ctx = self.browser.new_context(timezone_id="Europe/London", color_scheme=scheme)
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        page.clock.set_fixed_time(utc_instant)
        page.goto((self.site / path).as_uri())
        return page

    def status(self, utc_instant: str, scheme: str) -> tuple:
        page = self.open("events/meet/index.html", utc_instant, scheme)
        return page.evaluate("""() => {
          var cell = document.querySelector('.dates-table .status');
          return [cell.className, getComputedStyle(cell.querySelector('.dot')).backgroundColor];
        }""")

    def test_a_held_dot_is_muted_and_a_coming_one_brand_red(self):
        for scheme in ("light", "dark"):
            with self.subTest(scheme=scheme):
                # 00:30 on 20 Oct in Japan: the day has ended.
                self.assertEqual(self.status("2026-10-19T15:30:00Z", scheme), ["status held", self.MUTED[scheme]])
                self.assertEqual(self.status("2026-10-19T14:00:00Z", scheme), ["status", self.BRAND[scheme]])

    def test_the_edition_pages_when_row_turns_held(self):
        for scheme in ("light", "dark"):
            with self.subTest(scheme=scheme):
                for instant, word, colour in (("2026-10-19T15:30:00Z", "Held", self.MUTED[scheme]),
                                              ("2026-10-19T14:00:00Z", "Confirmed", self.BRAND[scheme])):
                    page = self.open("events/meet/2026/index.html", instant, scheme)
                    found = page.evaluate("""() => {
                      var status = document.querySelector('.facts .edition-status');
                      return [status.textContent, getComputedStyle(status.querySelector('.dot')).backgroundColor];
                    }""")
                    self.assertEqual(found, [word, colour])

    def test_a_past_map_dot_on_the_home_page_is_muted(self):
        for scheme in ("light", "dark"):
            with self.subTest(scheme=scheme):
                page = self.open("index.html", "2026-10-19T15:30:00Z", scheme)
                fill = page.evaluate("() => getComputedStyle(document.querySelector('#past-list .venue-map circle')).fill")
                self.assertEqual(fill, self.MUTED[scheme])
                page = self.open("index.html", "2026-10-19T14:00:00Z", scheme)
                fill = page.evaluate("() => getComputedStyle(document.querySelector('#upcoming-list .venue-map circle')).fill")
                self.assertEqual(fill, self.BRAND[scheme])


@unittest.skipIf(sync_playwright is None, "playwright not installed")
class VideoPlayedTest(unittest.TestCase):
    """A click inside an embed never reaches the page, so the edition page counts the
    window losing focus to an embed's iframe: once per player per page load."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = temp_dir(cls)
        data = cls.tmp / "data"
        write_event(data, "meet")
        videos = ("videos:\n  - youtube_id: t3UUnZ7g5P0\n    label_en: Day 1\n"
                  "  - youtube_id: fIJCC_4IcE0\n    label_en: Day 2\n")
        write_instance(data, "meet", 2025, instance_yaml("meet", 2025, "2025-10-18", "2025-10-18", extra=videos))
        build.build(data, cls.tmp / "site")
        cls.page = (cls.tmp / "site" / "events" / "meet" / "2025" / "index.html").as_uri()
        start_browser(cls)

    def setUp(self):
        ctx = self.browser.new_context()
        self.addCleanup(ctx.close)
        # No network: a blank player stands in for YouTube, and Fathom's own script never
        # loads, so the stub below is what the page reports to.
        ctx.route("**/*youtube-nocookie.com/**", lambda route: route.fulfill(body="<html><body></body></html>",
                                                                          content_type="text/html"))
        ctx.route("**/cdn.usefathom.com/**", lambda route: route.abort())
        ctx.add_init_script("window.sent = []; window.fathom = { trackEvent: function (n) { window.sent.push(n); } };")
        self.p = ctx.new_page()
        self.p.goto(self.page)

    def focus_player(self, index: int) -> list:
        self.p.locator(".video-frame iframe").nth(index).focus()
        self.p.wait_for_timeout(50)
        return self.p.evaluate("window.sent")

    def back_to_page(self):
        self.p.locator("h1").click()
        self.p.wait_for_timeout(50)

    def test_focusing_a_player_sends_video_played_once(self):
        self.assertEqual(self.focus_player(0), ["Video played"])

    def test_focusing_the_same_player_again_sends_nothing_more(self):
        self.focus_player(0)
        self.back_to_page()
        self.assertEqual(self.focus_player(0), ["Video played"])

    def test_each_player_counts_once(self):
        self.focus_player(0)
        self.back_to_page()
        self.assertEqual(self.focus_player(1), ["Video played", "Video played"])

    def test_the_main_event_page_reports_its_own_name_once(self):
        self.p.goto(self.page.replace("/2025/index.html", "/index.html"))
        self.assertEqual(self.focus_player(0), ["Video played: Event"])
        self.back_to_page()
        self.assertEqual(self.focus_player(0), ["Video played: Event"])

    def test_nothing_is_sent_without_a_player_taking_focus(self):
        self.back_to_page()
        self.assertEqual(self.p.evaluate("window.sent"), [])


@unittest.skipIf(sync_playwright is None, "playwright not installed")
class HeroFileChoiceTest(unittest.TestCase):
    """Spec 4.10: the file the browser picks, given the hero's srcset and sizes."""

    @classmethod
    def setUpClass(cls):
        from test_photos import OWN_PHOTO, write_photo
        cls.tmp = temp_dir(cls)
        data = cls.tmp / "data"
        write_event(data, "own", name_en="Own Meet", extra=OWN_PHOTO)
        write_photo(data, "own", size=(2000, 1000))
        build.build(data, cls.tmp / "site")
        cls.url = (cls.tmp / "site" / "events" / "own" / "index.html").as_uri()
        start_browser(cls)

    def chosen(self, width: int, scale: int) -> str:
        # A fresh context each time, so no file is already in the cache to sway the choice.
        ctx = self.browser.new_context(viewport={"width": width, "height": 844}, device_scale_factor=scale)
        page = ctx.new_page()
        page.goto(self.url)
        page.wait_for_function("document.querySelector('.hero img').complete")
        src = page.eval_on_selector(".hero img", "img => img.currentSrc")
        ctx.close()
        return src.rsplit("/", 1)[1]

    def test_each_screen_gets_the_smallest_webp_wide_enough(self):
        for width, scale, name in ((390, 3, "own-1080.webp"), (390, 2, "own-720.webp"),
                                   (1280, 1, "own-720.webp"), (1280, 2, "own-1440.webp")):
            with self.subTest(width=width, scale=scale):
                self.assertEqual(self.chosen(width, scale), name)


@unittest.skipIf(sync_playwright is None, "playwright not installed")
class MakePagePhotosTest(unittest.TestCase):
    """Spec 4.12: a make page's photos under "Photos", one per row on a phone, two from 632px."""

    @classmethod
    def setUpClass(cls):
        from test_photos import write_grid_site
        cls.tmp = temp_dir(cls)
        write_grid_site(cls.tmp / "data")
        build.build(cls.tmp / "data", cls.tmp / "site")
        cls.url = (cls.tmp / "site" / "cars" / "nissan" / "index.html").as_uri()
        start_browser(cls)

    def open(self, width: int, scale: int = 1):
        # A fresh context each time, so no file is already in the cache to sway the choice.
        ctx = self.browser.new_context(viewport={"width": width, "height": 844}, device_scale_factor=scale)
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        page.goto(self.url)
        return page

    def boxes(self, width: int) -> list[tuple[int, int, int]]:
        """Each figure's left, top and width under "Photos"."""
        page = self.open(width)
        # The fixture has two there; a copy of the first makes a lone last one on a desktop.
        page.evaluate("() => { var f = document.querySelector('.photos .photo');"
                      " f.parentNode.appendChild(f.cloneNode(true)); }")
        return [tuple(round(v) for v in b) for b in page.eval_on_selector_all(
            ".photos .photo", "fs => fs.map(f => { var r = f.getBoundingClientRect(); return [r.left, r.top, r.width]; })")]

    def test_one_per_row_on_a_phone(self):
        boxes = self.boxes(390)
        self.assertEqual(len(boxes), 3)
        self.assertEqual({w for _, _, w in boxes}, {358})
        self.assertEqual(len({top for _, top, _ in boxes}), 3)

    def test_two_per_row_on_a_desktop_and_a_lone_last_photo_keeps_their_width(self):
        (l1, t1, w1), (l2, t2, w2), (l3, t3, w3) = self.boxes(1280)
        self.assertEqual((w1, w2, w3), (348, 348, 348))
        self.assertEqual(t1, t2)
        self.assertGreater(t3, t1)
        self.assertEqual(l3, l1)

    def test_no_sideways_scroll_at_320px(self):
        page = self.open(320)
        self.assertLessEqual(*page.evaluate(
            "() => [document.documentElement.scrollWidth, document.documentElement.clientWidth]"))

    def chosen(self, width: int, scale: int) -> str:
        page = self.open(width, scale)
        img = page.locator(".photos img").first
        img.scroll_into_view_if_needed()
        page.wait_for_function("(() => { var i = document.querySelector('.photos img');"
                               " return i.complete && i.currentSrc; })()")
        return img.evaluate("img => img.currentSrc").rsplit("/", 1)[1]

    def test_each_screen_gets_the_smallest_webp_wide_enough(self):
        for width, scale, name in ((390, 3, "datsun-two-grid-1080.webp"), (390, 2, "datsun-two-grid-720.webp"),
                                   (1280, 2, "datsun-two-grid-720.webp"), (1280, 1, "datsun-two-grid-360.webp")):
            with self.subTest(width=width, scale=scale):
                self.assertEqual(self.chosen(width, scale), name)


if __name__ == "__main__":
    unittest.main()


@unittest.skipIf(sync_playwright is None, "playwright not installed")
class ComingUpBrowserTest(unittest.TestCase):
    """The event page's next-date block shows the first edition not ended in Japan (spec 5)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = temp_dir(cls)
        data = cls.tmp / "data"
        editions = {
            "soon-meet": [(2026, "2026-12-13", "confirmed"), (2027, "2027-04-01", "confirmed")],
            "cancelled-next": [(2025, "2025-05-10", "confirmed"), (2026, "2026-11-01", "cancelled"),
                               (2027, "2027-05-09", "confirmed")],
            "cancelled-last": [(2024, "2024-05-11", "confirmed"), (2025, "2025-05-10", "confirmed"),
                               (2026, "2026-05-10", "cancelled")],
        }
        for slug, eds in editions.items():
            write_event(data, slug)
            for year, day, status in eds:
                write_instance(data, slug, year, instance_yaml(slug, year, day, day, status=status))
        build.build(data, cls.tmp / "site")
        start_browser(cls)

    def shown(self, slug: str, utc_instant: str | None, javascript: bool = True) -> dict:
        ctx = self.browser.new_context(timezone_id="Europe/London", java_script_enabled=javascript)
        page = ctx.new_page()
        if utc_instant:
            page.clock.set_fixed_time(utc_instant)
        page.goto((self.tmp / "site" / "events" / slug / "index.html").as_uri())
        result = {
            "items": [item.get_attribute("data-ends") for item in page.locator(".coming-up-item:visible").all()],
            "status": page.locator(".coming-up-item:visible .coming-up-status").all_inner_texts(),
            "none": page.locator(".coming-up-none").is_visible(),
            "held": page.locator(".last-held:visible").all_inner_texts(),
        }
        ctx.close()
        return result

    def test_shows_first_edition_not_ended(self):
        self.assertEqual(self.shown("soon-meet", "2026-12-10T03:00:00Z")["items"], ["2026-12-13"])

    def test_still_shown_on_its_last_day_in_japan(self):
        # 23:00 on the 13th in Japan, then 00:30 on the 14th.
        self.assertEqual(self.shown("soon-meet", "2026-12-13T14:00:00Z")["items"], ["2026-12-13"])
        self.assertEqual(self.shown("soon-meet", "2026-12-13T15:30:00Z")["items"], ["2027-04-01"])

    def test_cancelled_next_edition_is_shown_as_cancelled(self):
        shown = self.shown("cancelled-next", "2026-10-01T03:00:00Z")
        self.assertEqual((shown["items"], shown["status"]), (["2026-11-01"], ["Cancelled"]))

    def test_not_announced_names_last_edition_held(self):
        shown = self.shown("cancelled-last", "2026-12-01T03:00:00Z")
        self.assertEqual((shown["items"], shown["none"]), ([], True))
        self.assertEqual(shown["held"], ["Last held Sat 10 May 2025"])

    def test_without_javascript_the_latest_edition_shows(self):
        shown = self.shown("cancelled-next", None, javascript=False)
        self.assertEqual((shown["items"], shown["none"]), (["2027-05-09"], False))


@unittest.skipIf(sync_playwright is None, "playwright not installed")
class MonthLinksTest(unittest.TestCase):
    """The home page's month links follow the months the script leaves under Upcoming (spec 5)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = temp_dir(cls)
        data = cls.tmp / "data"
        for slug, year, day in (("early", 2026, "2026-12-06"), ("late", 2026, "2026-12-27"), ("new-year", 2027, "2027-01-10")):
            write_event(data, slug)
            write_instance(data, slug, year, instance_yaml(slug, year, day, day))
        build.build(data, cls.tmp / "site")
        start_browser(cls)

    def links_at(self, utc_instant: str) -> dict:
        ctx = self.browser.new_context(timezone_id="Europe/London")
        page = ctx.new_page()
        page.clock.set_fixed_time(utc_instant)
        page.goto((self.tmp / "site" / "index.html").as_uri())
        found = page.evaluate("""() => {
          var out = {links: [], duplicates: []}, seen = {};
          var items = document.querySelectorAll('.month-links li');
          for (var i = 0; i < items.length; i++) {
            if (!items[i].hidden) out.links.push([items[i].querySelector('a').textContent,
                                                  items[i].querySelector('.count').textContent]);
          }
          var ids = document.querySelectorAll('[id]');
          for (var j = 0; j < ids.length; j++) {
            if (seen[ids[j].id]) out.duplicates.push(ids[j].id);
            seen[ids[j].id] = true;
          }
          return out;
        }""")
        ctx.close()
        return found

    def test_a_month_split_by_today_counts_what_is_left(self):
        found = self.links_at("2026-12-20T03:00:00Z")
        self.assertEqual(found["links"], [["Dec 2026", "1"], ["Jan 2027", "1"], ["Past events", "1"]])
        # December is headed in both lists: the copy must not take the heading's id.
        self.assertEqual(found["duplicates"], [])

    def test_a_month_gone_by_loses_its_link(self):
        self.assertEqual(self.links_at("2027-01-01T03:00:00Z")["links"], [["Jan 2027", "1"], ["Past events", "2"]])

    def test_before_anything_has_passed_there_is_no_past_link(self):
        self.assertEqual(self.links_at("2026-12-01T03:00:00Z")["links"], [["Dec 2026", "2"], ["Jan 2027", "1"]])


# Rows that have wrapped past two lines. Two lines plus the 8px top and bottom padding and the
# 1px border measure 68px; the bar is half a line above that, so rounding cannot cross it. Rows of the Dates table that are not calendar links, or of the
# route tables, by the selector given.
LONG_ROWS = """(selector) => {
  var rows = document.querySelectorAll(selector), long = [];
  for (var i = 0; i < rows.length; i++) {
    var cell = rows[i].querySelector('th, td');
    var line = parseFloat(getComputedStyle(cell).lineHeight);
    if (rows[i].getBoundingClientRect().height > 2.5 * line + 17) long.push(rows[i].textContent.replace(/\\s+/g, ' ').slice(0, 40));
  }
  return long;
}"""
DATES_ROWS = ".dates-table tbody tr"
STYLESHEET = Path(__file__).resolve().parent.parent / "static" / "style.css"


def media_block(marker: str) -> tuple[int, str]:
    """The width and the rules of the media query that follows the comment starting with marker."""
    found = re.search(r"(?s)/\* " + re.escape(marker) + r".*?\*/\s*@media \(min-width: (\d+)px\) \{\n(.*?)\n\}",
                      STYLESHEET.read_text(encoding="utf-8"))
    return int(found.group(1)), found.group(2)


@unittest.skipIf(sync_playwright is None, "playwright not installed")
class SideColumnLayoutTest(unittest.TestCase):
    """The side column sits beside the main one from the first window where the Dates table still fits (spec 6.5)."""

    MARKER = "Side column beside the main one"

    @classmethod
    def setUpClass(cls):
        # The real data: SHCC's six-edition table is what the Dates table's widths were measured on.
        cls.site = real_site(fathom=True)
        start_browser(cls)

    def open(self, width: int, path: str = "events/shcc/index.html", style: str = ""):
        page = self.browser.new_page(viewport={"width": width, "height": 800})
        self.addCleanup(page.close)
        page.goto((self.site / path).as_uri())
        if style:
            page.add_style_tag(content=style)
        return page

    def box(self, page, selector: str) -> dict:
        return page.locator(selector).first.bounding_box()

    def test_breakpoint_sweep(self):
        width, rules = media_block(self.MARKER)
        # Check the check: a phone's stacked table has rows past two lines.
        self.assertGreater(len(self.open(400).evaluate(LONG_ROWS, DATES_ROWS)), 0)
        first = next((w for w in range(700, 1201, 10)
                      if not self.open(w, style=rules).evaluate(LONG_ROWS, DATES_ROWS)), None)
        self.assertIsNotNone(first, "no window from 700 to 1200 fits the Dates table beside the side column")
        self.assertEqual(width, first)
        # And with the stylesheet as it is, no wider window breaks it either.
        for w in range(width, 1201, 20):
            with self.subTest(width=w):
                self.assertEqual(self.open(w).evaluate(LONG_ROWS, DATES_ROWS), [])

    def test_stacked_below_the_breakpoint(self):
        page = self.open(media_block(self.MARKER)[0] - 1)
        self.assertLessEqual(self.box(page, ".page-side")["y"] + self.box(page, ".page-side")["height"],
                             self.box(page, ".page-main")["y"] + 1)

    def test_side_by_side_from_the_breakpoint(self):
        page = self.open(media_block(self.MARKER)[0])
        main, side = self.box(page, ".page-main"), self.box(page, ".page-side")
        self.assertGreaterEqual(side["x"], main["x"] + main["width"] + 48 - 1)
        self.assertEqual(page.evaluate(OVERFLOW)[0], 0)

    def test_frame_stops_at_1104(self):
        page = self.open(1600)
        inner = page.evaluate("() => { var m = document.querySelector('main'), s = getComputedStyle(m);"
                              " return m.clientWidth - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight); }")
        self.assertEqual(inner, 1104)
        self.assertEqual(self.box(page, ".page-side")["width"], 336)

    def test_side_stays_in_view(self):
        page = self.open(1280)
        page.locator("h2", has_text="Visiting").scroll_into_view_if_needed()
        self.assertAlmostEqual(self.box(page, ".page-side")["y"], 16, delta=1)

    def test_text_keeps_its_measure(self):
        page = self.open(1600)
        widths = page.evaluate("() => Array.prototype.map.call(document.querySelectorAll('main p, main h1'),"
                               " function (p) { return p.getBoundingClientRect().width; })")
        self.assertGreater(len(widths), 3)
        self.assertLessEqual(max(widths), 720)

    def test_page_without_side_column_starts_at_frame_edge(self):
        page = self.open(1600, "about/index.html")
        self.assertEqual(self.box(page, "main h1")["x"], self.box(page, ".brand")["x"])
        self.assertLessEqual(self.box(page, "main p")["width"], 720)


# Each route table row's height, by its index across the page.
ROUTE_HEIGHTS = """() => Array.prototype.map.call(document.querySelectorAll('.route-timetable tbody tr'), function (r) {
  return [r.getBoundingClientRect().height, parseFloat(getComputedStyle(r.querySelector('td')).lineHeight)];
})"""
STACK_ROUTE = ".route-columns { display: block !important; } .route-timetable { margin-left: 0 !important; }"


@unittest.skipIf(sync_playwright is None, "playwright not installed")
class EditionWideLayoutTest(unittest.TestCase):
    """On a wide window an edition page uses the frame: facts beside the photo, videos in threes,
    the route map beside its timetable (spec 4.8, 5, 6.5)."""

    ROUTE_MARKER = "Route map beside the day chart"
    COPPA = "events/coppa-di-tokyo/2026/index.html"
    FESTA = "events/la-festa-autunno/2026/index.html"

    @classmethod
    def setUpClass(cls):
        cls.site = real_site(fathom=True)
        start_browser(cls)

    def open(self, width: int, path: str, style: str = ""):
        page = self.browser.new_page(viewport={"width": width, "height": 800})
        self.addCleanup(page.close)
        page.goto((self.site / path).as_uri())
        if style:
            page.add_style_tag(content=style)
        return page

    def box(self, page, selector: str) -> dict:
        return page.locator(selector).first.bounding_box()

    def test_photo_in_main_and_facts_steps_and_jumps_in_side(self):
        page = self.open(1280, self.COPPA)
        for selector in (".page-main .hero", ".page-side .facts", ".page-side .edition-steps", ".page-side .on-this-page"):
            self.assertEqual(page.locator(selector).count(), 1, selector)
        # Not sticky: the sections below use the frame's full width.
        self.assertEqual(page.locator(".page-side-sticky").count(), 0)

    def test_facts_beside_photo(self):
        page = self.open(1280, self.COPPA)
        hero, side = self.box(page, ".page-main .hero"), self.box(page, ".page-side")
        self.assertLessEqual(abs(side["y"] - hero["y"]), 8)
        self.assertGreaterEqual(side["x"], hero["x"] + hero["width"] + 48 - 1)

    def first_three_video_tops(self, width: int) -> list[int]:
        # Later videos are hidden, so adding one to the real edition doesn't change what is measured.
        page = self.open(width, self.COPPA, ".videos > .video:nth-of-type(n+4) { display: none; }")
        videos = page.locator(".videos > .video:visible").all()
        return [round(video.bounding_box()["y"]) for video in videos]

    def test_three_videos_in_a_row(self):
        tops = self.first_three_video_tops(1280)
        self.assertEqual(len(tops), 3)
        self.assertEqual(len(set(tops)), 1)
        tops = self.first_three_video_tops(900)
        self.assertEqual((tops[0] == tops[1], tops[2] > tops[0]), (True, True))

    def test_route_sweep(self):
        width, rules = media_block(self.ROUTE_MARKER)
        # Stacked at 1280, each row's own height: a row already past two lines may stay that tall.
        base = [h for h, _ in self.open(1280, self.FESTA, STACK_ROUTE).evaluate(ROUTE_HEIGHTS)]
        self.assertGreater(len(base), 20)

        def long_rows(page) -> int:
            return sum(1 for (h, line), b in zip(page.evaluate(ROUTE_HEIGHTS), base) if h > max(b + 1, 2.5 * line + 17))
        # Check the check: a phone squeezes rows past two lines.
        self.assertGreater(long_rows(self.open(400, self.FESTA, rules)), 0)
        first = next((w for w in range(700, 1201, 10) if not long_rows(self.open(w, self.FESTA, rules))), None)
        self.assertIsNotNone(first, "no window from 700 to 1200 fits the route tables beside the map")
        self.assertEqual(width, first)
        page = self.open(width, self.FESTA)
        self.assertEqual(self.box(page, ".route-figure")["width"], 336)
        self.assertEqual(round(self.box(page, ".route-figure")["y"]), round(self.box(page, ".route-timetable")["y"]))

    def test_route_map_stays_in_view(self):
        page = self.open(1280, self.FESTA)
        page.locator(".route-timetable h3").nth(1).scroll_into_view_if_needed()
        self.assertAlmostEqual(self.box(page, ".route-figure")["y"], 16, delta=1)


@unittest.skipIf(sync_playwright is None, "playwright not installed")
class HomeWideLayoutTest(unittest.TestCase):
    """On a wide window the home page's year strip and month links sit beside the list, in view (spec 5)."""

    @classmethod
    def setUpClass(cls):
        cls.site = real_site(fathom=True)
        cls.home = (cls.site / "index.html").as_uri()
        start_browser(cls)

    def open(self, width: int):
        ctx = self.browser.new_context(viewport={"width": width, "height": 800}, timezone_id="Europe/London")
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        page.clock.set_fixed_time("2026-12-02T03:00:00Z")
        page.goto(self.home)
        return page

    def test_strip_and_month_links_beside_the_list(self):
        page = self.open(1280)
        self.assertEqual(page.locator(".page-side #years").count(), 1)
        self.assertEqual(page.locator(".page-side .month-links").count(), 1)
        main, side = page.locator(".page-main").bounding_box(), page.locator(".page-side").bounding_box()
        self.assertGreaterEqual(side["x"], main["x"] + main["width"] + 48 - 1)

    def test_each_month_on_its_own_line_with_its_count_at_the_right(self):
        rows = self.open(1280).evaluate("""() => Array.prototype.filter.call(document.querySelectorAll('.month-links li'),
          function (li) { return !li.hidden; }).map(function (li) {
            var box = li.getBoundingClientRect(), count = li.querySelector('.count').getBoundingClientRect();
            return [box.top, box.right - count.right, count.width];
          })""")
        self.assertGreater(len(rows), 3)
        self.assertEqual(len({round(top) for top, _, _ in rows}), len(rows))
        for _, gap, width in rows:
            self.assertLessEqual(gap, 1)
            self.assertGreater(width, 0)

    def test_side_stays_in_view(self):
        page = self.open(1280)
        page.locator("#m-2027-01").scroll_into_view_if_needed()
        self.assertAlmostEqual(page.locator(".page-side").bounding_box()["y"], 16, delta=1)

    def test_stacked_below_the_breakpoint(self):
        page = self.open(media_block(SideColumnLayoutTest.MARKER)[0] - 1)
        side, main = page.locator(".page-side").bounding_box(), page.locator(".page-main").bounding_box()
        self.assertLessEqual(side["y"] + side["height"], main["y"] + 1)
        self.assertFalse(page.locator(".month-links .count").first.is_visible())


@unittest.skipIf(sync_playwright is None, "playwright not installed")
class HeaderWrapTest(unittest.TestCase):
    """The header's links move under the logo together on a phone, never split across lines (spec 5)."""

    @classmethod
    def setUpClass(cls):
        # The real data and templates, since the labels' real widths decide where the line breaks.
        cls.site = real_site(fathom=True)
        start_browser(cls)

    def tops(self, rel: str, width: int, css: str = "") -> list[float]:
        page = self.browser.new_page(viewport={"width": width, "height": 800})
        page.goto((self.site / rel).as_uri())
        if css:
            page.add_style_tag(content=css)
        tops = page.locator(".site-header nav a").evaluate_all(
            "links => links.map(function (a) { return Math.round(a.getBoundingClientRect().top); })")
        page.close()
        return tops

    def test_links_share_one_line_at_390px(self):
        for rel in ("index.html", "ja/index.html"):
            with self.subTest(page=rel):
                tops = self.tops(rel, 390)
                self.assertEqual(len(tops), 4)
                self.assertEqual(len(set(tops)), 1, tops)

    def test_the_check_fires_on_a_split(self):
        # Allowed to wrap inside, the links split at 150px, and the check has to see it.
        self.assertGreater(len(set(self.tops("index.html", 150, ".site-header nav { white-space: normal; }"))), 1)


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@unittest.skipIf(sync_playwright is None, "playwright not installed")
class HomeForecastTest(unittest.TestCase):
    """Spec 6.7 on the home list. Served over HTTP: from file:// Chromium refuses to read forecast.json."""

    NOW = "2026-12-06T20:30:00Z"  # already 7 December in Japan

    @classmethod
    def setUpClass(cls):
        cls.tmp = temp_dir(cls)
        data = cls.tmp / "data"
        here = "lat: 35.0\nlon: 139.0\n"
        write_event(data, "near", name_en="Near", extra=here)
        write_instance(data, "near", 2026, instance_yaml("near", 2026, "2026-12-13", "2026-12-13"))
        write_event(data, "fest", name_en="Fest", extra=here)
        write_instance(data, "fest", 2026, instance_yaml("fest", 2026, "2026-12-12", "2026-12-13"))
        build.build(data, cls.tmp / "site")
        server = ThreadingHTTPServer(("127.0.0.1", 0), partial(QuietHandler, directory=str(cls.tmp / "site")))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        cls.addClassCleanup(server.server_close)
        cls.addClassCleanup(server.shutdown)
        cls.base = f"http://127.0.0.1:{server.server_address[1]}/"
        start_browser(cls)

    def forecast(self, fetched="2026-12-05T09:30:00Z", near_date="2026-12-13"):
        return {"fetched": fetched, "editions": {
            "near/2026": {"date": near_date, "sky": "partly-cloudy", "low": 3, "high": 12, "rain": 40},
            "fest/2026": {"date": "2026-12-13", "sky": "rain", "low": 5, "high": 9, "rain": 80}}}

    def open(self, answer, path=""):
        """The home page with forecast.json answered by answer (a dict, or None for a 404)."""
        ctx = self.browser.new_context(timezone_id="Europe/London")
        self.addCleanup(ctx.close)
        ctx.add_init_script("window.sent = []; window.fathom = { trackEvent: function (n) { window.sent.push(n); } };")
        if answer is None:
            ctx.route("**/forecast.json", lambda route: route.fulfill(status=404, body="not found"))
        else:
            ctx.route("**/forecast.json", lambda route: route.fulfill(body=json.dumps(answer, ensure_ascii=False),
                                                                     content_type="application/json"))
        ctx.route("https://open-meteo.com/**", lambda route: route.abort())
        # Fathom's own script would replace the stub above.
        ctx.route("**/cdn.usefathom.com/**", lambda route: route.abort())
        page = ctx.new_page()
        page.clock.set_fixed_time(self.NOW)
        page.goto(self.base + path)
        page.wait_for_load_state("networkidle")
        return page

    def shown(self, page) -> dict:
        return {"near": page.locator('p.forecast[data-forecast="near/2026"]').is_visible(),
                "fest": page.locator('p.forecast[data-forecast="fest/2026"]').is_visible()}

    def test_a_fresh_forecast_shows(self):
        page = self.open(self.forecast())
        near = page.locator('p.forecast[data-forecast="near/2026"]')
        self.assertTrue(near.is_visible())
        # As a screen reader hears it: the glyphs say nothing, the hidden full stops do.
        self.assertEqual(" ".join(near.text_content().split()), "Partly cloudy, 3 to 12°C. Rain 40%.")
        # The credit is in the footer (owner, 2026-12-07), so the script writes none.
        self.assertEqual(page.locator(".site-footer .forecast-credit").count(), 1)
        self.assertEqual(page.locator(".forecast-credit").count(), 1)

    def test_a_multi_day_edition_names_the_day(self):
        text = self.open(self.forecast()).locator('p.forecast[data-forecast="fest/2026"]').inner_text()
        self.assertTrue(text.startswith("Forecast for Sun 13: Rain, 5 to 9°C"), text)
        ja = self.open(self.forecast(), "ja/").locator('p.forecast[data-forecast="fest/2026"]').inner_text()
        self.assertTrue(ja.startswith("13日(日)の予報：雨、5〜9\u2103"), ja)

    def test_a_file_over_36_hours_old_shows_nothing(self):
        self.assertEqual(self.shown(self.open(self.forecast(fetched="2026-12-05T07:30:00Z"))),
                         {"near": False, "fest": False})

    def test_a_missing_file_shows_nothing(self):
        self.assertEqual(self.shown(self.open(None)), {"near": False, "fest": False})

    def test_a_day_already_over_in_japan_shows_nothing(self):
        # 6 December is still today in UTC, and already yesterday in Japan.
        page = self.open(self.forecast(near_date="2026-12-06"))
        self.assertFalse(page.locator('p.forecast[data-forecast="near/2026"]').is_visible())

    def test_the_footer_credit_reports_one_fathom_event(self):
        page = self.open(self.forecast())
        # Keep the page: the test is the report, not the visit.
        page.evaluate("document.addEventListener('click', function (e) { e.preventDefault(); }, true)")
        page.locator(".site-footer .forecast-credit a").click()
        self.assertEqual(page.evaluate("window.sent"), ["Forecast source opened: Footer"])

    def test_the_event_page_shows_the_forecast(self):
        page = self.open(self.forecast(), "events/near/")
        self.assertTrue(page.locator('p.forecast[data-forecast="near/2026"]').is_visible())
        self.assertEqual(page.locator(".forecast-credit").count(), 1)
