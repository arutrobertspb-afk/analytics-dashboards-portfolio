"""
Middle East — Conflict Impact Dashboard (Blueprint)
Multi-destination view: Saudi Arabia, Dubai, Abu Dhabi, Ras Al Khaimah,
Qatar, Kuwait, Oman, Israel, Bahrain.
Registered as Flask Blueprint with url_prefix='/saudi_board'.
"""

import os
import pandas as pd
import numpy as np
import vertica_python
import threading
import gc
from flask import Blueprint, jsonify, render_template_string, request
from datetime import datetime, timedelta
from config import VERTICA_CONFIG

saudi_bp = Blueprint('saudi_board', __name__, url_prefix='/saudi_board')

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
CONFLICT_START = '2026-02-28'
BASELINE_START = '2026-01-17'
BRANDS = "'zen_brand.com','www.zen_brand.com','b2b_brand.com','rt_brand.travel','b2c_brand_main','whitelabel_brand'"

BRAND_GROUP_SQL = """CASE
  WHEN s.brand_name IN ('zen_brand.com','www.zen_brand.com') THEN 'zen'
  WHEN s.brand_name = 'b2b_brand.com' THEN 'rh'
  WHEN s.brand_name = 'rt_brand.travel' THEN 'rt'
  WHEN s.brand_name IN ('b2c_brand_main','whitelabel_brand') THEN 'ost'
  ELSE 'other'
END"""

ZONE_COUNTRIES = {
    'Direct Conflict': ['Iran', 'Israel', 'Lebanon', 'Iraq', 'Syria'],
    'Closed Airspace': ['United Arab Emirates', 'Qatar', 'Bahrain', 'Kuwait',
                        'Jordan', 'Saudi Arabia'],
    'Indirect Impact': ['Turkey', 'Turkiye', 'Cyprus', 'Oman', 'Egypt'],
    'Transit Impact': ['Thailand', 'Maldives', 'Sri Lanka', 'India',
                       'Indonesia', 'Tanzania', 'Mauritius', 'Seychelles',
                       'Vietnam', 'Malaysia', 'Singapore'],
}
ALL_COUNTRIES = [c for cs in ZONE_COUNTRIES.values() for c in cs]
COUNTRY_ZONE = {}
for _z, _cs in ZONE_COUNTRIES.items():
    for _c in _cs:
        COUNTRY_ZONE[_c] = _z

COUNTRIES_SQL = ",".join(f"'{c}'" for c in ALL_COUNTRIES)

# Destination filter: load all needed countries, filter by destination in Python
DEST_COUNTRIES = ['Saudi Arabia', 'United Arab Emirates', 'Qatar', 'Kuwait', 'Oman', 'Israel', 'Bahrain']
DEST_FILTER = "AND s.country_name_en IN (" + ",".join(f"'{c}'" for c in DEST_COUNTRIES) + ")"

# Destination options for dropdown: name -> filter config
DEST_OPTIONS = {
    'Saudi Arabia': {'type': 'country', 'country': 'Saudi Arabia'},
    'Dubai': {'type': 'city', 'country': 'United Arab Emirates', 'city': 'Dubai'},
    'Abu Dhabi': {'type': 'city', 'country': 'United Arab Emirates', 'city': 'Abu Dhabi'},
    'Ras Al Khaimah': {'type': 'city', 'country': 'United Arab Emirates', 'city': 'Ras Al Khaimah'},
    'Qatar': {'type': 'country', 'country': 'Qatar'},
    'Kuwait': {'type': 'country', 'country': 'Kuwait'},
    'Oman': {'type': 'country', 'country': 'Oman'},
    'Israel': {'type': 'country', 'country': 'Israel'},
    'Bahrain': {'type': 'country', 'country': 'Bahrain'},
}
DEST_DEFAULT = 'Saudi Arabia'

# ---------------------------------------------------------------------------
# DB helper
# ---------------------------------------------------------------------------
def run_sql(sql):
    cfg = VERTICA_CONFIG.copy()
    cfg['connection_timeout'] = 30
    cfg['read_timeout'] = 180
    with vertica_python.connect(**cfg) as conn:
        cur = conn.cursor()
        cur.execute(sql)
        if cur.description is None:
            return pd.DataFrame()
        cols = [d[0] for d in cur.description]
        rows = cur.fetchall()
        return pd.DataFrame(rows, columns=cols) if rows else pd.DataFrame(columns=cols)

# ---------------------------------------------------------------------------
# Pipeline aggregation columns
# ---------------------------------------------------------------------------
_PIPE_AGG_COLS = """
       COUNT(DISTINCT CASE WHEN s.cancelled_at IS NULL THEN s.order_id END) AS active_bookings,
       COUNT(DISTINCT CASE WHEN s.cancelled_at IS NOT NULL THEN s.order_id END) AS cancelled_bookings,
       COUNT(DISTINCT s.order_id) AS total_bookings,
       COALESCE(SUM(CASE WHEN s.cancelled_at IS NULL THEN s.commission_and_override_usd ELSE 0 END), 0) AS active_commission_usd,
       COALESCE(SUM(CASE WHEN s.cancelled_at IS NOT NULL THEN s.commission_and_override_usd ELSE 0 END), 0) AS cancelled_commission_usd,
       COALESCE(SUM(CASE WHEN s.cancelled_at IS NULL THEN s.commission_and_override_rub ELSE 0 END), 0) AS active_commission_rub,
       COALESCE(SUM(CASE WHEN s.cancelled_at IS NOT NULL THEN s.commission_and_override_rub ELSE 0 END), 0) AS cancelled_commission_rub,
       COALESCE(SUM(CASE WHEN s.cancelled_at IS NULL THEN s.amount_sell_usd ELSE 0 END), 0) AS active_sell_usd,
       COALESCE(SUM(CASE WHEN s.cancelled_at IS NOT NULL THEN s.amount_sell_usd ELSE 0 END), 0) AS cancelled_sell_usd"""

# ---------------------------------------------------------------------------
# SQL queries — filtered to Middle East destinations
# ---------------------------------------------------------------------------

# LY pipeline dates
_ly_pipe_start = (pd.to_datetime(BASELINE_START) - pd.DateOffset(years=1)).strftime('%Y-%m-%d')
_ly_pipe_end = '2025-12-31'

# ---- CHART SQL (bp_day x brand_group) ----

PIPE_DEPARTURE_CHART_SQL = f"""
SELECT b.departure_date::date AS bp_day,
       {BRAND_GROUP_SQL} AS brand_group,
       s.country_name_en AS destination,
       COALESCE(NULLIF(s.city_name_en, ''), 'Unknown') AS city,
{_PIPE_AGG_COLS}
FROM analytics_dw.sales_data s
JOIN public.booking b ON s.order_id = b.id
WHERE s.brand_name IN ({BRANDS})
  AND b.departure_date >= '{BASELINE_START}'
  AND b.departure_date <= '2026-12-31'
  {DEST_FILTER}
GROUP BY 1,2,3,4 ORDER BY 1
"""

PIPE_ARRIVAL_CHART_SQL = f"""
SELECT b.arrival_date::date AS bp_day,
       {BRAND_GROUP_SQL} AS brand_group,
       s.country_name_en AS destination,
       COALESCE(NULLIF(s.city_name_en, ''), 'Unknown') AS city,
{_PIPE_AGG_COLS}
FROM analytics_dw.sales_data s
JOIN public.booking b ON s.order_id = b.id
WHERE s.brand_name IN ({BRANDS})
  AND b.arrival_date >= '{BASELINE_START}'
  AND b.arrival_date <= '2026-12-31'
  {DEST_FILTER}
GROUP BY 1,2,3,4 ORDER BY 1
"""

LY_PIPE_DEPARTURE_CHART_SQL = f"""
SELECT b.departure_date::date AS bp_day,
       CASE
         WHEN s.brand_name IN ('zen_brand.com','www.zen_brand.com') THEN 'zen'
         WHEN s.brand_name = 'b2b_brand.com' THEN 'rh'
         WHEN s.brand_name = 'rt_brand.travel' THEN 'rt'
         WHEN s.brand_name IN ('b2c_brand_main','whitelabel_brand') THEN 'ost'
         ELSE 'other'
       END AS brand_group,
       s.country_name_en AS destination,
       COALESCE(NULLIF(s.city_name_en, ''), 'Unknown') AS city,
{_PIPE_AGG_COLS}
FROM analytics_dw.sales_data s
JOIN public.booking b ON s.order_id = b.id
WHERE s.brand_name IN ({BRANDS})
  AND b.departure_date >= '{_ly_pipe_start}'
  AND b.departure_date <= '{_ly_pipe_end}'
  {DEST_FILTER}
GROUP BY 1,2,3,4 ORDER BY 1
"""

LY_PIPE_ARRIVAL_CHART_SQL = f"""
SELECT b.arrival_date::date AS bp_day,
       CASE
         WHEN s.brand_name IN ('zen_brand.com','www.zen_brand.com') THEN 'zen'
         WHEN s.brand_name = 'b2b_brand.com' THEN 'rh'
         WHEN s.brand_name = 'rt_brand.travel' THEN 'rt'
         WHEN s.brand_name IN ('b2c_brand_main','whitelabel_brand') THEN 'ost'
         ELSE 'other'
       END AS brand_group,
       s.country_name_en AS destination,
       COALESCE(NULLIF(s.city_name_en, ''), 'Unknown') AS city,
{_PIPE_AGG_COLS}
FROM analytics_dw.sales_data s
JOIN public.booking b ON s.order_id = b.id
WHERE s.brand_name IN ({BRANDS})
  AND b.arrival_date >= '{_ly_pipe_start}'
  AND b.arrival_date <= '{_ly_pipe_end}'
  {DEST_FILTER}
GROUP BY 1,2,3,4 ORDER BY 1
"""

# ---- DETAIL SQL (bp_day x user_country x brand_group) ----

PIPELINE_DEPARTURE_SQL = f"""
SELECT b.departure_date::date AS bp_day,
       COALESCE(NULLIF(s.user_country_name_en, ''), 'None') AS user_country,
       s.country_name_en AS destination,
       COALESCE(NULLIF(s.city_name_en, ''), 'Unknown') AS city,
       {BRAND_GROUP_SQL} AS brand_group,
{_PIPE_AGG_COLS}
FROM analytics_dw.sales_data s
JOIN public.booking b ON s.order_id = b.id
WHERE s.brand_name IN ({BRANDS})
  AND b.departure_date >= '{BASELINE_START}'
  AND b.departure_date <= '2026-12-31'
  {DEST_FILTER}
GROUP BY 1,2,3,4,5
"""

PIPELINE_ARRIVAL_SQL = f"""
SELECT b.arrival_date::date AS bp_day,
       COALESCE(NULLIF(s.user_country_name_en, ''), 'None') AS user_country,
       s.country_name_en AS destination,
       COALESCE(NULLIF(s.city_name_en, ''), 'Unknown') AS city,
       {BRAND_GROUP_SQL} AS brand_group,
{_PIPE_AGG_COLS}
FROM analytics_dw.sales_data s
JOIN public.booking b ON s.order_id = b.id
WHERE s.brand_name IN ({BRANDS})
  AND b.arrival_date >= '{BASELINE_START}'
  AND b.arrival_date <= '2026-12-31'
  {DEST_FILTER}
GROUP BY 1,2,3,4,5
"""

LY_PIPELINE_DEPARTURE_SQL = f"""
SELECT b.departure_date::date AS bp_day,
       COALESCE(NULLIF(s.user_country_name_en, ''), 'None') AS user_country,
       s.country_name_en AS destination,
       COALESCE(NULLIF(s.city_name_en, ''), 'Unknown') AS city,
       CASE
         WHEN s.brand_name IN ('zen_brand.com','www.zen_brand.com') THEN 'zen'
         WHEN s.brand_name = 'b2b_brand.com' THEN 'rh'
         WHEN s.brand_name = 'rt_brand.travel' THEN 'rt'
         WHEN s.brand_name IN ('b2c_brand_main','whitelabel_brand') THEN 'ost'
         ELSE 'other'
       END AS brand_group,
{_PIPE_AGG_COLS}
FROM analytics_dw.sales_data s
JOIN public.booking b ON s.order_id = b.id
WHERE s.brand_name IN ({BRANDS})
  AND b.departure_date >= '{_ly_pipe_start}'
  AND b.departure_date <= '{_ly_pipe_end}'
  {DEST_FILTER}
GROUP BY 1,2,3,4,5
"""

