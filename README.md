# Delhi Air Quality & Weather Tracker

[![Daily data update](../../actions/workflows/daily.yml/badge.svg)](../../actions/workflows/daily.yml)

A small, self-running data pipeline that records Delhi's air pollution and weather every day and keeps a clean, open dataset of it.

Every morning a GitHub Actions job pulls the previous day's hourly readings for New Delhi, rolls them up into one row per day, and commits the new row along with fresh charts and the summary below. No server and no API keys are needed, and the whole pipeline is a single Python script that uses only the standard library.

<!-- AUTO:START -->
## Latest day: Friday 01 January 2027

| PM2.5 mean | PM10 mean | Peak US AQI | India AQI band (PM2.5) | High / Low | Rain |
|---:|---:|---:|---|---:|---:|
| 82.9 µg/m³ | 84.7 µg/m³ | 169 | **Moderate** | 19.0° / 7.8°C | 0.0 mm |

The last 7 days averaged **89 µg/m³** of PM2.5, which is 5.9 times the WHO 24-hour guideline. That is 51% better than the week before.
Across all 95 days recorded, the cleanest day was 2026-10-30 (28.8 µg/m³) and the dirtiest was 2026-12-23 (312.0 µg/m³).

![Delhi PM2.5](charts/pm25.svg)

![Delhi temperature](charts/temperature.svg)

## Monthly summary

| Month | Days | Avg PM2.5 (µg/m³) | Days Poor or worse | Avg high (°C) | Avg low (°C) | Rain (mm) |
|---|---:|---:|---:|---:|---:|---:|
| January 2027 | 1 | 83 | 0 | 19.0 | 7.8 | 0.0 |
| December 2026 | 31 | 120 | 18 | 21.3 | 11.9 | 21.1 |
| November 2026 | 30 | 119 | 22 | 26.5 | 16.5 | 0.0 |
| October 2026 | 31 | 75 | 7 | 30.8 | 21.8 | 124.5 |
| September 2026 | 2 | 60 | 0 | 31.8 | 22.7 | 0.0 |

<sub>Data through 2027-01-01. Updated automatically every morning by GitHub Actions.</sub>
<!-- AUTO:END -->

## The dataset

[`data/delhi_daily.csv`](data/delhi_daily.csv) has one row per day (dates in India time):

| Column | Meaning |
|---|---|
| `date` | Day, `YYYY-MM-DD` |
| `pm2_5_mean` | Mean of hourly PM2.5, µg/m³ |
| `pm10_mean` | Mean of hourly PM10, µg/m³ |
| `no2_mean` | Mean of hourly nitrogen dioxide, µg/m³ |
| `ozone_max` | Highest hourly ozone, µg/m³ |
| `us_aqi_max` | Highest hourly US AQI |
| `naqi_pm25_category` | India National AQI band for the day's mean PM2.5 (Good, Satisfactory, Moderate, Poor, Very Poor, Severe) |
| `temp_max_c`, `temp_min_c`, `temp_mean_c` | Temperature, °C |
| `humidity_mean_pct` | Mean relative humidity, % |
| `precip_mm` | Total rain, mm |
| `wind_max_kmh` | Highest hourly wind speed at 10 m, km/h |

[`data/latest.json`](data/latest.json) always holds the most recent day, handy for dashboards.

## How it works

```
GitHub Actions (cron, every morning IST)
  └─ scripts/update.py
       ├─ fetch hourly air quality + weather from Open-Meteo
       ├─ aggregate to daily rows, skip incomplete days, fill gaps from the last week
       ├─ append to data/delhi_daily.csv
       ├─ redraw charts/*.svg (plain SVG, no plotting libraries)
       └─ rewrite the summary section of this README
  └─ commit and push only if there is new data
```

Run it yourself with `python3 scripts/update.py` (Python 3.9 or newer).

## Ideas for analysis

- How much worse is winter air than monsoon air, and how sharp is the October jump?
- Does rain or wind speed predict a cleaner next day?
- How many days a year does Delhi meet the India 24-hour PM2.5 standard of 60 µg/m³?

## Data source and credits

Weather data from [Open-Meteo](https://open-meteo.com/) and air quality data from the Open-Meteo Air Quality API, which is based on the Copernicus Atmosphere Monitoring Service (CAMS). Both are licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Values are modelled for the city centre (28.61° N, 77.21° E) and can differ from individual CPCB ground stations.
