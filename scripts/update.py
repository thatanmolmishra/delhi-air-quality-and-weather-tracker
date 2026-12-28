#!/usr/bin/env python3
"""Daily Delhi air quality and weather collector.

Fetches hourly readings from the free Open-Meteo APIs (no API key needed),
rolls them up into one row per day, appends new days to data/delhi_daily.csv,
and rebuilds the charts, data/latest.json and the auto-generated part of README.md.

Standard library only, so it runs on any GitHub Actions runner with no installs.
"""

from __future__ import annotations

import csv
import datetime as dt
import json
import os
import statistics
import time
import urllib.parse
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
CSV_PATH = ROOT / "data" / "delhi_daily.csv"
LATEST_PATH = ROOT / "data" / "latest.json"
CHART_DIR = ROOT / "charts"
README_PATH = ROOT / "README.md"

LAT, LON = 28.6139, 77.2090  # New Delhi
TZ_NAME = "Asia/Kolkata"
TZ = ZoneInfo(TZ_NAME)
BACKFILL_DAYS = 90   # first run fills this many past days
CATCHUP_DAYS = 7     # later runs re-check this many days for gaps
CHART_DAYS = 90
MIN_HOURS = 18       # a day needs at least this many valid hourly readings

AIR_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
WEATHER_URL = "https://api.open-meteo.com/v1/forecast"

FIELDS = [
    "date",
    "pm2_5_mean", "pm10_mean", "no2_mean", "ozone_max",
    "us_aqi_max", "naqi_pm25_category",
    "temp_max_c", "temp_min_c", "temp_mean_c",
    "humidity_mean_pct", "precip_mm", "wind_max_kmh",
]

# India National AQI sub-index bands for 24-hour PM2.5 (µg/m³)
NAQI_PM25 = [
    (30, "Good", "#2e9e47"),
    (60, "Satisfactory", "#8cc63f"),
    (90, "Moderate", "#e6c229"),
    (120, "Poor", "#f08a24"),
    (250, "Very Poor", "#d7263d"),
    (float("inf"), "Severe", "#7e1f3f"),
]


def naqi_category(pm25: float) -> tuple[str, str]:
    for upper, name, colour in NAQI_PM25:
        if pm25 <= upper:
            return name, colour
    return NAQI_PM25[-1][1], NAQI_PM25[-1][2]


# ---------------------------------------------------------------- fetching

def fetch_json(url: str, params: dict) -> dict:
    full = f"{url}?{urllib.parse.urlencode(params)}"
    last_err: Exception | None = None
    for attempt in range(4):
        try:
            req = urllib.request.Request(full, headers={"User-Agent": "delhi-air-quality-tracker"})
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.load(resp)
        except Exception as err:  # network hiccups: back off and retry
            last_err = err
            time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"Could not fetch {url}: {last_err}")


def hourly_by_day(payload: dict, variables: list[str]) -> dict[str, dict[str, list[float]]]:
    hourly = payload.get("hourly", {})
    times = hourly.get("time", [])
    out: dict[str, dict[str, list[float]]] = {}
    for i, stamp in enumerate(times):
        day = stamp[:10]
        bucket = out.setdefault(day, {v: [] for v in variables})
        for v in variables:
            values = hourly.get(v) or []
            if i < len(values) and values[i] is not None:
                bucket[v].append(float(values[i]))
    return out


def collect(start: dt.date, end: dt.date) -> dict[str, dict]:
    common = {
        "latitude": LAT, "longitude": LON, "timezone": TZ_NAME,
        "start_date": start.isoformat(), "end_date": end.isoformat(),
    }
    air_vars = ["pm2_5", "pm10", "nitrogen_dioxide", "ozone", "us_aqi"]
    wx_vars = ["temperature_2m", "relative_humidity_2m", "precipitation", "wind_speed_10m"]
    air = hourly_by_day(fetch_json(AIR_URL, {**common, "hourly": ",".join(air_vars)}), air_vars)
    wx = hourly_by_day(fetch_json(WEATHER_URL, {**common, "hourly": ",".join(wx_vars)}), wx_vars)

    rows: dict[str, dict] = {}
    for day in sorted(set(air) & set(wx)):
        a, w = air[day], wx[day]
        if len(a["pm2_5"]) < MIN_HOURS or len(w["temperature_2m"]) < MIN_HOURS:
            continue  # incomplete day; a later run will pick it up
        pm25 = statistics.fmean(a["pm2_5"])
        rows[day] = {
            "date": day,
            "pm2_5_mean": round(pm25, 1),
            "pm10_mean": round(statistics.fmean(a["pm10"]), 1) if a["pm10"] else "",
            "no2_mean": round(statistics.fmean(a["nitrogen_dioxide"]), 1) if a["nitrogen_dioxide"] else "",
            "ozone_max": round(max(a["ozone"]), 1) if a["ozone"] else "",
            "us_aqi_max": int(max(a["us_aqi"])) if a["us_aqi"] else "",
            "naqi_pm25_category": naqi_category(pm25)[0],
            "temp_max_c": round(max(w["temperature_2m"]), 1),
            "temp_min_c": round(min(w["temperature_2m"]), 1),
            "temp_mean_c": round(statistics.fmean(w["temperature_2m"]), 1),
            "humidity_mean_pct": round(statistics.fmean(w["relative_humidity_2m"]), 0) if w["relative_humidity_2m"] else "",
            "precip_mm": round(sum(w["precipitation"]), 1),
            "wind_max_kmh": round(max(w["wind_speed_10m"]), 1) if w["wind_speed_10m"] else "",
        }
    return rows


