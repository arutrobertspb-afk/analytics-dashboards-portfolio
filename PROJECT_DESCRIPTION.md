# Analytics Dashboards — Project Overview

## What Is This

A suite of **real-time analytical dashboards** built with Python/Flask, designed for B2C travel market analysis. The system connects to a Vertica data warehouse, runs SQL aggregations on the fly, caches results in memory, and renders interactive HTML dashboards with Chart.js and custom SVG visualizations.

Everything is served as a single Flask application with modular **Blueprints** — each dashboard is a self-contained module with its own routes, SQL, caching, and frontend.

---

## Architecture

```
┌─────────────────────────────────────────────────┐
│                  Flask App (app.py)              │
│                                                  │
│  ┌──────────────┐  ┌───────────────────────────┐ │
│  │ Main Dashboard│  │  Blueprint: /may_analysis │ │
│  │   (/)         │  │  - Sankey diagram         │ │
│  │              │  │  - Sessions share chart    │ │
│  │              │  │  - Stats table             │ │
│  ├──────────────┤  ├───────────────────────────┤ │
│  │ Blueprint:   │  │  Blueprint: /saudi_board  │ │
│  │ /conflict    │  │  - Multi-destination ME   │ │
│  │ dashboard    │  │  - Booking trends          │ │
│  └──────────────┘  └───────────────────────────┘ │
│                                                  │
│  ┌──────────────────────────────────────────────┐ │
│  │         Background Data Loading               │ │
│  │  Threading + In-Memory Cache (30 min TTL)     │ │
│  └──────────────────────────────────────────────┘ │
│                                                  │
│  ┌──────────────────────────────────────────────┐ │
│  │         Vertica SQL Data Warehouse            │ │
│  └──────────────────────────────────────────────┘ │
└─────────────────────────────────────────────────┘
```

**Tech Stack:**
- **Backend:** Python 3.9, Flask 3.0, Gunicorn
- **Database:** Vertica (columnar analytics DB)
- **Frontend:** Vanilla JS, Chart.js, custom SVG (no React/Vue — everything is server-rendered HTML with inline JS)
- **Deployment:** Docker → Kubernetes (single container, fixed image tag)
- **Caching:** In-process threading + dict cache with 30-minute TTL

---

## Dashboards in Detail

### 1. May Destinations Analysis (`may_destinations_blueprint.py`)

**Purpose:** Analyze user behavior shifts in the B2C travel market — how search sessions distribute across destination countries, and whether observed changes are statistically significant or just noise.

**Components:**

