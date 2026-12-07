"""The daily forecast fetch (spec 6.7): which editions, which hours, and what reaches forecast.json."""

import datetime as dt
import json
import unittest

from helpers import instance_yaml, real_site, temp_dir, write_event, write_instance
import forecast  # noqa: E402

UTC = dt.timezone.utc

# Open-Meteo's documented WMO codes, from https://open-meteo.com/en/docs,
# "WMO Weather interpretation codes (WW)", read 2026-12-07. Copied from the page, not from memory:
# 97 is on it and missing from most lists elsewhere.
DOCUMENTED_CODES = [0, 1, 2, 3, 45, 48, 51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 71, 73, 75, 77,
                    80, 81, 82, 85, 86, 95, 96, 97, 99]


def row(start, end, status="confirmed", pin=True, slug="test", ed_id="2026", **times):
    ed = {"start": start, "end": end, "status": status, **times}
    return {"slug": slug, "id": ed_id, "ed": ed, "pin": {"lat": 35.0, "lon": 139.0} if pin else None}


def hourly_for(day: dt.date, codes=None, temps=None, rain=None) -> dict:
    """One day of Open-Meteo's hourly block, every hour given unless a list says otherwise."""
    return {
        "time": [f"{day.isoformat()}T{h:02d}:00" for h in range(24)],
        "weather_code": codes or [1] * 24,
        "temperature_2m": temps or [10.0] * 24,
        "precipitation_probability": rain or [10] * 24,
    }


class JapanTodayTests(unittest.TestCase):
    def test_the_crons_own_hour_is_already_tomorrow_in_japan(self):
        self.assertEqual(forecast.japan_today(dt.datetime(2026, 12, 6, 20, 4, 11, tzinfo=UTC)), dt.date(2026, 12, 7))

    def test_the_last_second_before_japans_midnight(self):
        self.assertEqual(forecast.japan_today(dt.datetime(2026, 12, 6, 14, 59, 59, tzinfo=UTC)), dt.date(2026, 12, 6))

    def test_japans_midnight(self):
        self.assertEqual(forecast.japan_today(dt.datetime(2026, 12, 6, 15, 0, 0, tzinfo=UTC)), dt.date(2026, 12, 7))


class WantedTests(unittest.TestCase):
    today = dt.date(2026, 12, 7)

    def days(self, *rows):
        return [(r["slug"], day) for r, day in forecast.wanted(list(rows), self.today)]

    def d(self, offset):
        return self.today + dt.timedelta(days=offset)

    def test_cancelled_is_left_out(self):
        self.assertEqual(self.days(row(self.d(2), self.d(2), status="cancelled")), [])

    def test_no_coordinates_is_left_out(self):
        self.assertEqual(self.days(row(self.d(2), self.d(2), pin=False)), [])

    def test_six_days_ahead_is_in_and_seven_is_out(self):
        self.assertEqual(self.days(row(self.d(6), self.d(6))), [("test", self.d(6))])
        self.assertEqual(self.days(row(self.d(7), self.d(7))), [])

    def test_an_edition_under_way_gets_today(self):
        self.assertEqual(self.days(row(self.d(-1), self.d(1))), [("test", self.today)])

    def test_a_later_multi_day_edition_gets_its_first_day(self):
        self.assertEqual(self.days(row(self.d(3), self.d(4))), [("test", self.d(3))])

    def test_ended_yesterday_is_out(self):
        self.assertEqual(self.days(row(self.d(-2), self.d(-1))), [])

    def test_ending_today_is_in_with_today(self):
        self.assertEqual(self.days(row(self.d(-1), self.today)), [("test", self.today)])


class EventHoursTests(unittest.TestCase):
    def test_every_hour_that_overlaps(self):
        self.assertEqual(forecast.event_hours({"start_time": "10:00", "end_time": "14:30"}), [10, 11, 12, 13, 14])

    def test_an_end_on_the_hour_takes_no_hour_after_it(self):
        self.assertEqual(forecast.event_hours({"start_time": "08:00", "end_time": "11:00"}), [8, 9, 10])

    def test_no_times_means_nine_to_five(self):
        self.assertEqual(forecast.event_hours({}), list(range(9, 17)))


class SkyTests(unittest.TestCase):
    def test_every_documented_code_has_a_group(self):
        for code in DOCUMENTED_CODES:
            with self.subTest(code=code):
                self.assertIn(forecast.sky([code]), forecast.SKY_GROUPS)

    def test_the_most_severe_code_wins(self):
        self.assertEqual(forecast.sky([1, 61, 3]), "rain")

    def test_heavy_thunderstorm(self):
        self.assertEqual(forecast.sky([97]), "thunderstorm")

    def test_an_undocumented_code_fails_loudly(self):
        with self.assertRaises(ValueError):
            forecast.sky([4])