LY_PIPELINE_ARRIVAL_SQL = f"""
SELECT b.arrival_date::date AS bp_day,
       COALESCE(NULLIF(s.user_country_name_en, ''), 'None') AS user_country,
       s.country_name_en AS destination,
       COALESCE(NULLIF(s.city_name_en, ''), 'Unknown') AS city,
       CASE
         WHEN s.brand_name IN ('zen_brand.com','www.zen_brand.com') THEN 'zen'
         WHEN s.brand_name = 'b2b_brand.com' THEN 'rh'
         WHEN s.brand_name = 'rt_brand.travel' THEN 'rt'
         WHEN s.brand_name IN ('b2c_brand_main','whitelabel_brand') THEN 'ost'
         ELSE 'other'
       END AS brand_group,
{_PIPE_AGG_COLS}
FROM analytics_dw.sales_data s
JOIN public.booking b ON s.order_id = b.id
WHERE s.brand_name IN ({BRANDS})
  AND b.arrival_date >= '{_ly_pipe_start}'
  AND b.arrival_date <= '{_ly_pipe_end}'
  {DEST_FILTER}
GROUP BY 1,2,3,4,5
"""

# ---- REBOOK SQL ----
REBOOK_UG_SQL = f"""
WITH cancellers AS (
    SELECT DISTINCT
        b.user_id,
        COALESCE(NULLIF(s.user_country_name_en, ''), 'None') AS user_country,
        {BRAND_GROUP_SQL} AS brand_group,
        s.country_name_en AS cancel_destination,
        COALESCE(NULLIF(s.city_name_en, ''), 'Unknown') AS cancel_city
    FROM analytics_dw.sales_data s
    JOIN public.booking b ON s.order_id = b.id
    WHERE s.brand_name IN ({BRANDS})
      AND s.cancelled_at IS NOT NULL
      AND DATE(s.cancelled_at) >= '{CONFLICT_START}'
      AND COALESCE(NULLIF(s.user_country_name_en, ''), 'None') IN ({COUNTRIES_SQL})
      AND b.user_id IS NOT NULL AND b.user_id > 0
      {DEST_FILTER}
)
SELECT
    c.user_country,
    c.brand_group,
    c.cancel_destination AS destination,
    c.cancel_city AS city,
    s2.country_name_en                               AS rebook_destination,
    COUNT(DISTINCT c.user_id)                        AS users,
    COUNT(DISTINCT s2.order_id)                      AS bookings,
    COALESCE(SUM(s2.commission_and_override_usd), 0) AS commission_usd,
    COALESCE(SUM(s2.commission_and_override_rub), 0) AS commission_rub
FROM cancellers c
JOIN public.booking b2 ON b2.user_id = c.user_id
JOIN analytics_dw.sales_data s2 ON s2.order_id = b2.id
WHERE s2.brand_name IN ({BRANDS})
  AND s2.cancelled_at IS NULL
  AND DATE(s2.created_at) >= '{CONFLICT_START}'
GROUP BY 1, 2, 3, 4, 5
ORDER BY users DESC
"""

# ---- EXTENSION SQL ----
EXTENSION_UG_SQL = f"""
WITH stayed AS (
    SELECT DISTINCT
        b.user_id,
        s.order_id,
        s.country_name_en                                AS destination,
        COALESCE(NULLIF(s.city_name_en, ''), 'Unknown') AS city,
        COALESCE(NULLIF(s.user_country_name_en, ''), 'None') AS user_country,
        {BRAND_GROUP_SQL} AS brand_group,
        b.departure_date
    FROM analytics_dw.sales_data s
    JOIN public.booking b ON s.order_id = b.id
    WHERE s.brand_name IN ({BRANDS})
      AND s.cancelled_at IS NULL
      AND COALESCE(NULLIF(s.user_country_name_en, ''), 'None') IN ({COUNTRIES_SQL})
      AND b.departure_date >= '{CONFLICT_START}'
      AND b.user_id IS NOT NULL AND b.user_id > 0
      {DEST_FILTER}
)
SELECT
    st.user_country,
    st.brand_group,
    st.destination,
    st.city,
    COUNT(DISTINCT st.user_id)                       AS users,
    COUNT(DISTINCT s2.order_id)                      AS ext_bookings,
    COALESCE(SUM(s2.commission_and_override_usd), 0) AS commission_usd,
    COALESCE(SUM(s2.commission_and_override_rub), 0) AS commission_rub
FROM stayed st
JOIN public.booking b2 ON b2.user_id = st.user_id
JOIN analytics_dw.sales_data s2 ON s2.order_id = b2.id
WHERE s2.brand_name IN ({BRANDS})
  AND s2.country_name_en = st.destination
  AND s2.cancelled_at IS NULL
  AND DATE(s2.created_at) >= '{CONFLICT_START}'
  AND DATE(s2.created_at) <= st.departure_date
  AND s2.order_id != st.order_id
  AND b2.arrival_date <= st.departure_date
  AND b2.departure_date > st.departure_date
GROUP BY 1, 2, 3, 4
ORDER BY users DESC
"""


# ---------------------------------------------------------------------------
# Cache — phased loading (own cache, independent from main conflict dashboard)
# ---------------------------------------------------------------------------
_cache = {}
_loading_lock = threading.Lock()
_loading_phase = None
_arrival_error = None
_arrival_retries = 0

_FRESH_SEC = 600


def is_data_ready():
    ts = _cache.get('_ts_core')
    return bool(ts and (datetime.now() - ts).seconds < _FRESH_SEC)


def is_extra_ready():
    return bool(_cache.get('_ts_extra'))


def is_arrival_ready():
    return bool(_cache.get('_ts_arrival'))


_NUM_COLS = ['active_bookings', 'cancelled_bookings', 'total_bookings',
             'active_commission_usd', 'cancelled_commission_usd',
             'active_commission_rub', 'cancelled_commission_rub',
             'active_sell_usd', 'cancelled_sell_usd']


def _run_queries(conn, queries):
    for key, sql in queries:
        print(f"[Saudi] Loading {key}...")
        try:
            cur = conn.cursor()
            cur.execute(sql)
            if cur.description:
                cols = [d[0] for d in cur.description]
                rows = cur.fetchall()
                _cache[key] = pd.DataFrame(rows, columns=cols) if rows else pd.DataFrame(columns=cols)
            else:
                _cache[key] = pd.DataFrame()
            print(f"[Saudi] {key}: {len(_cache[key])} rows")
        except Exception as qe:
            print(f"[Saudi] ERROR loading {key}: {qe}")
            _cache[key] = pd.DataFrame()


def _get_cfg():
    cfg = VERTICA_CONFIG.copy()
    cfg['connection_timeout'] = 60
    cfg['read_timeout'] = 900
    return cfg


def trigger_background_load():
    global _loading_phase
    if _loading_phase or is_data_ready():
        return
    with _loading_lock:
        if _loading_phase or is_data_ready():
            return
        _loading_phase = 'core'

    def _bg():
        global _loading_phase
        try:
            _load_core()
        except Exception as e:
            print(f"[Saudi] Background core load error: {e}")
        finally:
            _loading_phase = None
            _trigger_extra_load()

    threading.Thread(target=_bg, daemon=True).start()


def _trigger_extra_load():
    global _loading_phase
    if _loading_phase or is_extra_ready():
        return
    with _loading_lock:
        if _loading_phase or is_extra_ready():
            return
        _loading_phase = 'extra'

    def _bg():
        global _loading_phase
        try:
            _load_extra()
        except Exception as e:
            print(f"[Saudi] Background extra load error: {e}")
        finally:
            _loading_phase = None

    threading.Thread(target=_bg, daemon=True).start()


def trigger_arrival_load():
    global _loading_phase, _arrival_error, _arrival_retries
    if _loading_phase or is_arrival_ready():
        return
    if _arrival_retries >= 3:
        return
    with _loading_lock:
        if _loading_phase or is_arrival_ready():
            return
        _loading_phase = 'arrival'
        _arrival_retries += 1

    def _bg():
        global _loading_phase, _arrival_error
        try:
            _load_arrival()
            _arrival_error = None
        except Exception as e:
            _arrival_error = str(e)
            print(f"[Saudi] Background arrival load error: {e}")
        finally:
            _loading_phase = None

    threading.Thread(target=_bg, daemon=True).start()


def _load_core():
    if is_data_ready():
        return
    for k in ['pipe_arrival', 'pipe_arrival_chart', 'ly_pipe_arrival', 'ly_pipe_arrival_chart']:
        _cache.pop(k, None)
    _cache.pop('_ts_arrival', None)
    gc.collect()
    _cache['yesterday'] = (datetime.now() - timedelta(days=1)).strftime('%Y-%m-%d')

    chart_queries = [
        ('pipe_departure_chart', PIPE_DEPARTURE_CHART_SQL),
        ('ly_pipe_departure_chart', LY_PIPE_DEPARTURE_CHART_SQL),
    ]
    print("[Saudi] Phase 1a (chart): loading departure chart data...")
    with vertica_python.connect(**_get_cfg()) as conn:
        _run_queries(conn, chart_queries)
    _cache['_ts_core'] = datetime.now()
    print("[Saudi] Phase 1a done.")

    detail_queries = [
        ('pipe_departure', PIPELINE_DEPARTURE_SQL),
        ('ly_pipe_departure', LY_PIPELINE_DEPARTURE_SQL),
    ]
    print("[Saudi] Phase 1b (detail): loading departure detail data...")
    with vertica_python.connect(**_get_cfg()) as conn:
        _run_queries(conn, detail_queries)
    for key in ['pipe_departure', 'ly_pipe_departure']:
        df = _cache.get(key)
        if df is not None and not df.empty:
            cols = [c for c in _NUM_COLS if c in df.columns]
            for c in cols:
                df[c] = pd.to_numeric(df[c], downcast='integer' if 'bookings' in c else 'float')
            print(f"[Saudi] {key}: {len(df)} rows")
    print("[Saudi] Phase 1b done.")


def _load_extra():
    if is_extra_ready():
        return
    queries = [
        ('rebook', REBOOK_UG_SQL),
        ('extension', EXTENSION_UG_SQL),
    ]
    print("[Saudi] Phase 2 (extra): loading rebook + extension...")
    with vertica_python.connect(**_get_cfg()) as conn:
        _run_queries(conn, queries)
    _cache['_ts_extra'] = datetime.now()
    print("[Saudi] Phase 2 done.")


def _load_arrival():
    if is_arrival_ready():
        return
    _cache['yesterday'] = (datetime.now() - timedelta(days=1)).strftime('%Y-%m-%d')

    chart_queries = [
        ('pipe_arrival_chart', PIPE_ARRIVAL_CHART_SQL),
        ('ly_pipe_arrival_chart', LY_PIPE_ARRIVAL_CHART_SQL),
    ]
    print("[Saudi] Phase 3a (arrival chart): loading...")
    with vertica_python.connect(**_get_cfg()) as conn:
        _run_queries(conn, chart_queries)
    _cache['_ts_arrival'] = datetime.now()
    print("[Saudi] Phase 3a done.")

    detail_queries = [
        ('pipe_arrival', PIPELINE_ARRIVAL_SQL),
        ('ly_pipe_arrival', LY_PIPELINE_ARRIVAL_SQL),
    ]
    print("[Saudi] Phase 3b (arrival detail): loading...")
    try:
        with vertica_python.connect(**_get_cfg()) as conn:
            _run_queries(conn, detail_queries)
        for key in ['pipe_arrival', 'ly_pipe_arrival']:
            df = _cache.get(key)
            if df is not None and not df.empty:
                cols = [c for c in _NUM_COLS if c in df.columns]
                for c in cols:
                    df[c] = pd.to_numeric(df[c], downcast='integer' if 'bookings' in c else 'float')
                print(f"[Saudi] {key}: {len(df)} rows")
        print("[Saudi] Phase 3b done.")
    except Exception as e:
        print(f"[Saudi] Phase 3b arrival detail failed: {e}")



# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _filter_brands(df, brand):
    """No brand filter in Saudi board — always show all brands combined."""
    # brand parameter ignored — all brands always combined
    return df


def _filter_destination(df, dest_name):
    """Filter DataFrame by selected destination."""
    if dest_name not in DEST_OPTIONS:
        dest_name = DEST_DEFAULT
    opt = DEST_OPTIONS[dest_name]
    if opt['type'] == 'city':
        mask = (df['destination'] == opt['country'])
        if 'city' in df.columns:
            mask = mask & (df['city'] == opt['city'])
        return df[mask]
    else:
        return df[df['destination'] == opt['country']]


def _chart_only_response(chart_df, bp_mode, currency, date_from, date_to, empty_resp, dest=DEST_DEFAULT):
    df = chart_df.copy()
    df = _filter_destination(df, dest)
    df['bp_day'] = pd.to_datetime(df['bp_day'])
    ac_col = f'active_commission_{currency}'
    cc_col = f'cancelled_commission_{currency}'
    df['active_commission'] = df[ac_col].astype(float)
    df['cancelled_commission'] = df[cc_col].astype(float)
    for c in ['active_bookings', 'cancelled_bookings', 'total_bookings']:
        df[c] = df[c].astype(int)
    dt_from = pd.to_datetime(date_from) if date_from else None
    dt_to = pd.to_datetime(date_to) if date_to else None
    if dt_from:
        df = df[df['bp_day'] >= dt_from]
    if dt_to:
        df = df[df['bp_day'] <= dt_to]
    agg = df.groupby('bp_day').agg(
        active_bookings=('active_bookings', 'sum'),
        cancelled_bookings=('cancelled_bookings', 'sum'),
        total_bookings=('total_bookings', 'sum'),
        active_commission=('active_commission', 'sum'),
        cancelled_commission=('cancelled_commission', 'sum'),
    ).reset_index().sort_values('bp_day')
    days = [{'day': r['bp_day'].strftime('%Y-%m-%d'), 'active': int(r['active_bookings']),
             'cancelled': int(r['cancelled_bookings']), 'total': int(r['total_bookings']),
             'active_comm': round(float(r['active_commission']), 2),
             'cancelled_comm': round(float(r['cancelled_commission']), 2)} for _, r in agg.iterrows()]
    ly_chart_key = ('ly_pipe_departure_chart' if bp_mode == 'departure' else 'ly_pipe_arrival_chart')
    ly_chart = _cache.get(ly_chart_key, pd.DataFrame())
    ly_days = []
    if not ly_chart.empty:
        ly = ly_chart.copy()
        ly = _filter_destination(ly, dest)
        ly['bp_day'] = pd.to_datetime(ly['bp_day'])
        ly['aligned_day'] = ly['bp_day'] + pd.DateOffset(years=1)
        for c in ['active_bookings', 'cancelled_bookings', 'total_bookings']:
            ly[c] = ly[c].astype(int)
        if dt_from:
            ly = ly[ly['aligned_day'] >= dt_from]
        if dt_to:
            ly = ly[ly['aligned_day'] <= dt_to]
        if not ly.empty:
            la = ly.groupby('aligned_day').agg(active=('active_bookings', 'sum'), cancelled=('cancelled_bookings', 'sum'), total=('total_bookings', 'sum')).reset_index().sort_values('aligned_day')
            ly_days = [{'day': r['aligned_day'].strftime('%Y-%m-%d'), 'active': int(r['active']),
                        'cancelled': int(r['cancelled']), 'total': int(r['total'])} for _, r in la.iterrows()]
    resp = dict(empty_resp)
    resp['days'] = days
    resp['ly_days'] = ly_days
    resp['detail_loading'] = True
    resp['destinations'] = list(DEST_OPTIONS.keys())
    return jsonify(resp)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@saudi_bp.route('/')
def index():
    return render_template_string(SAUDI_HTML_TEMPLATE)


@saudi_bp.route('/api/status')
def api_status():
    if is_data_ready():
        return jsonify({'status': 'ready'})
    trigger_background_load()
    return jsonify({'status': 'loading'})


@saudi_bp.route('/api/pipeline')
def api_pipeline():
    bp_mode = request.args.get('bp_mode', 'departure')

    if bp_mode == 'arrival':
        if not is_arrival_ready():
            if _arrival_retries >= 3 and _arrival_error:
                return jsonify({'error': f'Arrival data failed to load after 3 attempts: {_arrival_error}'}), 500
            if not is_data_ready():
                trigger_background_load()
                return jsonify({'status': 'loading'}), 202
            trigger_arrival_load()
            return jsonify({'status': 'loading'}), 202
    else:
        if not is_data_ready():
            trigger_background_load()
            return jsonify({'status': 'loading'}), 202
        if _cache.get('pipe_departure') is None or _cache['pipe_departure'].empty:
            _cache.pop('_ts_core', None)
            trigger_background_load()
            return jsonify({'status': 'loading'}), 202

    brand = request.args.get('brand', 'all')
    dest = request.args.get('destination', DEST_DEFAULT)
    zone_filter = request.args.get('zones', '')
    uc_filter = request.args.get('user_countries', '')
    date_from = request.args.get('date_from', '')
    date_to = request.args.get('date_to', '')
    currency = request.args.get('currency', 'usd')
    if currency not in ('usd', 'rub'):
        currency = 'usd'

    empty_resp = {'days': [], 'user_countries': [],
                  'zones': list(ZONE_COUNTRIES.keys()) + ['Other', 'None'],
                  'ly_days': [],
                  'conflict_start': CONFLICT_START, 'currency': currency,
                  'destinations': list(DEST_OPTIONS.keys())}

    key = 'pipe_departure' if bp_mode == 'departure' else 'pipe_arrival'
    chart_key = key + '_chart'
    df = _cache.get(key, pd.DataFrame())

    if df.empty:
        chart_df = _cache.get(chart_key, pd.DataFrame())
        if not chart_df.empty:
            return _chart_only_response(chart_df, bp_mode, currency, date_from, date_to, empty_resp, dest=dest)
        return jsonify(empty_resp)

    ac_col = f'active_commission_{currency}'
    cc_col = f'cancelled_commission_{currency}'

    df = df.copy()
    df = _filter_destination(df, dest)
    df['bp_day'] = pd.to_datetime(df['bp_day'])
    df['zone'] = df['user_country'].map(lambda x: COUNTRY_ZONE.get(x, 'None' if x == 'None' else 'Other'))
    df['active_commission'] = df[ac_col].astype(float)
    df['cancelled_commission'] = df[cc_col].astype(float)
    df['cancelled_sell'] = df['cancelled_sell_usd'].astype(float)
    for c in ['active_bookings', 'cancelled_bookings', 'total_bookings']:
        df[c] = df[c].astype(int)

    all_ucs = sorted(df.groupby('user_country')['total_bookings'].sum()
                     .sort_values(ascending=False).index.tolist())

    # Parse filters
    zones_sel = [z.strip() for z in zone_filter.split(',') if z.strip()] if zone_filter else []
    ucs_sel = [u.strip() for u in uc_filter.split(',') if u.strip()] if uc_filter else []
    zone_countries = []
    if zones_sel:
        for z in zones_sel:
            zone_countries.extend(ZONE_COUNTRIES.get(z, []))
    dt_from = pd.to_datetime(date_from) if date_from else None
    dt_to = pd.to_datetime(date_to) if date_to else None

    if brand and brand != 'all':
        df = df[df['brand_group'] == brand]
    if zone_countries:
        df = df[df['user_country'].isin(zone_countries)]
    if ucs_sel:
        df = df[df['user_country'].isin(ucs_sel)]

    # Keep full df for excess/at-risk calculations (no date filter)
    df_full = df.copy()

    # Apply date range filter ONLY for chart display
    if dt_from:
        df = df[df['bp_day'] >= dt_from]
    if dt_to:
        df = df[df['bp_day'] <= dt_to]

    if df_full.empty:
        empty_resp['user_countries'] = all_ucs
        return jsonify(empty_resp)

    # Aggregate CY by day (date-filtered for chart)
    agg = df.groupby('bp_day').agg(
        active_bookings=('active_bookings', 'sum'),
        cancelled_bookings=('cancelled_bookings', 'sum'),
        total_bookings=('total_bookings', 'sum'),
        active_commission=('active_commission', 'sum'),
        cancelled_commission=('cancelled_commission', 'sum'),
    ).reset_index().sort_values('bp_day')

    days = []
    for _, r in agg.iterrows():
        days.append({
            'day': r['bp_day'].strftime('%Y-%m-%d'),
            'active': int(r['active_bookings']),
            'cancelled': int(r['cancelled_bookings']),
            'total': int(r['total_bookings']),
            'active_comm': round(float(r['active_commission']), 2),
            'cancelled_comm': round(float(r['cancelled_commission']), 2),
        })

    cs_dt = pd.to_datetime(CONFLICT_START)
    # Use df_full (no date filter) for baseline/excess calculations
    bl_part = df_full[df_full['bp_day'] < cs_dt]
    conf_part = df_full[df_full['bp_day'] >= cs_dt]

    # Baseline cancel rate (single destination, so just overall)
    bl_rate = 0
    if not bl_part.empty:
        bl_total = int(bl_part['total_bookings'].sum())
        bl_cancelled = int(bl_part['cancelled_bookings'].sum())
        if bl_total > 0:
            bl_rate = bl_cancelled / bl_total

    # Conflict period stats (always full period, not date-filtered)
    conf_total = int(conf_part['total_bookings'].sum()) if not conf_part.empty else 0
    conf_cancelled = int(conf_part['cancelled_bookings'].sum()) if not conf_part.empty else 0
    conf_canc_comm = float(conf_part['cancelled_commission'].sum()) if not conf_part.empty else 0
    conf_canc_sell = float(conf_part['cancelled_sell'].sum()) if not conf_part.empty else 0
    expected = round(conf_total * bl_rate)
    excess = max(0, conf_cancelled - expected)
    excess_comm = round(conf_canc_comm * (excess / conf_cancelled), 2) if conf_cancelled > 0 and excess > 0 else 0
    excess_sell = round(conf_canc_sell * (excess / conf_cancelled), 2) if conf_cancelled > 0 and excess > 0 else 0
    cancel_rate = round(conf_cancelled / conf_total * 100, 1) if conf_total > 0 else 0

    dest_rows = [{
        'destination': dest,
        'active': int(conf_part['active_bookings'].sum()) if not conf_part.empty else 0,
        'cancelled': conf_cancelled,
        'total': conf_total,
        'cancel_rate': cancel_rate,
        'baseline_rate': round(bl_rate * 100, 1),
        'excess': excess,
        'excess_comm': round(excess_comm, 2),
        'excess_sell': round(excess_sell, 2),
        'active_comm': round(float(conf_part['active_commission'].sum()), 2) if not conf_part.empty else 0,
        'cancelled_comm': round(conf_canc_comm, 2),
    }]

    t_active = int(conf_part['active_bookings'].sum()) if not conf_part.empty else 0
    t_cancelled = conf_cancelled
    t_total = conf_total
    t_rate = cancel_rate

    # LY data
    ly_key = 'ly_pipe_departure' if bp_mode == 'departure' else 'ly_pipe_arrival'
    ly_raw = _cache.get(ly_key, pd.DataFrame())
    ly_days_list = []
    ly_dest_cr = {}
    if not ly_raw.empty:
        ly = ly_raw.copy()
        ly = _filter_destination(ly, dest)
        ly['bp_day'] = pd.to_datetime(ly['bp_day'])
        ly['zone'] = ly['user_country'].map(lambda x: COUNTRY_ZONE.get(x, 'None' if x == 'None' else 'Other'))
        for c in ['active_bookings', 'cancelled_bookings', 'total_bookings']:
            ly[c] = ly[c].astype(int)

        if brand and brand != 'all':
            ly = ly[ly['brand_group'] == brand]
        if zone_countries:
            ly = ly[ly['user_country'].isin(zone_countries)]
        if ucs_sel:
            ly = ly[ly['user_country'].isin(ucs_sel)]

        if not ly.empty:
            ly['aligned_day'] = ly['bp_day'] + pd.DateOffset(years=1)
            if dt_from:
                ly = ly[ly['aligned_day'] >= dt_from]
            if dt_to:
                ly = ly[ly['aligned_day'] <= dt_to]

            if not ly.empty:
                ly_agg = ly.groupby('aligned_day').agg(
                    active=('active_bookings', 'sum'),
                    cancelled=('cancelled_bookings', 'sum'),
                    total=('total_bookings', 'sum'),
                ).reset_index().sort_values('aligned_day')
                for _, r in ly_agg.iterrows():
                    ly_days_list.append({
                        'day': r['aligned_day'].strftime('%Y-%m-%d'),
                        'active': int(r['active']),
                        'cancelled': int(r['cancelled']),
                        'total': int(r['total']),
                    })

                ly_conf = ly[ly['aligned_day'] >= cs_dt]
                if not ly_conf.empty:
                    ly_t = int(ly_conf['total_bookings'].sum())
                    ly_c = int(ly_conf['cancelled_bookings'].sum())
                    if ly_t > 0:
                        ly_dest_cr[dest] = round(ly_c / ly_t * 100, 1)

    # Add cancel_rate_yoy to dest_rows
    for row in dest_rows:
        ly_cr = ly_dest_cr.get(row['destination'])
        if ly_cr is not None and ly_cr > 0:
            row['cancel_rate_yoy'] = round((row['cancel_rate'] - ly_cr) / ly_cr * 100, 1)
        else:
            row['cancel_rate_yoy'] = None

    # Recovery
    rec_col = f'commission_{currency}'
    rb_df = _cache.get('rebook', pd.DataFrame())
    ext_df = _cache.get('extension', pd.DataFrame())

    def _apply_entity_filters(rdf):
        if rdf.empty:
            return rdf
        # Filter by destination
        rdf = _filter_destination(rdf, dest)
        if zone_countries and 'user_country' in rdf.columns:
            rdf = rdf[rdf['user_country'].isin(zone_countries)]
        if ucs_sel and 'user_country' in rdf.columns:
            rdf = rdf[rdf['user_country'].isin(ucs_sel)]
        return rdf

    rb_df = _apply_entity_filters(rb_df)
    ext_df = _apply_entity_filters(ext_df)

    total_rebook_comm = 0.0
    total_ext_comm = 0.0
    rb_users = 0
    ext_users = 0

    if not rb_df.empty and rec_col in rb_df.columns:
        rb_df[rec_col] = rb_df[rec_col].astype(float)
        total_rebook_comm = float(rb_df[rec_col].sum())
        rb_users = int(rb_df['users'].sum())

    if not ext_df.empty and rec_col in ext_df.columns:
        ext_df[rec_col] = ext_df[rec_col].astype(float)
        total_ext_comm = float(ext_df[rec_col].sum())
        ext_users = int(ext_df['users'].sum())

    total_recovery_comm = total_rebook_comm + total_ext_comm

    for row in dest_rows:
        row['rebook_comm'] = round(total_rebook_comm, 2)
        row['ext_comm'] = round(total_ext_comm, 2)
        row['recovery_comm'] = round(total_recovery_comm, 2)
        row['net_loss_comm'] = round(row['excess_comm'] - total_recovery_comm, 2)

    # Prediction
    conflict_days_elapsed = max(1, (pd.to_datetime(_cache['yesterday']) - cs_dt).days)
    total_excess_comm = sum(r['excess_comm'] for r in dest_rows)
    total_excess = sum(r['excess'] for r in dest_rows)
    daily_excess_comm = total_excess_comm / conflict_days_elapsed
    daily_excess = total_excess / conflict_days_elapsed
    daily_recovery = total_recovery_comm / conflict_days_elapsed
    daily_net = daily_excess_comm - daily_recovery
    days_to_eoy = max(1, (datetime(2026, 12, 31) - datetime.now()).days)
    prediction = {
        'days_elapsed': conflict_days_elapsed,
        'total_excess': total_excess,
        'total_excess_comm': round(total_excess_comm, 2),
        'daily_excess_comm': round(daily_excess_comm, 2),
        'daily_excess': round(daily_excess, 2),
        'month_1': round(daily_excess_comm * 30, 2),
        'month_3': round(daily_excess_comm * 90, 2),
        'month_6': round(daily_excess_comm * days_to_eoy, 2),
        'total_recovery_comm': round(total_recovery_comm, 2),
        'rebook_comm': round(total_rebook_comm, 2),
        'ext_comm': round(total_ext_comm, 2),
        'rebook_users': rb_users,
        'ext_users': ext_users,
        'net_loss_comm': round(total_excess_comm - total_recovery_comm, 2),
        'net_month_1': round(daily_net * 30, 2),
        'net_month_3': round(daily_net * 90, 2),
        'net_month_6': round(daily_net * days_to_eoy, 2),
    }

    return jsonify({
        'days': days,
        'user_countries': all_ucs,
        'zones': list(ZONE_COUNTRIES.keys()) + ['Other', 'None'],
        'conflict_start': CONFLICT_START,
        'currency': currency,
        'destinations': list(DEST_OPTIONS.keys()),
        'dest_rows': dest_rows,
        'ly_days': ly_days_list,
        'prediction': prediction,
        'totals': {
            'active': t_active, 'cancelled': t_cancelled, 'total': t_total,
            'cancel_rate': t_rate,
            'active_comm': round(float(conf_part['active_commission'].sum()), 2) if not conf_part.empty else 0,
            'cancelled_comm': round(conf_canc_comm, 2),
        }
    })


