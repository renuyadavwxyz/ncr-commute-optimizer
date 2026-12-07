# NCR Commute Optimizer — when should I leave?

A fixed route from **Point A → Point B** in Delhi NCR can take anywhere from 1h 15m to 2h
depending on when you leave. This project measures that route all through your commute window,
learns your own traffic pattern per weekday, and tells you **the departure time with the lowest
travel time** for your A → B trip. Need B → A instead? Set `swap = true` in
`config.toml`, or add `--swap` to any command.

It runs entirely on free infrastructure: GitHub Actions does the polling, the data is committed
to this repo as CSV, and the dashboard is published on GitHub Pages.

```
 GitHub Actions (every 15 min in your windows)
        │  python -m commute run
        ▼
 Traffic API ──► data/observations.csv   live travel time, measured at the moment
 (TomTom /       data/forecasts.csv      provider's prediction for each upcoming slot
  Google)              │
                       ├──► Telegram / ntfy:   "Leave 07:15 → ~1h 18m (arrive 08:33)"
                       └──► GitHub Pages dashboard (forecast curve, weekday × time heatmap)
```

## How the recommendation works

1. **Forecast** — at `notify_at` (e.g. 06:30) the job asks the traffic provider for the predicted
   travel time at every slot in your window (07:00, 07:15 … 11:00). Providers model typical
   traffic for a future departure, so this works from day one.
2. **Your history** — every 15 minutes inside the window it also records the *live* travel time.
   Over weeks this gives a median and a bad-day (90th percentile) time for each weekday × slot.
3. **Blend** — expected time = forecast, pulled toward your own median for that weekday and slot
   as samples build up (equal weight after 6 samples). Your history wins where the provider is
   systematically wrong about your route.
4. **Pick** — the slot with the lowest expected time among those still ahead of you. With
   `arrive_by` set, only slots whose *bad-day* time still makes the deadline are eligible.

## "I can leave any time in the next 30 minutes — when exactly?"

Three ways to ask:

- **Terminal:** `python -m commute leave` (or `--within 45`; add `--swap` for B → A)
- **Phone:** GitHub app → *Actions → leave → Run workflow*, pick 15–90 min (tick *Swap* for B → A); the answer comes
  back on Telegram/ntfy. This checks live traffic now and the forecast for every 5 minutes ahead.
- **Dashboard:** the "I can leave any time in the next … starting …" picker at the top. It uses
  today's curve (no API call), so it's instant but less fresh.

It leaves **now** unless waiting saves at least `min_saving_minutes` (default 3) — a one-minute
gain isn't worth sitting around for. Defaults live in the `[flex]` section of `config.toml`.

```
🚗 Sector 62, Noida → Cyber City, Gurugram — flexible for the next 30 min
Leave at 19:50 (in 30 min) → ~1h 40m, arrive ~21:29
Leaving now: ~1h 49m — waiting saves 9 min
```

## Getting real data on day one

There's no free public dataset of travel times for a specific Delhi NCR route (Uber Movement,
which had some, shut down in 2023). The real data comes from a traffic API, and you don't have to
wait weeks for history: providers predict future departures from their own years of traffic
records, so one command gives you a realistic weekday × time profile right away.

```bash
cp .env.example .env          # paste your free TomTom key into .env (git-ignored)
python3 -m commute profile    # next 7 days × every slot ≈ 85 requests
python3 -m commute build-site && python3 -m http.server -d _site 8000
```

The dashboard then shows the provider's "typical week" heatmap. Once the scheduled job has
collected your own live measurements it switches to those, and the scheduled job re-runs
`profile` every Sunday.

## Quick start with synthetic data (no API key)

```bash
python3 -m commute demo                     # 4 weeks of synthetic data → _site/
python3 -m http.server -d _site 8000        # open http://localhost:8000
```

Python 3.11+ only — no third-party packages.

## Set it up for real

1. **Edit `config.toml`** — set the names and coordinates of A and B (in Google Maps, right-click
   a spot → click the coordinates to copy), and your departure window.