class SummariseTests(unittest.TestCase):
    day = dt.date(2026, 12, 13)

    def test_over_the_event_hours_only(self):
        temps = [0.0] * 24
        temps[10], temps[12], temps[14] = 3.4, 11.6, 8.0
        rain = [90] * 24
        for h in range(10, 15):
            rain[h] = 20
        rain[13] = 40
        codes = [95] * 24
        for h in range(10, 15):
            codes[h] = 2
        hourly = hourly_for(self.day, codes=codes, temps=temps, rain=rain)
        hourly["temperature_2m"][11] = hourly["temperature_2m"][13] = 5.0
        self.assertEqual(forecast.summarise(hourly, self.day, [10, 11, 12, 13, 14]),
                         {"date": "2026-12-13", "sky": "partly-cloudy", "low": 3, "high": 12, "rain": 40})

    def test_a_missing_hour_fails(self):
        hourly = hourly_for(self.day)
        for key in hourly:
            del hourly[key][12]
        with self.assertRaises(ValueError):
            forecast.summarise(hourly, self.day, [11, 12])

    def test_a_null_fails(self):
        for key in ("weather_code", "temperature_2m", "precipitation_probability"):
            with self.subTest(key=key):
                hourly = hourly_for(self.day)
                hourly[key][12] = None
                with self.assertRaises(ValueError):
                    forecast.summarise(hourly, self.day, [11, 12])


class RequestTests(unittest.TestCase):
    def test_one_request_for_every_venue(self):
        url = forecast.request_url([(35.1, 139.2), (36.4, 140.0)])
        self.assertIn("latitude=35.1,36.4", url)
        self.assertIn("longitude=139.2,140.0", url)
        self.assertIn("hourly=weather_code,temperature_2m,precipitation_probability", url)
        self.assertIn("timezone=Asia/Tokyo", url)
        self.assertIn("forecast_days=8", url)

    def test_a_list_answer(self):
        self.assertEqual(forecast.parse([{"a": 1}, {"b": 2}], 2), [{"a": 1}, {"b": 2}])

    def test_a_single_location_comes_back_as_an_object(self):
        self.assertEqual(forecast.parse({"a": 1}, 1), [{"a": 1}])

    def test_the_wrong_count_fails(self):
        with self.assertRaises(ValueError):
            forecast.parse([{"a": 1}], 2)


class MainTests(unittest.TestCase):
    """main, with the data in a fixture folder and Open-Meteo replaced by a fake."""

    now = dt.datetime(2026, 12, 6, 20, 4, 11, tzinfo=UTC)  # 7 Dec in Japan

    def setUp(self):
        self.tmp = temp_dir(self)
        self.data, self.site = self.tmp / "data", self.tmp / "site"
        self.site.mkdir()
        write_event(self.data, "near", extra="lat: 35.0\nlon: 139.0\n")
        write_instance(self.data, "near", 2026, instance_yaml(
            "near", 2026, "2026-12-13", "2026-12-13", extra='start_time: "10:00"\nend_time: "14:30"\n'))
        self.calls = []

    def run_main(self, answer):
        def fetch(url):
            self.calls.append(url)
            if isinstance(answer, Exception):
                raise answer
            return answer
        return forecast.main(self.site, now=self.now, fetch=fetch, data_dir=self.data)

    def written(self):
        return json.loads((self.site / "forecast.json").read_text(encoding="utf-8"))

    def test_a_good_answer_is_written(self):
        answer = {"hourly": hourly_for(dt.date(2026, 12, 13))}
        self.assertEqual(self.run_main(answer), 0)
        self.assertEqual(self.written(), {
            "fetched": "2026-12-06T20:04:11Z",
            "editions": {"near/2026": {"date": "2026-12-13", "sky": "mainly-sunny", "low": 10, "high": 10, "rain": 10}},
        })

    def test_a_failed_fetch_exits_non_zero_and_writes_nothing(self):
        self.assertNotEqual(self.run_main(OSError("timed out")), 0)
        self.assertFalse((self.site / "forecast.json").exists())

    def test_the_wrong_number_of_locations_exits_non_zero_and_writes_nothing(self):
        answer = [{"hourly": hourly_for(dt.date(2026, 12, 13))}] * 2
        self.assertNotEqual(self.run_main(answer), 0)
        self.assertFalse((self.site / "forecast.json").exists())

    def test_nothing_wanted_writes_an_empty_file_without_a_request(self):
        write_instance(self.data, "near", 2026, instance_yaml("near", 2026, "2026-12-20", "2026-12-20"))
        self.assertEqual(self.run_main(OSError("must not be called")), 0)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.written(), {"fetched": "2026-12-06T20:04:11Z", "editions": {}})


class SearchEngineTests(unittest.TestCase):
    def test_the_forecast_is_never_submitted_as_a_change(self):
        # IndexNow submits sitemap URLs whose bytes changed (spec 8.2); a daily file in the sitemap
        # would be sent every morning.
        self.assertNotIn("forecast", (real_site() / "sitemap.xml").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