#### a) Sankey Diagram — User Displacement Flow
- Shows how users who searched for specific destinations before a major market event redistributed their searches afterward
- Left side: where users searched before the event
- Right side: where those same users search now (or "No Booking" if they haven't booked)
- Interactive: hover highlights flows, click to filter
- "Hide No Booking" toggle to focus on actual conversions
- **Custom SVG rendering** — not a library, hand-built bezier curves with gradient fills

#### b) Sessions Share Line Chart — Weekly Trend (Top 20 Countries)
- Shows % share of total search sessions per country, weekly (ISO weeks)
- From January 2026 to current date
- Top 20 countries by total session volume
- **Interactive hover:** hovered line thickens + brightens, all others dim to 20% opacity
- Tooltip shows both % share and absolute session count
- Vertical "Conflict Start" marker line
- `devicePixelRatio: 2` for crisp rendering on Retina displays
- Chart.js with custom plugins for the hover interaction

#### c) All-Country Statistics Table
- Every destination country (not just top 20), with:
  - Sessions Before / Sessions After the market event
  - Total Sessions
  - Average Share % (Before vs After)
  - Change in percentage points
  - YoY Change % (current year share vs last year share)
  - **Confidence Score (1–10)** — custom algorithm combining:
    - **Effect size** (Cohen's d) — magnitude of change relative to variance
    - **Consistency** — did the change persist across weeks or was it a spike?
    - **Welch's t-test** — statistical significance of before/after difference
    - **Sample size** — more sessions = more reliable signal
    - **Magnitude** — larger absolute changes score higher
  - Direction indicator (↑ / ↓ / →)
- Fully sortable by any column (click header)
- Color-coded confidence badges (green 8-10, cyan 6-7, yellow 4-5, red/gray 1-3)

#### d) YoY Expandable Rows (In Progress)
- Click any country row → expands to show a mini bar chart
- Compares Current Year share % vs Last Year share % by ISO week
- Shows YoY % change labels on each bar pair

**Data Source:** `dbt_analytics.b2c_performance_dashboard_source_short` — pre-aggregated session counts by date, brand, country.

---

### 2. Middle East Conflict Impact Dashboard (`saudi_blueprint.py`)

**Purpose:** Track how a geopolitical conflict affects travel demand to Middle Eastern destinations, segmented by impact zone.

**Features:**
- **Multi-destination:** Saudi Arabia, Dubai, Abu Dhabi, Ras Al Khaimah, Qatar, Kuwait, Oman, Israel, Bahrain
- Dropdown selector to switch between destinations
- Yellow alert banner reminding users which destination is selected
- **Departure Mode:** Booking trends by departure country (where travelers come FROM)
- **Arrival Mode:** Booking trends by arrival pattern
- Zone classification: Direct Conflict / Closed Airspace / Indirect Impact / Transit Impact
- City-level filtering for UAE (Dubai vs Abu Dhabi vs Ras Al Khaimah)
- Baseline vs post-conflict comparison with % change calculations
- Cancel rate analysis and extension booking tracking

**Data Sources:**
- `dbt_analytics.b2c_performance_dashboard_source_short` (sessions)
- `analytics.sales_structure` (bookings, cancellations)

---

### 3. Main Dashboard (`app.py`)

The core application — a comprehensive operational dashboard covering supply/demand, booking performance, competitive positioning, and revenue metrics. This is the largest file (~280K) and serves as the main entry point.

---

## Technical Patterns

### Background Data Loading
```python
# Every SQL query runs in a background thread
# Frontend shows a loading spinner and polls until data is ready
_cache = {}
_cache_lock = threading.Lock()

def _get_cached(key, loader):
    # Check cache (30-min TTL)
    # If stale/missing, spawn thread to reload
    # Return data or None (still loading)
```

### API Pattern
```
GET /may_analysis/api/sessions_share
→ Returns JSON: {weeks, countries, series, abs_series, stats, conflict_week}

GET /may_analysis/api/sankey
→ Returns JSON: {rows: [{from, to, count, pct}, ...]}
```

### Frontend Pattern
- Single HTML page rendered via `render_template_string()` (no separate template files for blueprints)
- All CSS/JS is inline within the Python file using raw string literals (`r"""..."""`)
- Chart.js loaded from CDN
- Data fetched via `fetch()` → render functions

### Confidence Score Algorithm
```
score = weighted_average(
    effect_size_score,      # Cohen's d mapped to 1-10
    consistency_score,       # % of post-weeks showing same direction
    significance_score,      # Welch's t-test p-value mapped to 1-10
    sample_size_score,       # log-scaled session count
    magnitude_score          # absolute pp change mapped to 1-10
)
```

---

## File Structure

```
├── app.py                          # Main Flask app + primary dashboard
├── may_destinations_blueprint.py   # May analysis dashboard (Sankey + Sessions)
├── saudi_blueprint.py              # Middle East conflict dashboard
├── config.py                       # DB config (reads from environment variables)
├── data_loader.py                  # Generic Vertica data loader class
├── utils.py                        # Metric calculations, chart helpers
├── requirements.txt                # Python dependencies
├── Dockerfile                      # Docker build config
├── docker-compose.yml              # Docker Compose for local dev
├── static/
│   ├── css/
│   ├── js/
│   └── img/
└── templates/
    ├── index.html                  # Main dashboard template
    ├── conflict.html               # Conflict analysis template
    └── zen.html                    # Zen brand template
```

---

## How to Run Locally

```bash
# 1. Set environment variables (or create .env file)
export VERTICA_HOST=your_host
export VERTICA_PORT=5433
export VERTICA_USER=your_user
export VERTICA_PASSWORD=your_password
export VERTICA_DATABASE=your_db

# 2. Install dependencies
pip install -r requirements.txt

# 3. Run
python app.py
# → http://localhost:8503

# Or with gunicorn (production)
gunicorn --bind 0.0.0.0:8503 --workers 1 --threads 4 --timeout 600 app:app
```

---

## Design Decisions

1. **No frontend framework** — Chart.js + vanilla JS keeps it simple and fast. No build step, no node_modules.
2. **Inline HTML in Python** — Blueprints use `render_template_string()` instead of separate files. Keeps each dashboard fully self-contained in one file.
3. **Thread-based caching** — SQL queries can take 10-60 seconds. Background threads load data while the user sees a spinner. Cache TTL is 30 minutes.
4. **Statistical rigor** — The confidence score isn't just a heuristic. It combines effect size (Cohen's d), Welch's t-test, consistency analysis, and sample size weighting.
5. **Custom Sankey** — Built from scratch with SVG bezier paths instead of using D3-sankey or Google Charts. Full control over hover behavior, gradients, and layout.

---

## What Makes This Interesting

- **Real-time geopolitical impact analysis** — tracks how a conflict reshapes travel demand across an entire region
- **Statistical confidence scoring** — goes beyond simple before/after comparisons to quantify how trustworthy each signal is
- **Custom interactive Sankey** — hand-built SVG visualization showing user displacement flows with smooth hover interactions
- **Production-grade** — Docker + K8s deployed, handles concurrent users, graceful cache warming