@saudi_bp.route('/api/predict')
def api_predict():
    bp_mode = request.args.get('bp_mode', 'departure')
    currency = request.args.get('currency', 'usd')
    dest = request.args.get('destination', DEST_DEFAULT)
    zone_filter = request.args.get('zones', '')
    uc_filter = request.args.get('user_countries', '')
    if currency not in ('usd', 'rub'):
        currency = 'usd'

    key = 'pipe_departure' if bp_mode == 'departure' else 'pipe_arrival'
    df = _cache.get(key, pd.DataFrame())
    if df.empty:
        return jsonify({'dest_rows': [], 'summary': {}, 'currency': currency})

    df = df.copy()
    df = _filter_destination(df, dest)
    df['bp_day'] = pd.to_datetime(df['bp_day'])
    df['zone'] = df['user_country'].map(lambda x: COUNTRY_ZONE.get(x, 'None' if x == 'None' else 'Other'))
    df['active_bookings'] = df['active_bookings'].astype(int)
    df['cancelled_bookings'] = df['cancelled_bookings'].astype(int)
    df['active_commission'] = df[f'active_commission_{currency}'].astype(float)
    df['cancelled_commission'] = df[f'cancelled_commission_{currency}'].astype(float)
    df['active_sell'] = df['active_sell_usd'].astype(float)
    df['cancelled_sell'] = df['cancelled_sell_usd'].astype(float)

    brand = request.args.get('brand', 'all')
    zones_sel = [z.strip() for z in zone_filter.split(',') if z.strip()] if zone_filter else []
    ucs_sel = [u.strip() for u in uc_filter.split(',') if u.strip()] if uc_filter else []
    zone_countries = []
    if zones_sel:
        for z in zones_sel:
            zone_countries.extend(ZONE_COUNTRIES.get(z, []))
    if brand and brand != 'all':
        df = df[df['brand_group'] == brand]
    if zone_countries:
        df = df[df['user_country'].isin(zone_countries)]
    if ucs_sel:
        df = df[df['user_country'].isin(ucs_sel)]

    today = pd.to_datetime(_cache['yesterday'])
    cs_dt = pd.to_datetime(CONFLICT_START)

    # Past: cancelled check-ins from conflict start to today
    past = df[(df['bp_day'] >= cs_dt) & (df['bp_day'] <= today) & (df['cancelled_bookings'] > 0)]

    future = df[(df['bp_day'] > today) & (df['active_bookings'] > 0)]

    end_30 = today + pd.Timedelta(days=30)
    end_90 = today + pd.Timedelta(days=90)
    end_eoy = pd.to_datetime('2026-12-31')

    def _agg(sub, col_bk='active_bookings', col_comm='active_commission', col_sell='active_sell'):
        if sub.empty:
            return pd.DataFrame(columns=['destination', 'user_country', 'zone', 'bookings', 'commission', 'sell'])
        return sub.groupby(['destination', 'user_country', 'zone']).agg(
            bookings=(col_bk, 'sum'),
            commission=(col_comm, 'sum'),
            sell=(col_sell, 'sum'),
        ).reset_index()

    # Past cancelled check-ins (conflict start → today)
    w_past = _agg(past, 'cancelled_bookings', 'cancelled_commission', 'cancelled_sell')

    w30 = _agg(future[future['bp_day'] <= end_30])
    w90 = _agg(future[future['bp_day'] <= end_90])
    weoy = _agg(future[future['bp_day'] <= end_eoy])

    def _dest_totals(w):
        if w.empty:
            return {}
        return w.groupby('destination')[['bookings', 'commission', 'sell']].sum().to_dict('index')

    d_past = _dest_totals(w_past)
    d30 = _dest_totals(w30)
    d90 = _dest_totals(w90)
    deoy = _dest_totals(weoy)

    # The destination column in the df holds the country name from SQL
    dest_country = DEST_OPTIONS.get(dest, DEST_OPTIONS[DEST_DEFAULT])['country']
    dest_rows = []
    for d in [dest]:
        dest_rows.append({
            'destination': d,
            'dest_zone': COUNTRY_ZONE.get(dest_country, 'Other'),
            # Past: cancelled check-ins (conflict start -> today)
            'past_bk': int(d_past.get(dest_country, {}).get('bookings', 0)),
            'past_comm': round(float(d_past.get(dest_country, {}).get('commission', 0)), 2),
            'past_sell': round(float(d_past.get(dest_country, {}).get('sell', 0)), 2),
            # Future: active bookings at-risk
            'bk_30d': int(d30.get(dest_country, {}).get('bookings', 0)),
            'comm_30d': round(float(d30.get(dest_country, {}).get('commission', 0)), 2),
            'sell_30d': round(float(d30.get(dest_country, {}).get('sell', 0)), 2),
            'bk_90d': int(d90.get(dest_country, {}).get('bookings', 0)),
            'comm_90d': round(float(d90.get(dest_country, {}).get('commission', 0)), 2),
            'sell_90d': round(float(d90.get(dest_country, {}).get('sell', 0)), 2),
            'bk_eoy': int(deoy.get(dest_country, {}).get('bookings', 0)),
            'comm_eoy': round(float(deoy.get(dest_country, {}).get('commission', 0)), 2),
            'sell_eoy': round(float(deoy.get(dest_country, {}).get('sell', 0)), 2),
        })

    summary = {
        '30d': {'bookings': sum(r['bk_30d'] for r in dest_rows), 'commission': round(sum(r['comm_30d'] for r in dest_rows), 2), 'sell': round(sum(r['sell_30d'] for r in dest_rows), 2)},
        '90d': {'bookings': sum(r['bk_90d'] for r in dest_rows), 'commission': round(sum(r['comm_90d'] for r in dest_rows), 2), 'sell': round(sum(r['sell_90d'] for r in dest_rows), 2)},
        'eoy': {'bookings': sum(r['bk_eoy'] for r in dest_rows), 'commission': round(sum(r['comm_eoy'] for r in dest_rows), 2), 'sell': round(sum(r['sell_eoy'] for r in dest_rows), 2)},
    }

    # LY Gap
    ly_key = 'ly_pipe_departure' if bp_mode == 'departure' else 'ly_pipe_arrival'
    ly_raw = _cache.get(ly_key, pd.DataFrame())
    ly_gap_dest_rows = []
    ly_gap_summary = {}

    if not ly_raw.empty:
        ly = ly_raw.copy()
        ly = _filter_destination(ly, dest)
        ly['bp_day'] = pd.to_datetime(ly['bp_day'])
        ly['active_commission'] = ly[f'active_commission_{currency}'].astype(float)
        ly['cancelled_commission'] = ly[f'cancelled_commission_{currency}'].astype(float)
        ly['active_sell'] = ly['active_sell_usd'].astype(float)
        ly['cancelled_sell'] = ly['cancelled_sell_usd'].astype(float)
        ly['active_bookings'] = ly['active_bookings'].astype(int)
        ly['total_commission'] = ly['active_commission'] + ly['cancelled_commission']
        ly['total_sell'] = ly['active_sell'] + ly['cancelled_sell']

        if brand and brand != 'all':
            ly = ly[ly['brand_group'] == brand]
        if zone_countries:
            ly = ly[ly['user_country'].isin(zone_countries)]
        if ucs_sel:
            ly = ly[ly['user_country'].isin(ucs_sel)]

        ly['aligned_day'] = ly['bp_day'] + pd.DateOffset(years=1)

        # LY past: conflict start → today (what LY had for this period vs CY)
        ly_past = ly[(ly['aligned_day'] >= cs_dt) & (ly['aligned_day'] <= today)].copy()
        ly_future = ly[ly['aligned_day'] > today].copy()

        end_90 = today + pd.Timedelta(days=90)

        def _ly_dest(sub, col='active_commission'):
            if sub.empty:
                return {}
            return sub.groupby('destination')[col].sum().to_dict()

        # Past LY gap (conflict start → today) — use total (active+cancelled) for fair comparison
        ly_past_comm = _ly_dest(ly_past, 'total_commission')
        ly_past_sell = _ly_dest(ly_past, 'total_sell')

        ly_d30 = _ly_dest(ly_future[ly_future['aligned_day'] <= end_30])
        ly_d90 = _ly_dest(ly_future[ly_future['aligned_day'] <= end_90])
        ly_deoy = _ly_dest(ly_future[ly_future['aligned_day'] <= end_eoy])
        ly_s30 = _ly_dest(ly_future[ly_future['aligned_day'] <= end_30], 'active_sell')
        ly_s90 = _ly_dest(ly_future[ly_future['aligned_day'] <= end_90], 'active_sell')
        ly_seoy = _ly_dest(ly_future[ly_future['aligned_day'] <= end_eoy], 'active_sell')

        w90_raw = future[future['bp_day'] <= end_90]
        d90 = {}
        d90s = {}
        if not w90_raw.empty:
            d90 = w90_raw.groupby('destination')['active_commission'].sum().to_dict()
            d90s = w90_raw.groupby('destination')['active_sell'].sum().to_dict()

        def _cy_val(w_totals, dest, k='commission'):
            return float(w_totals.get(dest, {}).get(k, 0))

        # CY past (conflict start → today) — use TOTAL (active + cancelled) for gap
        cy_past_df = df[(df['bp_day'] >= cs_dt) & (df['bp_day'] <= today)]
        if not cy_past_df.empty:
            cy_past_total_comm = cy_past_df.groupby('destination').apply(
                lambda g: g['active_commission'].sum() + g['cancelled_commission'].sum()
            ).to_dict()
            cy_past_total_sell = cy_past_df.groupby('destination').apply(
                lambda g: g['active_sell'].sum() + g['cancelled_sell'].sum()
            ).to_dict()
        else:
            cy_past_total_comm = {}
            cy_past_total_sell = {}

        # LY past also needs total (active + cancelled) — but LY pipe only has active
        # So LY total ≈ LY active (LY had normal cancel rates, not inflated)
        # For fair comparison, compare total vs total

        # dest_country is the SQL-level country name for filtering within already-filtered df
        # (df is already filtered by _filter_destination, so 'destination' column has one value)

        # Past gap: day-by-day, only count days where LY > CY (shortfall days only)
        def _daily_gap(ly_df, cy_df, col):
            """Sum gap only for days where LY > CY"""
            ly_daily = ly_df.groupby('aligned_day')[col].sum() if not ly_df.empty else pd.Series(dtype=float)
            if cy_df.empty:
                return float(ly_daily.sum()) if not ly_daily.empty else 0.0
            cy_col = col  # same column name in CY data
            cy_daily = cy_df.groupby('bp_day')[cy_col].sum()
            # Align on dates
            all_days = ly_daily.index.union(cy_daily.index)
            gap = 0.0
            for d in all_days:
                lv = float(ly_daily.get(d, 0))
                cv = float(cy_daily.get(d, 0))
                if lv > cv:
                    gap += (lv - cv)
            return gap

        # For CY past, combine active + cancelled for total
        cy_past_dest = cy_past_df[cy_past_df['destination'] == dest_country].copy() if not cy_past_df.empty else pd.DataFrame()
        if not cy_past_dest.empty:
            cy_past_dest['total_commission'] = cy_past_dest['active_commission'] + cy_past_dest['cancelled_commission']
            cy_past_dest['total_sell'] = cy_past_dest['active_sell'] + cy_past_dest['cancelled_sell']
        ly_past_dest = ly_past[ly_past['destination'] == dest_country].copy() if not ly_past.empty else pd.DataFrame()

        ly_past_c = _daily_gap(ly_past_dest, cy_past_dest, 'total_commission')
        cy_past_c = 0.0  # not needed, gap already computed day-by-day
        ly_past_s = _daily_gap(ly_past_dest, cy_past_dest, 'total_sell')
        cy_past_s = 0.0

        # Future gaps — day-by-day, only shortfall days
        def _future_daily_gap(ly_sub, cy_sub, ly_col='active_commission', cy_col='active_commission'):
            """Sum gap only for days where LY > CY in future periods"""
            ly_daily = ly_sub.groupby('aligned_day')[ly_col].sum() if not ly_sub.empty else pd.Series(dtype=float)
            cy_daily = cy_sub.groupby('bp_day')[cy_col].sum() if not cy_sub.empty else pd.Series(dtype=float)
            all_days = ly_daily.index.union(cy_daily.index) if not ly_daily.empty or not cy_daily.empty else []
            gap = 0.0
            for d in all_days:
                lv = float(ly_daily.get(d, 0))
                cv = float(cy_daily.get(d, 0))
                if lv > cv:
                    gap += (lv - cv)
            return gap

        ly_fut_dest = ly_future[ly_future['destination'] == dest_country] if not ly_future.empty else pd.DataFrame()
        cy_fut_dest = future[future['destination'] == dest_country] if not future.empty else pd.DataFrame()

        # Commission gaps
        ly30 = _future_daily_gap(
            ly_fut_dest[ly_fut_dest['aligned_day'] <= end_30] if not ly_fut_dest.empty else pd.DataFrame(),
            cy_fut_dest[cy_fut_dest['bp_day'] <= end_30] if not cy_fut_dest.empty else pd.DataFrame())
        ly90 = _future_daily_gap(
            ly_fut_dest[ly_fut_dest['aligned_day'] <= end_90] if not ly_fut_dest.empty else pd.DataFrame(),
            cy_fut_dest[cy_fut_dest['bp_day'] <= end_90] if not cy_fut_dest.empty else pd.DataFrame())
        lyeoy = _future_daily_gap(
            ly_fut_dest[ly_fut_dest['aligned_day'] <= end_eoy] if not ly_fut_dest.empty else pd.DataFrame(),
            cy_fut_dest[cy_fut_dest['bp_day'] <= end_eoy] if not cy_fut_dest.empty else pd.DataFrame())
        # Sell gaps
        lys30 = _future_daily_gap(
            ly_fut_dest[ly_fut_dest['aligned_day'] <= end_30] if not ly_fut_dest.empty else pd.DataFrame(),
            cy_fut_dest[cy_fut_dest['bp_day'] <= end_30] if not cy_fut_dest.empty else pd.DataFrame(),
            'active_sell', 'active_sell')
        lys90 = _future_daily_gap(
            ly_fut_dest[ly_fut_dest['aligned_day'] <= end_90] if not ly_fut_dest.empty else pd.DataFrame(),
            cy_fut_dest[cy_fut_dest['bp_day'] <= end_90] if not cy_fut_dest.empty else pd.DataFrame(),
            'active_sell', 'active_sell')
        lyseoy = _future_daily_gap(
            ly_fut_dest[ly_fut_dest['aligned_day'] <= end_eoy] if not ly_fut_dest.empty else pd.DataFrame(),
            cy_fut_dest[cy_fut_dest['bp_day'] <= end_eoy] if not cy_fut_dest.empty else pd.DataFrame(),
            'active_sell', 'active_sell')

        # CY totals for reference (keep for summary)
        cy30 = float(cy_fut_dest[cy_fut_dest['bp_day'] <= end_30]['active_commission'].sum()) if not cy_fut_dest.empty else 0.0
        cy90 = float(cy_fut_dest[cy_fut_dest['bp_day'] <= end_90]['active_commission'].sum()) if not cy_fut_dest.empty else 0.0
        cyeoy = float(cy_fut_dest[cy_fut_dest['bp_day'] <= end_eoy]['active_commission'].sum()) if not cy_fut_dest.empty else 0.0
        cys30 = float(cy_fut_dest[cy_fut_dest['bp_day'] <= end_30]['active_sell'].sum()) if not cy_fut_dest.empty else 0.0
        cys90 = float(cy_fut_dest[cy_fut_dest['bp_day'] <= end_90]['active_sell'].sum()) if not cy_fut_dest.empty else 0.0
        cyseoy = float(cy_fut_dest[cy_fut_dest['bp_day'] <= end_eoy]['active_sell'].sum()) if not cy_fut_dest.empty else 0.0

        if ly30 or ly90 or lyeoy or ly_past_c:
            ly_gap_dest_rows.append({
                'destination': dest,
                'dest_zone': COUNTRY_ZONE.get(dest_country, 'Other'),
                # Past gap (conflict start → today) — daily shortfall days only
                'gap_past': round(ly_past_c, 2),
                'sgap_past': round(ly_past_s, 2),
                # Future gaps — daily shortfall only
                'ly_30d': round(ly30 + cy30, 2), 'cy_30d': round(cy30, 2), 'gap_30d': round(ly30, 2),
                'ly_90d': round(ly90 + cy90, 2), 'cy_90d': round(cy90, 2), 'gap_90d': round(ly90, 2),
                'ly_eoy': round(lyeoy + cyeoy, 2), 'cy_eoy': round(cyeoy, 2), 'gap_eoy': round(lyeoy, 2),
                'sgap_30d': round(lys30, 2),
                'sgap_90d': round(lys90, 2),
                'sgap_eoy': round(lyseoy, 2),
            })

        ly_gap_summary = {
            'past': {'gap': round(ly_past_c, 2), 'sgap': round(ly_past_s, 2)},
            '30d': {'ly': round(ly30 + cy30, 2), 'cy': round(cy30, 2), 'gap': round(ly30, 2), 'sgap': round(lys30, 2)},
            '90d': {'ly': round(ly90 + cy90, 2), 'cy': round(cy90, 2), 'gap': round(ly90, 2), 'sgap': round(lys90, 2)},
            'eoy': {'ly': round(lyeoy + cyeoy, 2), 'cy': round(cyeoy, 2), 'gap': round(lyeoy, 2), 'sgap': round(lyseoy, 2)},
        }

    return jsonify({'dest_rows': dest_rows, 'summary': summary,
                    'ly_gap_dest_rows': ly_gap_dest_rows, 'ly_gap_summary': ly_gap_summary,
                    'currency': currency, 'as_of': today.strftime('%Y-%m-%d')})



