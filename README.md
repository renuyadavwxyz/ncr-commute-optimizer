# NCR Commute Optimizer — when should I leave?

A fixed drive from **Point A → Point B** in Delhi NCR can take anywhere from 1h 15m to 2h
depending on when you leave. This project watches that route, learns its pattern for each weekday,
and tells you **the departure time with the shortest trip**.

- 🕖 **Best time today**: every morning you get a message like
  *"Leave 07:15 → ~1h 18m (arrive 08:33). Avoid 09:15, which takes 45 min longer."*
- ⏱️ **"I can leave any time in the next 30 min, so when exactly?"**: checks now and every 5 minutes ahead,
  and only tells you to wait if it actually saves time.
- 📊 **Dashboard**: today's travel-time curve, a weekday × departure-time heatmap, recent days.
- 🔁 **A → B, or swapped to B → A** with one setting.
- 💸 **Free to run**: GitHub Actions polls the traffic API, the data is stored in this repo as CSV,
  and the dashboard is hosted on GitHub Pages. Python standard library only, no dependencies.

```
GitHub Actions (every 15 min in your window)
       │  python -m commute run
       ▼
Traffic API ──► data/observations.csv   live travel time, measured on the spot
(TomTom or      data/forecasts.csv      provider's prediction for each departure slot
 Google)              │
                      ├──► Telegram / ntfy alert: best time to leave
                      └──► GitHub Pages dashboard
```

## Try it in 10 seconds (synthetic data, no API key)

```bash
git clone https://github.com/renuyadavwxyz/ncr-commute-optimizer.git && cd ncr-commute-optimizer
python3 -m commute demo                  # 4 weeks of made-up traffic → _site/
python3 -m http.server -d _site 8000     # open http://localhost:8000
```

Needs Python 3.11 or newer.

## Use it with real traffic data

There's no free public dataset of travel times for a specific Delhi NCR route (Uber Movement,
which had some, shut down in 2023). Real numbers come from a traffic API. You don't have to wait
weeks for history, though: providers predict future departures from their own traffic records,
so one command gives a realistic week straight away.