# ---------------------------------------------------------------- storage

def load_rows() -> dict[str, dict]:
    if not CSV_PATH.exists():
        return {}
    with CSV_PATH.open(newline="", encoding="utf-8") as fh:
        return {r["date"]: r for r in csv.DictReader(fh)}


def save_rows(rows: dict[str, dict]) -> None:
    CSV_PATH.parent.mkdir(parents=True, exist_ok=True)
    with CSV_PATH.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        for day in sorted(rows):
            writer.writerow({k: rows[day].get(k, "") for k in FIELDS})


def num(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- charts (plain SVG)

TEXT = "#8b949e"
GRID = "#8b949e"


def _svg_frame(width: int, height: int, title: str, body: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="-apple-system,Segoe UI,Helvetica,Arial,sans-serif">\n'
        f'<text x="16" y="24" font-size="15" font-weight="600" fill="{TEXT}">{title}</text>\n'
        f"{body}</svg>\n"
    )


def _axes(x0, y0, x1, y1, vmin, vmax, ticks, unit, days):
    parts = []
    for t in ticks:
        y = y1 - (t - vmin) / (vmax - vmin) * (y1 - y0)
        parts.append(f'<line x1="{x0}" x2="{x1}" y1="{y:.1f}" y2="{y:.1f}" stroke="{GRID}" stroke-opacity="0.2"/>')
        parts.append(f'<text x="{x0 - 6}" y="{y + 4:.1f}" font-size="11" text-anchor="end" fill="{TEXT}">{t:g}{unit}</text>')
    # month labels on the first day of each month
    n = len(days)
    first_month = next((i for i, d in enumerate(days) if d.endswith("-01")), n)
    for i, d in enumerate(days):
        if d.endswith("-01") or (i == 0 and first_month > 6):
            x = x0 + (i + 0.5) * (x1 - x0) / n
            label = dt.date.fromisoformat(d).strftime("%b %Y" if i == 0 or d[5:7] == "01" else "%b")
            parts.append(f'<text x="{x:.1f}" y="{y1 + 16}" font-size="11" fill="{TEXT}">{label}</text>')
    return "\n".join(parts) + "\n"


def _nice_ticks(vmax: float, steps: int = 5) -> list[float]:
    raw = vmax / steps
    mag = 10 ** len(str(int(raw))) / 10 if raw >= 1 else 1
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    return [step * i for i in range(steps + 2) if step * i <= vmax + 1e-9 or i <= 1]


def pm25_chart(rows: list[dict]) -> str:
    W, H = 820, 300
    x0, y0, x1, y1 = 56, 44, W - 16, H - 52
    vals = [num(r["pm2_5_mean"]) or 0 for r in rows]
    vmax = max(vals + [130]) * 1.08
    ticks = _nice_ticks(vmax)
    vmax = max(ticks[-1], vmax)
    n = len(rows)
    bw = (x1 - x0) / max(n, 1)
    body = _axes(x0, y0, x1, y1, 0, vmax, ticks, "", [r["date"] for r in rows])
    for i, (r, v) in enumerate(zip(rows, vals)):
        h = v / vmax * (y1 - y0)
        colour = naqi_category(v)[1]
        body += (f'<rect x="{x0 + i * bw + 0.6:.1f}" y="{y1 - h:.1f}" width="{max(bw - 1.2, 1):.1f}" '
                 f'height="{h:.1f}" fill="{colour}"><title>{r["date"]}: {v:g} µg/m³ ({r["naqi_pm25_category"]})</title></rect>\n')
    for limit, dash in ((60, "6 3"), (15, "2 3")):
        y = y1 - limit / vmax * (y1 - y0)
        body += f'<line x1="{x0}" x2="{x1}" y1="{y:.1f}" y2="{y:.1f}" stroke="{TEXT}" stroke-dasharray="{dash}"/>\n'
    body += (f'<line x1="{W - 300}" x2="{W - 280}" y1="{H - 17}" y2="{H - 17}" stroke="{TEXT}" stroke-dasharray="6 3"/>'
             f'<text x="{W - 275}" y="{H - 13}" font-size="11" fill="{TEXT}">India 24h standard (60)</text>'
             f'<line x1="{W - 140}" x2="{W - 120}" y1="{H - 17}" y2="{H - 17}" stroke="{TEXT}" stroke-dasharray="2 3"/>'
             f'<text x="{W - 115}" y="{H - 13}" font-size="11" fill="{TEXT}">WHO guideline (15)</text>\n')
    # legend
    lx = x0
    for _, name, colour in NAQI_PM25:
        body += (f'<rect x="{lx}" y="{H - 22}" width="10" height="10" fill="{colour}"/>'
                 f'<text x="{lx + 14}" y="{H - 13}" font-size="11" fill="{TEXT}">{name}</text>\n')
        lx += 22 + 7 * len(name)
    return _svg_frame(W, H, f"Delhi daily mean PM2.5 (µg/m³), last {n} days", body)


def temperature_chart(rows: list[dict]) -> str:
    W, H = 820, 280
    x0, y0, x1, y1 = 56, 44, W - 16, H - 40
    tmax = [num(r["temp_max_c"]) for r in rows]
    tmin = [num(r["temp_min_c"]) for r in rows]
    tmean = [num(r["temp_mean_c"]) for r in rows]
    lo = min(v for v in tmin if v is not None)
    hi = max(v for v in tmax if v is not None)
    vmin = 5 * int(lo // 5) - (5 if lo % 5 < 1 else 0)
    vmax = 5 * (int(hi // 5) + 1)
    ticks = list(range(int(vmin), int(vmax) + 1, 5))
    n = len(rows)

    def xy(i, v):
        x = x0 + (i + 0.5) * (x1 - x0) / n
        y = y1 - (v - vmin) / (vmax - vmin) * (y1 - y0)
        return f"{x:.1f},{y:.1f}"

    body = _axes(x0, y0, x1, y1, vmin, vmax, ticks, "°", [r["date"] for r in rows])
    upper = [xy(i, v) for i, v in enumerate(tmax) if v is not None]
    lower = [xy(i, v) for i, v in reversed(list(enumerate(tmin))) if v is not None]
    body += f'<polygon points="{" ".join(upper + lower)}" fill="#f08a24" fill-opacity="0.25"/>\n'
    body += f'<polyline points="{" ".join(xy(i, v) for i, v in enumerate(tmean) if v is not None)}" fill="none" stroke="#f08a24" stroke-width="2"/>\n'
    body += (f'<rect x="{x0}" y="{H - 22}" width="18" height="10" fill="#f08a24" fill-opacity="0.25"/>'
             f'<text x="{x0 + 24}" y="{H - 13}" font-size="11" fill="{TEXT}">Daily low to high</text>'
             f'<line x1="{x0 + 140}" x2="{x0 + 158}" y1="{H - 17}" y2="{H - 17}" stroke="#f08a24" stroke-width="2"/>'
             f'<text x="{x0 + 164}" y="{H - 13}" font-size="11" fill="{TEXT}">Daily mean</text>\n')
    return _svg_frame(W, H, f"Delhi temperature (°C), last {n} days", body)


# ---------------------------------------------------------------- README

START, END = "<!-- AUTO:START -->", "<!-- AUTO:END -->"


def monthly_table(rows: list[dict]) -> str:
    months: dict[str, list[dict]] = {}
    for r in rows:
        months.setdefault(r["date"][:7], []).append(r)
    lines = [
        "| Month | Days | Avg PM2.5 (µg/m³) | Days Poor or worse | Avg high (°C) | Avg low (°C) | Rain (mm) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    bad = {"Poor", "Very Poor", "Severe"}
    for month in sorted(months, reverse=True)[:12]:
        rs = months[month]
        pm = [num(r["pm2_5_mean"]) for r in rs if num(r["pm2_5_mean"]) is not None]
        hi = [num(r["temp_max_c"]) for r in rs if num(r["temp_max_c"]) is not None]
        lo = [num(r["temp_min_c"]) for r in rs if num(r["temp_min_c"]) is not None]
        rain = sum(num(r["precip_mm"]) or 0 for r in rs)
        name = dt.date.fromisoformat(month + "-01").strftime("%B %Y")
        lines.append(
            f"| {name} | {len(rs)} | {statistics.fmean(pm):.0f} | "
            f"{sum(r['naqi_pm25_category'] in bad for r in rs)} | "
            f"{statistics.fmean(hi):.1f} | {statistics.fmean(lo):.1f} | {rain:.1f} |"
        )
    return "\n".join(lines)


def render_auto_section(all_rows: list[dict]) -> str:
    latest = all_rows[-1]
    pm = num(latest["pm2_5_mean"])
    week = [num(r["pm2_5_mean"]) for r in all_rows[-7:] if num(r["pm2_5_mean"]) is not None]
    prev_week = [num(r["pm2_5_mean"]) for r in all_rows[-14:-7] if num(r["pm2_5_mean"]) is not None]
    trend = ""
    if week and prev_week:
        change = (statistics.fmean(week) - statistics.fmean(prev_week)) / statistics.fmean(prev_week) * 100
        word = "worse" if change > 0 else "better"
        trend = f" That is {abs(change):.0f}% {word} than the week before."
    best = min(all_rows, key=lambda r: num(r["pm2_5_mean"]) or 1e9)
    worst = max(all_rows, key=lambda r: num(r["pm2_5_mean"]) or -1)
    day_name = dt.date.fromisoformat(latest["date"]).strftime("%A %d %B %Y")
    return f"""{START}
## Latest day: {day_name}

| PM2.5 mean | PM10 mean | Peak US AQI | India AQI band (PM2.5) | High / Low | Rain |
|---:|---:|---:|---|---:|---:|
| {pm:g} µg/m³ | {latest['pm10_mean']} µg/m³ | {latest['us_aqi_max']} | **{latest['naqi_pm25_category']}** | {latest['temp_max_c']}° / {latest['temp_min_c']}°C | {latest['precip_mm']} mm |

The last 7 days averaged **{statistics.fmean(week):.0f} µg/m³** of PM2.5, which is {statistics.fmean(week) / 15:.1f} times the WHO 24-hour guideline.{trend}
Across all {len(all_rows)} days recorded, the cleanest day was {best['date']} ({best['pm2_5_mean']} µg/m³) and the dirtiest was {worst['date']} ({worst['pm2_5_mean']} µg/m³).

![Delhi PM2.5](charts/pm25.svg)

![Delhi temperature](charts/temperature.svg)

## Monthly summary

{monthly_table(all_rows)}

<sub>Data through {latest['date']}. Updated automatically every morning by GitHub Actions.</sub>
{END}"""


def update_readme(all_rows: list[dict]) -> None:
    text = README_PATH.read_text(encoding="utf-8")
    if START not in text or END not in text:
        raise SystemExit("README.md is missing the AUTO markers")
    head, rest = text.split(START, 1)
    _, tail = rest.split(END, 1)
    README_PATH.write_text(head + render_auto_section(all_rows) + tail, encoding="utf-8")


# ---------------------------------------------------------------- main

def main() -> None:
    today = dt.datetime.now(TZ).date()
    yesterday = today - dt.timedelta(days=1)
    rows = load_rows()
    start = yesterday - dt.timedelta(days=(CATCHUP_DAYS if rows else BACKFILL_DAYS) - 1)

    fetched = collect(start, yesterday)
    added = sorted(d for d in fetched if d not in rows)
    for d in added:
        rows[d] = fetched[d]
    save_rows(rows)

    all_rows = [rows[d] for d in sorted(rows)]
    if not all_rows:
        raise SystemExit("No data available yet")
    window = all_rows[-CHART_DAYS:]
    CHART_DIR.mkdir(exist_ok=True)
    (CHART_DIR / "pm25.svg").write_text(pm25_chart(window), encoding="utf-8")
    (CHART_DIR / "temperature.svg").write_text(temperature_chart(window), encoding="utf-8")
    LATEST_PATH.write_text(json.dumps(all_rows[-1], indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    update_readme(all_rows)

    latest = all_rows[-1]
    if len(added) == 1:
        msg = (f"data: Delhi {latest['date']}, PM2.5 {latest['pm2_5_mean']} µg/m³ "
               f"({latest['naqi_pm25_category']}), {latest['temp_max_c']}°/{latest['temp_min_c']}°C")
    elif added:
        msg = f"data: add {len(added)} days of Delhi readings ({added[0]} to {added[-1]})"
    else:
        msg = "No new days to add"
    print(msg)
    msg_file = os.environ.get("COMMIT_MSG_FILE")
    if msg_file:
        Path(msg_file).write_text(msg + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