# ---------------------------------------------------------------------------
# HTML Template
# ---------------------------------------------------------------------------
SAUDI_HTML_TEMPLATE = r"""
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Middle East — Conflict Impact Dashboard</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4"></script>
<script src="https://cdn.jsdelivr.net/npm/chartjs-adapter-date-fns@3"></script>
<style>
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;background:#f5f6fa;color:#2d3436}
.wrap{max-width:1900px;margin:0 auto;padding:12px 20px}
h1{font-size:1.4rem;color:#2d3436;margin-bottom:4px}
.subtitle{font-size:.85rem;color:#636e72;margin-bottom:16px}
.controls{display:flex;gap:12px;margin-bottom:20px;align-items:center;flex-wrap:wrap}
.ctrl-group{display:flex;gap:0}
.ctrl-btn{padding:7px 16px;border:1px solid #dfe6e9;background:#fff;cursor:pointer;font-size:.82rem;transition:.2s}
.ctrl-btn:first-child{border-radius:8px 0 0 8px}
.ctrl-btn:last-child{border-radius:0 8px 8px 0}
.ctrl-btn.active{background:#0984e3;color:#fff;border-color:#0984e3}
.ctrl-btn:hover{border-color:#0984e3}
.ctrl-lbl{font-size:.75rem;color:#636e72;margin-right:6px;font-weight:600}
.cards{display:flex;gap:14px;margin-bottom:24px;flex-wrap:wrap}
.card{background:#fff;border-radius:12px;padding:14px 20px;flex:1;min-width:180px;box-shadow:0 1px 3px rgba(0,0,0,.08)}
.card-val{font-size:1.6rem;font-weight:700}
.card-lbl{font-size:.78rem;color:#636e72;margin-top:2px}
.card-sub{font-size:.72rem;margin-top:4px;color:#636e72}
.red{color:#d63031}.green{color:#00b894}.amber{color:#e17055}.blue{color:#0984e3}
.section{background:#fff;border-radius:12px;padding:20px;margin-bottom:20px;box-shadow:0 1px 3px rgba(0,0,0,.08)}
.section h2{font-size:1.05rem;margin-bottom:12px;color:#2d3436}
table{width:100%;border-collapse:collapse;font-size:.72rem}
th{background:#f8f9fa;padding:5px 7px;text-align:left;font-weight:600;border-bottom:2px solid #dfe6e9;cursor:pointer;white-space:nowrap}
th:hover{background:#eee}
td{padding:4px 7px;border-bottom:1px solid #f0f1f5}
tr:hover td{background:#f8f9fa}
.num{text-align:right;font-variant-numeric:tabular-nums}
.dd-wrap{position:relative;display:inline-block;min-width:200px}
.dd-btn{display:flex;align-items:center;justify-content:space-between;gap:6px;padding:7px 12px;border:1px solid #dfe6e9;border-radius:8px;background:#fff;cursor:pointer;font-size:.8rem;min-width:180px;white-space:nowrap}
.dd-btn:hover{border-color:#0984e3}
.dd-btn .arrow{font-size:.6rem;color:#636e72}
.dd-content{display:none;position:absolute;z-index:200;background:#fff;border:1px solid #dfe6e9;border-radius:8px;box-shadow:0 4px 16px rgba(0,0,0,.14);width:100%;min-width:220px;max-height:320px;margin-top:2px}
.dd-content.open{display:block}
.dd-search{width:100%;padding:7px 10px;border:none;border-bottom:1px solid #f0f1f5;font-size:.8rem;outline:none;border-radius:8px 8px 0 0}
.dd-actions{display:flex;gap:8px;padding:5px 10px;border-bottom:1px solid #f0f1f5;background:#f8f9fa}
.dd-actions span{font-size:.72rem;color:#0984e3;cursor:pointer;font-weight:600}
.dd-actions span:hover{text-decoration:underline}
.dd-list{max-height:240px;overflow-y:auto}
.dd-item{display:flex;align-items:center;gap:8px;padding:5px 10px;cursor:pointer;font-size:.8rem}
.dd-item:hover{background:#f0f7ff}
.dd-item input[type=checkbox]{accent-color:#0984e3;width:14px;height:14px;cursor:pointer}
.dd-item label{cursor:pointer;flex:1}
.bp-overlay{position:absolute;inset:0;background:rgba(255,255,255,.75);display:flex;align-items:center;justify-content:center;z-index:50;border-radius:12px;transition:opacity .2s}
.bp-overlay.hidden{opacity:0;pointer-events:none}
.spinner{width:36px;height:36px;border:3px solid #dfe6e9;border-top-color:#0984e3;border-radius:50%;animation:spin .7s linear infinite}
@keyframes spin{to{transform:rotate(360deg)}}
.zone-tag{display:inline-block;padding:2px 7px;border-radius:10px;font-size:.68rem;font-weight:600;color:#fff}
.zone-Direct{background:#d63031}.zone-Closed{background:#e17055}.zone-Indirect{background:#fdcb6e;color:#2d3436}.zone-Transit{background:#74b9ff;color:#2d3436}.zone-Other{background:#a29bfe}.zone-None{background:#b2bec3}
.loading{text-align:center;padding:60px;color:#636e72;font-size:1rem}
.chart-box{position:relative;height:320px}
</style>
</head>
<body>
<div class="wrap">
    <div style="background:#fff3cd;border:2px solid #ffc107;border-radius:10px;padding:14px 20px;margin-bottom:16px;text-align:center">
        <span style="font-size:1.1rem;font-weight:800;color:#856404;text-transform:uppercase;letter-spacing:1px">&#9888;&#65039; SELECT YOUR DESTINATION BELOW — DON'T FORGET TO SWITCH WHEN COMPARING DIFFERENT CITIES/COUNTRIES &#9888;&#65039;</span>
    </div>
    <h1 id="dash-title">Middle East — Conflict Impact Dashboard</h1>
    <p class="subtitle">Destination: <b id="dest-label">Saudi Arabia</b> — Booking pipeline and cancellation trends</p>

    <!-- Booking Pipeline -->
    <div class="section" style="position:relative">
        <div class="bp-overlay hidden" id="bp-loading"><div class="spinner"></div><div id="bp-loading-msg" style="margin-top:18px;color:#555;font-size:15px;text-align:center"></div></div>
        <h2>Booking Pipeline — Active vs Cancelled by Check-in Date</h2>
        <p style="font-size:.78rem;color:#636e72;margin-bottom:10px;line-height:1.5">
            Shows bookings by <b>check-in (arrival) date</b> — how many guests are scheduled to arrive each day.
            <span style="color:#22c55e;font-weight:600">Green bars</span> = active (not cancelled) bookings.
            <span style="color:#ef4444;font-weight:600">Red bars</span> = cancelled bookings.
            <span style="color:#636e72;font-weight:600">Gray dashed line</span> = Last Year total for comparison.
            <span style="color:#d63031;font-weight:600">Red vertical line</span> = conflict start (Feb 28).
            <span style="color:#0984e3;font-weight:600">Blue vertical line</span> = today.
            Use this chart to see how cancellations spike after the conflict and how forward bookings trend vs last year.
        </p>
        <div style="display:flex;gap:16px;align-items:flex-end;margin-bottom:12px;flex-wrap:wrap">
            <div>
                <span class="ctrl-lbl">Destination:</span>
                <select id="dest-select" onchange="changeDest(this.value)" style="padding:7px 12px;border:1px solid #dfe6e9;border-radius:8px;font-size:.85rem;font-weight:600;background:#fff;cursor:pointer;min-width:180px">
                </select>
            </div>
            <div>
                <span class="ctrl-lbl">Brand:</span>
                <div class="ctrl-group">
                    <button class="ctrl-btn active" onclick="setBrand('all',this)">All Brands</button>
                    <button class="ctrl-btn" onclick="setBrand('zen',this)">ZenHotels</button>
                    <button class="ctrl-btn" onclick="setBrand('rh',this)">RateHawk</button>
                    <button class="ctrl-btn" onclick="setBrand('rt',this)">RoundTrip</button>
                    <button class="ctrl-btn" onclick="setBrand('ost',this)">B2C_Company</button>
                </div>
            </div>
            <div>
                <span class="ctrl-lbl">User Country:</span>
                <div class="dd-wrap" id="dd-uc">
                    <div class="dd-btn" onclick="toggleDD('dd-uc')"><span id="dd-uc-label">All User Countries</span><span class="arrow">&#9660;</span></div>
                    <div class="dd-content" id="dd-uc-content">
                        <input class="dd-search" placeholder="Search user countries..." oninput="filterDD('dd-uc')">
                        <div class="dd-actions"><span onclick="ddSelectAll('dd-uc')">Select All</span><span onclick="ddClearAll('dd-uc')">Clear All</span></div>
                        <div class="dd-list" id="dd-uc-list"></div>
                    </div>
                </div>
            </div>
            <div>
                <span class="ctrl-lbl">Currency: $ USD</span>
            </div>
            <div>
                <span class="ctrl-lbl">Metric: Commission</span>
            </div>
            <div>
                <span class="ctrl-lbl">Date Range:</span>
                <div style="display:flex;gap:6px;align-items:center">
                    <input type="date" id="bp-date-from" style="padding:6px 8px;border:1px solid #dfe6e9;border-radius:6px;font-size:.8rem">
                    <span style="color:#636e72;font-size:.8rem">to</span>
                    <input type="date" id="bp-date-to" style="padding:6px 8px;border:1px solid #dfe6e9;border-radius:6px;font-size:.8rem">
                </div>
            </div>
        </div>
        <div class="chart-box" style="height:380px"><canvas id="pipeChart"></canvas></div>
        <h3 style="font-size:.9rem;color:#636e72;margin-top:16px">Cancel Rate Year over Year % — vs Last Year</h3>
        <div class="chart-box" style="height:260px"><canvas id="yoyChart"></canvas></div>
    </div>

    <!-- Scenario section -->
    <div class="section" id="scenario-section" style="display:none;position:relative">
        <div class="bp-overlay hidden" id="sc-loading"><div class="spinner"></div></div>
        <div style="display:flex;justify-content:space-between;align-items:baseline;margin-bottom:4px">
            <h2 style="margin-bottom:0" id="sc-title">At-Risk + Last Year Gap — Saudi Arabia</h2>
            <span style="font-size:.75rem;color:#636e72" id="sc-as-of"></span>
        </div>
        <!-- How to read -->
        <div style="background:#fff8f0;border-left:3px solid #e17055;border-radius:0 8px 8px 0;padding:10px 14px;margin-bottom:12px;font-size:.76rem;line-height:1.6">
            <div style="font-weight:700;color:#d63031;margin-bottom:4px">How to read this table</div>
            <div style="display:flex;gap:24px;flex-wrap:wrap">
                <div style="flex:1;min-width:250px">
                    <b style="color:#d63031">Already Lost (Excess)</b> — commission already lost due to excess cancellations above the 30-day pre-conflict baseline rate. Calculated as: (daily cancellations after Feb 28 - baseline avg) &times; avg cancelled commission per booking.<br>
                    <b style="color:#e17055">At-Risk +30d / +90d</b> — estimated future losses from bookings with check-in in the next 30/90 days, based on the current elevated cancellation rate continuing.<br>
                    <b style="color:#6c5ce7">End of Year</b> — projected total at-risk amount through December 2026 if the elevated cancellation trend persists.
                </div>
                <div style="flex:1;min-width:250px">
                    <b style="color:#e17055">Last Year Gap +30 days / +90 days</b> — difference between Last Year commission and Current Year commission for bookings with check-in in the next 30/90 days. Shows organic shortfall vs prior year.<br>
                    <b style="color:#6c5ce7">Last Year Gap End of Year</b> — projected year-over-year commission gap through end of year.<br>
                    <b style="color:#7c3aed">Total</b> = Already Lost (Excess) + At-Risk + Last Year Gap for each time horizon (+30d, +90d, End of Year). Represents combined loss estimate.
                </div>
            </div>
        </div>
        <div style="overflow-x:auto;max-height:400px;overflow-y:auto">
            <table id="sc-table" style="min-width:700px"></table>
        </div>
    </div>

    <!-- Hidden placeholders -->
    <div style="display:none"><div id="bp-cards"></div><div id="prediction-section"><div id="prediction-cards"></div></div><table id="bp-dest-table"></table></div>
</div>

<script>
const API='/saudi_board/api';
const bpMode='arrival', bpCurrency='usd', bpMetric='commission';
let pipeChartObj=null, yoyChartObj=null, bpConflictStart=null;
let _pipeReqId=0;
let selectedBrand='all';
let selectedDest='Saudi Arabia';
const CUR_SYM={usd:'$'};

function changeDest(dest){
    selectedDest=dest;
    document.getElementById('dash-title').textContent=dest+' \u2014 Conflict Impact Dashboard';
    document.getElementById('dest-label').textContent=dest;
    const scTitle=document.getElementById('sc-title');
    if(scTitle) scTitle.textContent='At-Risk + Last Year Gap \u2014 '+dest;
    bpInitDone=false;
    clearPipelineView();
    loadPipeline();
}

function setBrand(brand, el){
    selectedBrand=brand;
    document.querySelectorAll('.ctrl-group .ctrl-btn').forEach(b=>b.classList.remove('active'));
    el.classList.add('active');
    loadPipeline();
}
const ZONE_COUNTRIES_MAP={'Direct Conflict':['Iran','Israel','Lebanon','Iraq','Syria'],'Closed Airspace':['United Arab Emirates','Qatar','Bahrain','Kuwait','Jordan','Saudi Arabia'],'Indirect Impact':['Turkey','Turkiye','Cyprus','Oman','Egypt'],'Transit Impact':['Thailand','Maldives','Sri Lanka','India','Indonesia','Tanzania','Mauritius','Seychelles','Vietnam','Malaysia','Singapore']};
const COUNTRY_ZONE_MAP={};Object.entries(ZONE_COUNTRIES_MAP).forEach(([z,cs])=>cs.forEach(c=>COUNTRY_ZONE_MAP[c]=z));

function fmt(n){if(n==null)return'\u2014';return Number(n).toLocaleString('en-US')}
function fmtC(n){if(n==null)return'\u2014';const s=CUR_SYM[bpCurrency]||'$';if(Math.abs(n)>=1e6)return s+(n/1e6).toFixed(1)+'M';if(Math.abs(n)>=1e3)return s+(n/1e3).toFixed(1)+'K';return s+Math.round(n)}
function fmtYoY(v){if(v==null)return'<span style="color:#636e72">\u2014</span>';const c=v>0?'color:#d63031':'color:#00b894';return`<span style="${c}">${v>0?'+':''}${v}%</span>`}


const ddData={
    'dd-zone':{items:[],selected:new Set(),allLabel:'All Zones'},
    'dd-uc':{items:[],selected:new Set(),allLabel:'All User Countries'},
};

function toggleDD(id){
    const el=document.getElementById(id+'-content');
    const isOpen=el.classList.contains('open');
    document.querySelectorAll('.dd-content').forEach(c=>c.classList.remove('open'));
    if(!isOpen)el.classList.add('open');
}
document.addEventListener('click',e=>{
    if(!e.target.closest('.dd-wrap'))document.querySelectorAll('.dd-content').forEach(c=>c.classList.remove('open'));
});
function populateDD(id,items){const dd=ddData[id];dd.items=items;dd.selected=new Set(items);renderDDList(id);updateDDLabel(id)}
function renderDDList(id){
    const dd=ddData[id],searchEl=document.querySelector('#'+id+'-content .dd-search'),q=(searchEl?searchEl.value:'').toLowerCase();
    const list=document.getElementById(id+'-list');
    const filtered=dd.items.filter(item=>item.toLowerCase().includes(q));
    let h='';
    filtered.forEach(item=>{const esc=item.replace(/'/g,"&#39;");h+=`<div class="dd-item"><label><input type="checkbox" ${dd.selected.has(item)?'checked':''} onchange="ddToggle('${id}','${esc}')">${item}</label></div>`});
    list.innerHTML=h||'<div style="padding:8px;color:#636e72;font-size:.8rem">No matches</div>';
}
function ddToggle(id,item){const dd=ddData[id];if(dd.selected.has(item))dd.selected.delete(item);else dd.selected.add(item);renderDDList(id);updateDDLabel(id);loadPipeline()}
function ddSelectAll(id){ddData[id].items.forEach(i=>ddData[id].selected.add(i));renderDDList(id);updateDDLabel(id);loadPipeline()}
function ddClearAll(id){ddData[id].selected.clear();renderDDList(id);updateDDLabel(id);loadPipeline()}
function filterDD(id){renderDDList(id)}
function updateDDLabel(id){
    const dd=ddData[id],el=document.getElementById(id+'-label');
    if(dd.selected.size===0)el.textContent=dd.allLabel;
    else if(dd.selected.size===dd.items.length)el.textContent=dd.allLabel;
    else if(dd.selected.size<=2)el.textContent=[...dd.selected].join(', ');
    else el.textContent=dd.selected.size+' of '+dd.items.length+' selected';
}
function getSelectedParam(id){const dd=ddData[id];if(dd.selected.size===dd.items.length||dd.selected.size===0)return'';return[...dd.selected].map(encodeURIComponent).join(',')}

function clearPipelineView(){if(pipeChartObj){pipeChartObj.destroy();pipeChartObj=null}if(yoyChartObj){yoyChartObj.destroy();yoyChartObj=null}document.getElementById('sc-table').innerHTML='';document.getElementById('scenario-section').style.display='none';SC_DATA=null;PIPE_DEST_DATA=[]}

const _cs=new Date('2026-02-28');
const _dfrom=new Date(_cs);_dfrom.setMonth(_dfrom.getMonth()-2);
const _dto=new Date(_cs);_dto.setMonth(_dto.getMonth()+2);
document.addEventListener('DOMContentLoaded',()=>{
    document.getElementById('bp-date-from').value=_dfrom.toISOString().slice(0,10);
    document.getElementById('bp-date-to').value=_dto.toISOString().slice(0,10);
});

function showBpLoading(v){
    document.getElementById('bp-loading').classList.toggle('hidden',!v);
    const msgEl=document.getElementById('bp-loading-msg');
    if(msgEl) msgEl.style.display=v?'block':'none';
}
function showScLoading(v){const el=document.getElementById('sc-loading');if(el)el.classList.toggle('hidden',!v)}

let bpInitDone=false,dateDebounce=null;
document.getElementById('bp-date-from').addEventListener('change',()=>{clearTimeout(dateDebounce);dateDebounce=setTimeout(loadPipeline,200)});
document.getElementById('bp-date-to').addEventListener('change',()=>{clearTimeout(dateDebounce);dateDebounce=setTimeout(loadPipeline,200)});

// Conflict start line plugin
const conflictLinePlugin={
    id:'conflictLine',
    afterDraw(chart){
        const xScale=chart.scales.x;
        const ctx=chart.ctx;
        // Conflict start line
        if(bpConflictStart){
            const ts=new Date(bpConflictStart+'T00:00:00').getTime();
            const xPos=xScale.getPixelForValue(ts);
            if(xPos>=xScale.left&&xPos<=xScale.right){
                ctx.save();
                ctx.beginPath();ctx.setLineDash([6,4]);ctx.strokeStyle='#d63031';ctx.lineWidth=2;
                ctx.moveTo(xPos,chart.chartArea.top);ctx.lineTo(xPos,chart.chartArea.bottom);ctx.stroke();
                ctx.setLineDash([]);ctx.fillStyle='#d63031';ctx.font='bold 10px sans-serif';ctx.textAlign='center';
                ctx.fillText('Conflict Start',xPos,chart.chartArea.top-4);
                ctx.restore();
            }
        }
        // Current date line
        const nowTs=new Date().setHours(0,0,0,0);
        const nowX=xScale.getPixelForValue(nowTs);
        if(nowX>=xScale.left&&nowX<=xScale.right){
            ctx.save();
            ctx.beginPath();ctx.setLineDash([4,3]);ctx.strokeStyle='#0984e3';ctx.lineWidth=2;
            ctx.moveTo(nowX,chart.chartArea.top);ctx.lineTo(nowX,chart.chartArea.bottom);ctx.stroke();
            ctx.setLineDash([]);ctx.fillStyle='#0984e3';ctx.font='bold 10px sans-serif';ctx.textAlign='center';
            ctx.fillText('Today',nowX,chart.chartArea.top-4);
            ctx.restore();
        }
    }
};

let PRED_DATA=null;
let PIPE_DEST_DATA=[];
let SC_DATA=null;
let LY_GAP_SUM=null;

async function loadPipeline(){
    const myReq=++_pipeReqId;
    showBpLoading(true);
    showScLoading(true);
    const zoneParam=getSelectedParam('dd-zone'),ucParam=getSelectedParam('dd-uc');
    const dateFrom=document.getElementById('bp-date-from').value,dateTo=document.getElementById('bp-date-to').value;
    let url=API+'/pipeline?bp_mode='+bpMode+'&currency='+bpCurrency+'&destination='+encodeURIComponent(selectedDest);
    if(selectedBrand!=='all')url+='&brand='+selectedBrand;
    if(zoneParam)url+='&zones='+zoneParam;
    if(ucParam)url+='&user_countries='+ucParam;
    if(dateFrom)url+='&date_from='+dateFrom;
    if(dateTo)url+='&date_to='+dateTo;
    try{
        const r=await fetch(url);
        if(myReq!==_pipeReqId)return;
        if(r.status===202){
            const msgEl=document.getElementById('bp-loading-msg');
            if(msgEl)msgEl.textContent='Loading data from database... please wait';
            setTimeout(()=>{if(myReq===_pipeReqId)loadPipeline()},4000);
            return;
        }
        if(!r.ok){
            const msgEl=document.getElementById('bp-loading-msg');
            if(msgEl)msgEl.textContent='Server error \u2014 try switching back to Check-out or reload the page';
            showBpLoading(false);showScLoading(false);
            return;
        }
        const d=await r.json();
        if(myReq!==_pipeReqId)return;
        bpConflictStart=d.conflict_start||null;
        if(!bpInitDone){
            const destSel=document.getElementById('dest-select');
            if(destSel&&d.destinations){destSel.innerHTML=d.destinations.map(dd=>`<option value="${dd}"${dd===selectedDest?' selected':''}>${dd}</option>`).join('')}
            if(document.getElementById('dd-zone-list'))populateDD('dd-zone',d.zones||[]);populateDD('dd-uc',d.user_countries||[]);bpInitDone=true}
        renderPipeChart(d.days,d.ly_days||[]);
        renderYoYChart(d.days,d.ly_days||[]);
        if(d.detail_loading){
            if(myReq===_pipeReqId){showBpLoading(false);const m=document.getElementById('bp-loading-msg');if(m)m.textContent='Loading table data...'}
            setTimeout(()=>{if(myReq===_pipeReqId)loadPipeline()},5000);
            return;
        }
        renderBpCards(d.totals);
        renderPrediction(d.prediction);
        PIPE_DEST_DATA=d.dest_rows||[];
        await loadPredict();
    }catch(e){if(myReq===_pipeReqId)console.error('Pipeline error:',e)}
    if(myReq===_pipeReqId){showBpLoading(false);showScLoading(false)}
}

function renderBpCards(t){
    if(!t){document.getElementById('bp-cards').innerHTML='';return}
    document.getElementById('bp-cards').innerHTML=`
        <div class="card" style="border-left:4px solid #22c55e;padding:10px 16px">
            <div class="card-val green" style="font-size:1.4rem">${fmt(t.total)}</div>
            <div class="card-lbl">Total Bookings (by ${bpMode==='departure'?'check-out':'check-in'})</div>
        </div>
        <div class="card" style="border-left:4px solid #22c55e;padding:10px 16px">
            <div class="card-val green" style="font-size:1.4rem">${fmt(t.active)}</div>
            <div class="card-lbl">Active</div>
            <div class="card-sub">Commission: ${fmtC(t.active_comm)}</div>
        </div>
        <div class="card" style="border-left:4px solid #d63031;padding:10px 16px">
            <div class="card-val red" style="font-size:1.4rem">${fmt(t.cancelled)}</div>
            <div class="card-lbl">Cancelled</div>
            <div class="card-sub">Cancel Rate: ${t.cancel_rate}%</div>
        </div>
        <div class="card" style="border-left:4px solid #e17055;padding:10px 16px">
            <div class="card-val amber" style="font-size:1.4rem">${fmtC(t.cancelled_comm)}</div>
            <div class="card-lbl">Lost Commission</div>
        </div>`;
}

function renderPrediction(pred){
    PRED_DATA=pred||null;
}

function renderPipeChart(cyDays,lyDays){
    if(!cyDays||!cyDays.length){if(pipeChartObj)pipeChartObj.destroy();return}
    const lyMap={};lyDays.forEach(d=>{lyMap[d.day]=d});
    const labels=cyDays.map(d=>d.day);
    const ctx=document.getElementById('pipeChart').getContext('2d');
    if(pipeChartObj)pipeChartObj.destroy();
    const datasets=[
        {label:'Active Bookings',data:cyDays.map(d=>d.active),backgroundColor:'#22c55e88',borderColor:'#22c55e',borderWidth:1,stack:'s',order:2},
        {label:'Cancelled Bookings',data:cyDays.map(d=>d.cancelled),backgroundColor:'#ef444488',borderColor:'#ef4444',borderWidth:1,stack:'s',order:2},
    ];
    if(lyDays.length){
        datasets.push({
            label:'Last Year Total Bookings',
            data:labels.map(day=>{const l=lyMap[day];return l?l.total:null}),
            type:'line',borderColor:'#636e72',borderWidth:2,borderDash:[5,3],
            pointRadius:0,fill:false,stack:false,order:1,tension:0.3,
            spanGaps:true,
        });
    }
    pipeChartObj=new Chart(ctx,{
        type:'bar',data:{labels,datasets},
        plugins:[conflictLinePlugin],
        options:{
            responsive:true,maintainAspectRatio:false,
            layout:{padding:{top:16}},
            interaction:{mode:'index',intersect:false},
            plugins:{legend:{position:'bottom',labels:{boxWidth:10,font:{size:10}}},
                tooltip:{callbacks:{afterBody:function(items){
                    const i=items[0].dataIndex;const d=cyDays[i];
                    const rate=d.total>0?(d.cancelled/d.total*100).toFixed(1):'0';
                    const ly=lyMap[d.day];
                    let s='Total: '+d.total+' | Cancel Rate: '+rate+'%';
                    if(ly)s+='\nLast Year Total: '+ly.total+' | Year over Year: '+(d.total&&ly.total?((d.total-ly.total)/ly.total*100).toFixed(1)+'%':'\u2014');
                    return s;
                }}}},
            scales:{
                x:{type:'time',time:{unit:'day',tooltipFormat:'MMM d'},ticks:{maxRotation:45,font:{size:9}},grid:{display:false},stacked:true},
                y:{stacked:true,beginAtZero:true,ticks:{font:{size:9}},title:{display:true,text:'Bookings',font:{size:10}}},
            }
        }
    });
}

function renderYoYChart(cyDays,lyDays){
    if(!cyDays||!cyDays.length){if(yoyChartObj)yoyChartObj.destroy();return}
    const lyMap={};lyDays.forEach(d=>{lyMap[d.day]=d});
    const labels=[],rawPct=[],cyRateArr=[],lyRateArr=[],cyInfoArr=[],lyInfoArr=[];
    cyDays.forEach(d=>{
        const ly=lyMap[d.day];
        labels.push(d.day);
        const cyRate=d.total>0?d.cancelled/d.total*100:0;
        cyRateArr.push(Math.round(cyRate*10)/10);
        cyInfoArr.push({total:d.total,cancelled:d.cancelled});
        if(ly&&ly.total>0){
            const lyRate=ly.cancelled/ly.total*100;
            lyRateArr.push(Math.round(lyRate*10)/10);
            lyInfoArr.push({total:ly.total,cancelled:ly.cancelled});
            rawPct.push(lyRate>0?Math.round((cyRate-lyRate)/lyRate*1000)/10:null);
        } else {
            lyRateArr.push(null);
            lyInfoArr.push(null);
            rawPct.push(null);
        }
    });
    const capped=rawPct.map(v=>v==null?0:Math.max(-200,Math.min(200,v)));
    const colors=capped.map(v=>v>=0?'#ef4444':'#22c55e');
    const ctx=document.getElementById('yoyChart').getContext('2d');
    if(yoyChartObj)yoyChartObj.destroy();
    yoyChartObj=new Chart(ctx,{
        type:'bar',
        data:{labels,datasets:[{
            label:'Cancel Rate Year over Year %',
            data:capped,
            backgroundColor:colors,
            borderRadius:2,
            barPercentage:0.85,
            categoryPercentage:0.9,
        }]},
        plugins:[conflictLinePlugin],
        options:{
            responsive:true,maintainAspectRatio:false,
            layout:{padding:{top:16}},
            interaction:{mode:'index',intersect:false},
            plugins:{
                legend:{display:false},
                tooltip:{callbacks:{label:function(c){
                    const i=c.dataIndex;const raw=rawPct[i];
                    const cyR=cyRateArr[i],lyR=lyRateArr[i];
                    const ci=cyInfoArr[i],li=lyInfoArr[i];
                    if(raw==null)return 'No Last Year data';
                    let s='Cancel Rate Year over Year: '+(raw>0?'+':'')+raw+'%';
                    s+=' | CY: '+cyR+'% ('+ci.cancelled+'/'+ci.total+')';
                    if(li)s+=' | LY: '+lyR+'% ('+li.cancelled+'/'+li.total+')';
                    return s;
                }}}
            },
            scales:{
                x:{type:'time',time:{unit:'day',tooltipFormat:'MMM d'},ticks:{maxRotation:45,font:{size:9}},grid:{display:false}},
                y:{min:-220,max:220,ticks:{font:{size:9},callback:v=>v+'%',stepSize:100},
                   title:{display:true,text:'Cancel Rate Year over Year % (capped \u00b1200%)',font:{size:10}},
                   grid:{color:ctx2=>ctx2.tick.value===0?'#2d3436':'#f0f1f5'}},
            }
        }
    });
}

// ============== SCENARIO PREDICTION ==============
async function loadPredict(){
    const myReq=_pipeReqId;
    const zoneParam=getSelectedParam('dd-zone'),ucParam=getSelectedParam('dd-uc');
    const dateFrom=document.getElementById('bp-date-from').value,dateTo=document.getElementById('bp-date-to').value;
    let url=API+'/predict?bp_mode='+bpMode+'&currency='+bpCurrency+'&destination='+encodeURIComponent(selectedDest);
    if(selectedBrand!=='all')url+='&brand='+selectedBrand;
    if(zoneParam)url+='&zones='+zoneParam;
    if(ucParam)url+='&user_countries='+ucParam;
    if(dateFrom)url+='&date_from='+dateFrom;
    if(dateTo)url+='&date_to='+dateTo;
    try{
        const r=await fetch(url);
        if(myReq!==_pipeReqId)return;
        if(r.status===202)return;
        SC_DATA=await r.json();
        if(myReq!==_pipeReqId)return;
        if(SC_DATA.as_of)document.getElementById('sc-as-of').textContent='As of: '+SC_DATA.as_of;
        LY_GAP_SUM=SC_DATA.ly_gap_summary||{};
        renderScenarioTable(SC_DATA);
        const hasRows=(SC_DATA.dest_rows&&SC_DATA.dest_rows.length)||(SC_DATA.ly_gap_dest_rows&&SC_DATA.ly_gap_dest_rows.length);
        document.getElementById('scenario-section').style.display=hasRows?'block':'none';
    }catch(e){if(myReq===_pipeReqId)console.error('Predict error:',e)}
}

function renderScenarioTable(data){
    const isSell=bpMetric==='sell';
    const rows=data.dest_rows||[];
    const lyRows=data.ly_gap_dest_rows||[];
    const lySum=data.ly_gap_summary||{};
    const lyMap={};
    lyRows.forEach(r=>{lyMap[r.destination]=r});
    const exMap={};
    (PIPE_DEST_DATA||[]).forEach(r=>{exMap[r.destination]=isSell?(r.excess_sell||0):(r.excess_comm||0)});
    const allDests=new Set([...rows.map(r=>r.destination),...lyRows.map(r=>r.destination)]);
    const merged=[];
    allDests.forEach(dest=>{
        const sc=rows.find(r=>r.destination===dest)||{};
        const ly=lyMap[dest]||{};
        const _c=(k)=>isSell?(sc['sell_'+k]||0):(sc['comm_'+k]||0);
        const _g=(k)=>isSell?(ly['sgap_'+k]||0):(ly['gap_'+k]||0);
        const pastVal=isSell?(sc.past_sell||0):(sc.past_comm||0);
        const gpast=isSell?(ly.sgap_past||0):(ly.gap_past||0);
        merged.push({
            destination:dest,
            dest_zone:sc.dest_zone||ly.dest_zone||'Other',
            excess:exMap[dest]||0,
            past:pastVal,
            gpast:gpast,
            c30:_c('30d'), c90:_c('90d'), ceoy:_c('eoy'),
            g30:_g('30d'), g90:_g('90d'), geoy:_g('eoy'),
        });
    });
    merged.sort((a,b)=>b.ceoy-a.ceoy);
    const sum=data.summary||{};
    const _sv=(obj,k)=>isSell?(obj.sell||0):(obj[k]||0);
    const _gv=(obj)=>isSell?(obj.sgap||0):(obj.gap||0);
    const s30v=_sv(sum['30d']||{},'commission'), s90v=_sv(sum['90d']||{},'commission'), seyv=_sv(sum['eoy']||{},'commission');
    const g30v=_gv(lySum['30d']||{}), g90v=_gv(lySum['90d']||{}), geoyv=_gv(lySum['eoy']||{});
    const totalExcess=merged.reduce((a,r)=>a+r.excess,0);
    const mLabel=isSell?'Sell Amount (GMV)':'Commission';
    const BDR='border-left:2px solid #dfe6e9';
    const N=v=>v>0?fmtC(v):'\u2014';
    // 3 loss components + total, no duplication
    const r=merged[0]||{excess:0,gpast:0,c30:0,c90:0,ceoy:0,g30:0,g90:0,geoy:0};
    // Totals per time horizon (each = sum of 3 components)
    const tpast=r.excess+r.gpast;
    const t30=r.excess+r.c30+r.g30;
    const t90=r.excess+r.c90+r.g90;
    const teoy=r.excess+r.ceoy+r.geoy;
    let h=`<thead>
    <tr>
        <th rowspan="2" style="min-width:180px">Loss Component</th>
        <th class="num" rowspan="2" style="color:#636e72;${BDR}">Past<br>(Feb 28 — Today)</th>
        <th colspan="3" style="text-align:center;border-bottom:2px solid #e17055;${BDR}">Future (from Today)</th>
    </tr>
    <tr>
        <th class="num" style="color:#e17055">+30 days</th>
        <th class="num" style="color:#e17055">+90 days</th>
        <th class="num" style="color:#e17055;font-weight:700">End of Year</th>
    </tr>
    </thead><tbody>
    <tr style="color:#d63031">
        <td style="font-weight:600">1. Excess Cancellations</td>
        <td class="num" style="${BDR}">${N(r.excess)}</td>
        <td class="num">\u2014</td>
        <td class="num">\u2014</td>
        <td class="num">\u2014</td>
    </tr>
    <tr style="color:#e17055">
        <td style="font-weight:600">2. At-Risk (Future Active Bookings)</td>
        <td class="num" style="${BDR}">\u2014</td>
        <td class="num">${N(r.c30)}</td>
        <td class="num">${N(r.c90)}</td>
        <td class="num">${N(r.ceoy)}</td>
    </tr>
    <tr style="color:#636e72">
        <td style="font-weight:600">3. Last Year Gap (shortfall days only)</td>
        <td class="num" style="${BDR}">${N(r.gpast)}</td>
        <td class="num">${N(r.g30)}</td>
        <td class="num">${N(r.g90)}</td>
        <td class="num">${N(r.geoy)}</td>
    </tr>
    <tr style="color:#7c3aed;background:#faf5ff;font-weight:800;border-top:2px solid #7c3aed">
        <td>Total = 1 + 2 + 3</td>
        <td class="num" style="${BDR}">${N(tpast)}</td>
        <td class="num">${N(t30)}</td>
        <td class="num">${N(t90)}</td>
        <td class="num">${N(teoy)}</td>
    </tr>`;
    h+='</tbody>';
    document.getElementById('sc-table').innerHTML=h;
}

// Kick off
loadPipeline();
</script>
</body>
</html>
"""