1. Get a free key at [developer.tomtom.com](https://developer.tomtom.com).
2. `cp .env.example .env` and fill in `TOMTOM_API_KEY`, `COMMUTE_A` and `COMMUTE_B`
   (`.env` is git-ignored).
3. Run:

```bash
python3 -m commute profile      # predicted trip time for every slot of the next 7 days (~85 requests)
python3 -m commute leave        # best moment to leave in the next 30 min
python3 -m commute build-site && python3 -m http.server -d _site 8000
```

## Run it automatically on GitHub

1. Repo → **Settings → Secrets and variables → Actions → New repository secret**:

   | Secret | Value |
   |---|---|
   | `TOMTOM_API_KEY` | your TomTom key |
   | `COMMUTE_A` | `Name|lat,lon`, e.g. `Home|28.4950,77.0895` |
   | `COMMUTE_B` | `Name|lat,lon`, e.g. `Office|28.6270,77.3650` |
   | `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID` | optional, for alerts |
   | `NTFY_TOPIC` | optional, alternative to Telegram |

2. Repo → **Settings → Pages → Source: GitHub Actions**.
3. **Actions → tracker → Run workflow** once to check it works.

From then on the `tracker` workflow runs every 15 minutes from 06:37 to 11:22 IST on weekdays,
sends the morning plan, commits new measurements and redeploys the dashboard. On Sundays it
refreshes the 7-day forecast.

> **Privacy.** In a public repo, keep your real places in the `COMMUTE_A` / `COMMUTE_B` secrets,
> not in `config.toml`. The values in `config.toml` are only examples. Use generic names like
> "Home" and "Office", because they appear on the public dashboard. The CSVs store travel times
> and distance only, never coordinates.

### Alerts

| Channel | Setup |
|---|---|
| **Telegram** (recommended) | Message `@BotFather` → `/newbot` → token. Send your bot one message, then open `https://api.telegram.org/bot<TOKEN>/getUpdates` and copy `chat.id`. |
| **ntfy.sh** | Install the ntfy app, subscribe to a long random topic name, set it as `NTFY_TOPIC`. No account needed. |

### Asking "when should I leave?" from your phone

GitHub mobile app → **Actions → leave → Run workflow** → choose 15–90 minutes (tick *Swap* for
B → A). The answer arrives on Telegram/ntfy:

```
🚗 Home → Office — flexible for the next 30 min
Leave at 07:50 (in 20 min) → ~1h 19m, arrive ~09:09
Leaving now: ~1h 28m — waiting saves 9 min
```

## Configuration (`config.toml`)

| Setting | Meaning |
|---|---|
| `[route] swap` | `true` to travel B → A. Or add `--swap` to any command for a one-off |
| `[[window]] earliest` / `latest` | the range of departure times you're willing to leave in |
| `step_minutes` | spacing between departure slots (default 15) |
| `days` | which weekdays to track |
| `notify_at` | when to send the daily "best time to leave" message |
| `arrive_by` | optional: only suggest departures that still arrive on time on a bad day |
| `[flex] within_minutes` | default flexibility for `leave` (30) |
| `[flex] min_saving_minutes` | only suggest waiting if it saves at least this much (3) |

If you change the window, also change the cron lines in `.github/workflows/tracker.yml`
(cron is in UTC; IST = UTC + 5:30).

## How the recommendation works

1. **Forecast.** The provider's predicted trip time for each slot in your window.
2. **Your history.** Live trip times measured every 15 minutes give a median and a bad-day
   (90th percentile) time for every weekday × slot.
3. **Blend.** Expected time starts as the forecast and moves toward your own median as samples
   build up (equal weight after 6). Where the provider is consistently wrong about your route,
   your history corrects it.
4. **Pick.** The upcoming slot with the lowest expected time. With `arrive_by`, only slots whose
   bad-day time still meets the deadline.

## Commands

| Command | What it does |
|---|---|
| `python -m commute leave [--within 30] [--notify]` | Best moment to leave within the next N minutes |
| `python -m commute profile [--days 7]` | Predicted trip times for every slot of the coming days |
| `python -m commute forecast [--notify]` | Forecast today's remaining slots and print the recommendation |
| `python -m commute recommend` | Today's recommendation from stored data |
| `python -m commute collect` | Record one live trip time (if inside the window) |
| `python -m commute run` | What the scheduler calls: collect, plus the daily plan when due |
| `python -m commute build-site` | Build the dashboard into `_site/` |
| `python -m commute demo` | Synthetic data in `demo-data/` + dashboard (never touches `data/`) |

Global flags: `--swap`, `--provider tomtom|google|mock`, `--data-dir`, `--now 2026-12-08T07:30`
(pretend it's a given time).

Tests: `python -m unittest discover -s tests`

## Traffic data providers

| Provider | Future departures | Notes |
|---|---|---|
| **TomTom Routing** (default) | ✅ | Free tier, easiest start |
| **Google Routes API** | ✅ | Often the most accurate in NCR. Needs billing enabled; traffic-aware calls use the *Compute Routes Pro* SKU. Set `[provider] name = "google"` and secret `GOOGLE_MAPS_API_KEY` |
| Mappls (MapmyIndia), HERE, Mapbox | — | Not built in yet. Add one by implementing `travel_time()` in `commute/providers/` (~50 lines) |

Check the provider's current free limits before polling more often. The default setup makes about
80 requests per weekday.

## Project layout

```
config.toml              route, departure window, flex settings
commute/                 Python package (standard library only)
  providers/             tomtom.py, google.py, mock.py
  planner.py             sampling, history stats, recommendation, flexible departure
  site.py                dashboard data
  notify.py              Telegram / ntfy
site/                    static dashboard (HTML/CSS/JS, no build step)
data/                    CSV history, committed by the bot
tests/                   unit tests
.github/workflows/       tracker.yml (schedule + Pages), leave.yml (on demand), test.yml
```

## Known limits

- GitHub's scheduled jobs can start 5–20 minutes late when GitHub is busy. Samples keep their real time
  and are snapped to the nearest slot.
- GitHub pauses schedules in repos with no activity for 60 days. The bot's data commits normally
  count as activity.
- The provider picks the fastest route at that moment (e.g. NH-48 vs MG Road). The distance
  column in the CSV shows when it switches.

## Ideas

- Push "leave now" when live traffic drops below today's forecast minimum
- `/leave 30` Telegram command through a small Cloudflare Worker
- Rain and event days as extra signals
- Compare several alternative routes side by side
