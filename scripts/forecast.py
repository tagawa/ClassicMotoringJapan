"""Writes site/forecast.json: Open-Meteo's forecast for each venue with an edition in the next 7 days (spec 6.7).

Runs in the workflow after the build, never inside it, so the build still never reads the clock.
The fetch happens here, once per deploy, so no visitor's browser contacts Open-Meteo.
Usage: python scripts/forecast.py <site dir>. Exits non-zero, writing nothing, on any failure.
"""

import datetime as dt
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from rows import make_rows  # noqa: E402
from validate import load_and_validate  # noqa: E402

API = "https://api.open-meteo.com/v1/forecast"
HOURLY = ("weather_code", "temperature_2m", "precipitation_probability")
HORIZON_DAYS = 7
# Today plus 7 covers the last day of the horizon whatever hour the job runs.
FORECAST_DAYS = 8
DEFAULT_HOURS = ("09:00", "17:00")

# Every code Open-Meteo documents (open-meteo.com/en/docs, read 2026-12-07), grouped into the words a page shows.
SKY_CODES = {
    "sunny": [0], "mainly-sunny": [1], "partly-cloudy": [2], "overcast": [3], "fog": [45, 48],
    "drizzle": [51, 53, 55, 56, 57], "rain": [61, 63, 65, 66, 67, 80, 81, 82],
    "snow": [71, 73, 75, 77, 85, 86], "thunderstorm": [95, 96, 97, 99],
}
SKY_GROUPS = list(SKY_CODES)
GROUP_OF = {code: group for group, codes in SKY_CODES.items() for code in codes}


def japan_today(now_utc: dt.datetime) -> dt.date:
    # Japan has no daylight saving, so a fixed offset is exact.
    return (now_utc.astimezone(dt.timezone.utc) + dt.timedelta(hours=9)).date()


def wanted(rows: list[dict], today: dt.date) -> list[tuple[dict, dt.date]]:
    """Each edition to forecast, with the day forecast: its first day on or after today, within the horizon."""
    out = []
    for r in rows:
        ed = r["ed"]
        if ed["status"] == "cancelled" or not r["pin"]:
            continue
        day = max(ed["start"], today)
        if day <= ed["end"] and (day - today).days < HORIZON_DAYS:
            out.append((r, day))
    return out


def _minutes(hhmm: str) -> int:
    hours, minutes = hhmm.split(":")
    return int(hours) * 60 + int(minutes)


def event_hours(ed: dict) -> list[int]:
    """Every hour that overlaps the event's times, so 10:00 to 14:30 includes 14:00 to 15:00."""
    start, end = (ed["start_time"], ed["end_time"]) if "start_time" in ed and "end_time" in ed else DEFAULT_HOURS
    first, last = _minutes(start), _minutes(end)
    return [h for h in range(24) if h * 60 < last and (h + 1) * 60 > first]


def sky(codes: list[int]) -> str:
    # The highest code is the most severe, which is how Open-Meteo picks its own daily code.
    worst = max(codes)
    if worst not in GROUP_OF:
        raise ValueError(f"weather code {worst} is not in Open-Meteo's documented list")
    return GROUP_OF[worst]


def summarise(hourly: dict, day: dt.date, hours: list[int]) -> dict:
    index = {t: i for i, t in enumerate(hourly["time"])}
    values = {key: [] for key in HOURLY}
    for h in hours:
        stamp = f"{day.isoformat()}T{h:02d}:00"
        if stamp not in index:
            raise ValueError(f"no forecast for {stamp}")
        for key in HOURLY:
            v = hourly[key][index[stamp]]
            # None was never seen live (2026-12-07), so one is a fault to report, not a gap to skip.
            if v is None:
                raise ValueError(f"{key} is null at {stamp}")
            values[key].append(v)
    temps = values["temperature_2m"]
    return {"date": day.isoformat(), "sky": sky(values["weather_code"]),
            "low": round(min(temps)), "high": round(max(temps)),
            "rain": max(values["precipitation_probability"])}


def request_url(points: list[tuple[float, float]]) -> str:
    lats = ",".join(str(lat) for lat, _ in points)
    lons = ",".join(str(lon) for _, lon in points)
    return (f"{API}?latitude={lats}&longitude={lons}&hourly={','.join(HOURLY)}"
            f"&timezone=Asia/Tokyo&forecast_days={FORECAST_DAYS}")


def parse(response, count: int) -> list[dict]:
    # Open-Meteo answers one location with an object and several with a list.
    locations = response if isinstance(response, list) else [response]
    if len(locations) != count:
        raise ValueError(f"asked for {count} locations, got {len(locations)}")
    return locations


def live_fetch(url: str):
    with urllib.request.urlopen(url, timeout=60) as answer:
        return json.load(answer)


def main(site_dir: Path, now: dt.datetime | None = None, fetch=None, data_dir: Path | None = None) -> int:
    now = now or dt.datetime.now(dt.timezone.utc)
    fetch = fetch or live_fetch
    target = Path(site_dir) / "forecast.json"
    try:
        events, editions = load_and_validate(data_dir or ROOT / "data")
        chosen = wanted(make_rows(events, editions), japan_today(now))
        found = {}
        if chosen:
            points = [(r["pin"]["lat"], r["pin"]["lon"]) for r, _ in chosen]
            locations = parse(fetch(request_url(points)), len(chosen))
            for (r, day), location in zip(chosen, locations):
                found[f"{r['slug']}/{r['id']}"] = summarise(location["hourly"], day, event_hours(r["ed"]))
    except Exception as e:  # any failure: no file, and a non-zero exit the workflow turns into a red run
        print(f"forecast: {type(e).__name__}: {e}", file=sys.stderr)
        target.unlink(missing_ok=True)
        return 1
    fetched = now.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    target.write_text(json.dumps({"fetched": fetched, "editions": found}, ensure_ascii=False,
                                 separators=(",", ":")), encoding="utf-8")
    print(f"forecast: {len(found)} editions")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