2. **Get a free TomTom key** at <https://developer.tomtom.com> (free tier covers this easily:
   the default config uses ~80 requests per weekday).
3. **Push to GitHub** (a public repo is needed for free GitHub Pages).
4. Repo → *Settings → Secrets and variables → Actions* → add `TOMTOM_API_KEY`.
   Optionally `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID`, or `NTFY_TOPIC`, for alerts.
5. Repo → *Settings → Pages* → Source: **GitHub Actions**.
6. *Actions → tracker → Run workflow* once to check everything works.

If you change the window, update the cron lines in `.github/workflows/tracker.yml`
(they are in UTC; IST = UTC + 5:30).

### Alerts

| Channel | Setup |
|---|---|
| **Telegram** (recommended) | Message `@BotFather` → `/newbot` → token. Message your bot once, then open `https://api.telegram.org/bot<TOKEN>/getUpdates` to read your `chat.id`. |
| **ntfy.sh** | Install the ntfy app, subscribe to a hard-to-guess topic name, set `NTFY_TOPIC` to it. No account needed. |

## Commands

| Command | What it does |
|---|---|
| `python -m commute run` | What the schedule calls: live sample if inside a window; forecast + alert once per window when `notify_at` has passed |
| `python -m commute forecast [--window morning] [--notify]` | Forecast every remaining slot today and print the recommendation |
| `python -m commute leave [--within 30] [--notify]` | Best moment to leave within the next N minutes |
| `python -m commute collect` | Record one live travel time |
| `python -m commute recommend` | Print today's recommendation from stored data |
| `python -m commute profile [--days 7]` | Real predicted travel times for every slot of the coming days |
| `python -m commute build-site` | Build the dashboard into `_site/` |
| `python -m commute demo` | Synthetic data in `demo-data/` + dashboard (never touches `data/`) |

Global flags: `--swap` (B → A), `--provider tomtom|google|mock`, `--data-dir`, `--now 2026-12-08T07:30` (simulate a time).

Tests: `python -m unittest discover -s tests`

## Choosing a traffic data source

| Provider | Future departure times | Free tier | Notes |
|---|---|---|---|
| **TomTom Routing** (default) | yes (`departAt`) | generous daily free requests | Easiest start; good NCR coverage |
| **Google Routes API** | yes (`departureTime`) | monthly free cap on the *Compute Routes Pro* SKU (traffic-aware) | Usually the most accurate in Delhi NCR; needs a billing account. Set `name = "google"`, secret `GOOGLE_MAPS_API_KEY` |
| Mappls (MapmyIndia) | — | — | Indian provider, worth adding as a third provider |
| HERE / Mapbox | yes | free tiers | Alternatives if you hit limits |

Check the current pricing pages before raising the polling frequency. To add a provider,
implement `travel_time()` in `commute/providers/` (see `tomtom.py`, ~50 lines).

## Layout

```
config.toml              your route + windows
commute/                 Python package (stdlib only)
  providers/             tomtom.py, google.py, mock.py
  planner.py             sampling, history stats, recommendation
  site.py                builds dashboard data.json
  notify.py              Telegram / ntfy
site/                    static dashboard (HTML/CSS/JS, no build step)
data/                    CSV history, committed by the bot
.github/workflows/       tracker.yml (schedule + Pages deploy), leave.yml (on demand), test.yml
```

## Known limits

- GitHub's scheduled jobs can start 5–20 minutes late at busy times; samples are stored with the
  actual time and snapped to the slot, so this blurs but doesn't break the data.
- GitHub disables schedules in repos with no activity for 60 days; the bot's data commits normally
  keep it active.
- The route is whatever the provider considers fastest at that moment; it may switch between
  e.g. NH-48 and MG Road. The distance column in the CSV shows when that happens.

## Ideas for later

- "Leave now" push when live time drops below today's forecast minimum
- Telegram bot command (`/leave 30`) via a small Cloudflare Worker, instead of the GitHub app
- Rain / event days (IMD weather, cricket matches at Kotla) as features
- Multiple routes / alternate routes compared side by side
- Simple model (gradient boosting on weekday × slot × month × weather) once you have a few months of data
