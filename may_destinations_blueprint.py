"""
May Destinations Analysis — Turkey & Egypt
Should we push these destinations for May holidays?
Registered as Flask Blueprint with url_prefix='/may_analysis'.
"""

import os
import pandas as pd
import numpy as np
import vertica_python
import threading
from flask import Blueprint, jsonify, render_template_string, request
from datetime import datetime, timedelta
from config import VERTICA_CONFIG

may_bp = Blueprint('may_analysis', __name__, url_prefix='/may_analysis')

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
BRANDS = "'zen_brand.com','www.zen_brand.com','b2b_brand.com','rt_brand.travel','b2c_brand_main','whitelabel_brand'"
BRAND_GROUP_SQL = """CASE
  WHEN s.brand_name IN ('zen_brand.com','www.zen_brand.com') THEN 'zen'
  WHEN s.brand_name = 'b2b_brand.com' THEN 'rh'
  WHEN s.brand_name = 'rt_brand.travel' THEN 'rt'
  WHEN s.brand_name IN ('b2c_brand_main','whitelabel_brand') THEN 'ost'
  ELSE 'other'
END"""

TARGET_COUNTRIES = ['Turkey', 'Turkiye', 'Egypt']
MAY_START = '2026-05-01'
MAY_END = '2026-05-31'
MAY_START_LY = '2025-05-01'
MAY_END_LY = '2025-05-31'

# ---------------------------------------------------------------------------
# DB helper
# ---------------------------------------------------------------------------
def _run_sql(sql):
    with vertica_python.connect(**VERTICA_CONFIG) as conn:
        return pd.read_sql(sql, conn)

# ---------------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------------
_cache = {}
_cache_lock = threading.Lock()
_loading = {}

def _get_cached(key, loader):
    with _cache_lock:
        if key in _cache:
            ts, data = _cache[key]
            if (datetime.now() - ts).total_seconds() < 1800:
                return data, True
        if key in _loading and _loading[key]:
            return None, False
        _loading[key] = True

    def _do():
        try:
            data = loader()
            with _cache_lock:
                _cache[key] = (datetime.now(), data)
                _loading[key] = False
        except Exception as e:
            print(f"[may_analysis] Error loading {key}: {e}")
            with _cache_lock:
                _loading[key] = False

    threading.Thread(target=_do, daemon=True).start()
    return None, False

# ---------------------------------------------------------------------------
# SQL Queries
# ---------------------------------------------------------------------------
COUNTRIES_SQL = ",".join(f"'{c}'" for c in TARGET_COUNTRIES)

def _load_weekly_trends():
    """Block 1: Weekly booking trends CY vs LY by booking creation week"""
    sql = f"""
    WITH base AS (
        SELECT
            DATE_TRUNC('week', s.created_at)::date AS week_start,
            CASE WHEN s.country_name_en IN ('Turkey','Turkiye') THEN 'Turkey'
                 ELSE s.country_name_en END AS destination,
            {BRAND_GROUP_SQL} AS brand_group,
            COUNT(DISTINCT CASE WHEN s.cancelled_at IS NULL THEN s.order_id END) AS active_bookings,
            COUNT(DISTINCT CASE WHEN s.cancelled_at IS NOT NULL THEN s.order_id END) AS cancelled_bookings,
            COUNT(DISTINCT s.order_id) AS total_bookings,
            COALESCE(SUM(CASE WHEN s.cancelled_at IS NULL THEN s.commission_and_override_usd ELSE 0 END), 0) AS active_commission,
            COALESCE(SUM(CASE WHEN s.cancelled_at IS NOT NULL THEN s.commission_and_override_usd ELSE 0 END), 0) AS cancelled_commission,
            COALESCE(SUM(CASE WHEN s.cancelled_at IS NULL THEN s.amount_sell_usd ELSE 0 END), 0) AS active_sell,
            COALESCE(SUM(CASE WHEN s.cancelled_at IS NOT NULL THEN s.amount_sell_usd ELSE 0 END), 0) AS cancelled_sell
        FROM analytics_dw.sales_data s
        WHERE s.brand_name IN ({BRANDS})
          AND s.country_name_en IN ({COUNTRIES_SQL})
          AND s.created_at >= '2026-01-01' AND s.created_at < '2026-04-28'
        GROUP BY 1,2,3
    ),
    base_ly AS (
        SELECT
            DATE_TRUNC('week', s.created_at)::date AS week_start,
            CASE WHEN s.country_name_en IN ('Turkey','Turkiye') THEN 'Turkey'
                 ELSE s.country_name_en END AS destination,
            {BRAND_GROUP_SQL} AS brand_group,
            COUNT(DISTINCT CASE WHEN s.cancelled_at IS NULL THEN s.order_id END) AS active_bookings,
            COUNT(DISTINCT CASE WHEN s.cancelled_at IS NOT NULL THEN s.order_id END) AS cancelled_bookings,
            COUNT(DISTINCT s.order_id) AS total_bookings,
            COALESCE(SUM(CASE WHEN s.cancelled_at IS NULL THEN s.commission_and_override_usd ELSE 0 END), 0) AS active_commission,
            COALESCE(SUM(CASE WHEN s.cancelled_at IS NOT NULL THEN s.commission_and_override_usd ELSE 0 END), 0) AS cancelled_commission,
            COALESCE(SUM(CASE WHEN s.cancelled_at IS NULL THEN s.amount_sell_usd ELSE 0 END), 0) AS active_sell,
            COALESCE(SUM(CASE WHEN s.cancelled_at IS NOT NULL THEN s.amount_sell_usd ELSE 0 END), 0) AS cancelled_sell
        FROM analytics_dw.sales_data s
        WHERE s.brand_name IN ({BRANDS})
          AND s.country_name_en IN ({COUNTRIES_SQL})
          AND s.created_at >= '2025-01-01' AND s.created_at < '2025-04-28'
        GROUP BY 1,2,3
    )
    SELECT 'cy' AS year_label, * FROM base
    UNION ALL
    SELECT 'ly' AS year_label, * FROM base_ly
    ORDER BY year_label, week_start
    """
    return _run_sql(sql)


def _load_booking_window():
    """Block 2: Booking window for May arrivals — how far in advance do people book?"""
    sql = f"""
    SELECT
        CASE WHEN s.country_name_en IN ('Turkey','Turkiye') THEN 'Turkey'
             ELSE s.country_name_en END AS destination,
        {BRAND_GROUP_SQL} AS brand_group,
        'cy' AS year_label,
        DATEDIFF('day', DATE(b.created_date_time), b.arrival_date) AS lead_days,
        COUNT(DISTINCT s.order_id) AS bookings,
        COALESCE(SUM(s.commission_and_override_usd), 0) AS commission,
        COALESCE(SUM(s.amount_sell_usd), 0) AS sell
    FROM analytics_dw.sales_data s
    JOIN public.booking b ON s.order_id = b.id
    WHERE s.brand_name IN ({BRANDS})
      AND s.country_name_en IN ({COUNTRIES_SQL})
      AND b.arrival_date BETWEEN '{MAY_START}' AND '{MAY_END}'
      AND b.is_gross IS TRUE
    GROUP BY 1,2,3,4

    UNION ALL

    SELECT
        CASE WHEN s.country_name_en IN ('Turkey','Turkiye') THEN 'Turkey'
             ELSE s.country_name_en END AS destination,
        {BRAND_GROUP_SQL} AS brand_group,
        'ly' AS year_label,
        DATEDIFF('day', DATE(b.created_date_time), b.arrival_date) AS lead_days,
        COUNT(DISTINCT s.order_id) AS bookings,
        COALESCE(SUM(s.commission_and_override_usd), 0) AS commission,
        COALESCE(SUM(s.amount_sell_usd), 0) AS sell
    FROM analytics_dw.sales_data s
    JOIN public.booking b ON s.order_id = b.id
    WHERE s.brand_name IN ({BRANDS})
      AND s.country_name_en IN ({COUNTRIES_SQL})
      AND b.arrival_date BETWEEN '{MAY_START_LY}' AND '{MAY_END_LY}'
      AND b.is_gross IS TRUE
    GROUP BY 1,2,3,4
    ORDER BY year_label, destination, lead_days
    """
    return _run_sql(sql)


def _load_adr():
    """Block 3: ADR (Average Daily Rate) for May arrivals by booking week"""
    sql = f"""
    SELECT
        DATE_TRUNC('week', b.created_date_time)::date AS booking_week,
        CASE WHEN s.country_name_en IN ('Turkey','Turkiye') THEN 'Turkey'
             ELSE s.country_name_en END AS destination,
        {BRAND_GROUP_SQL} AS brand_group,
        'cy' AS year_label,
        COUNT(DISTINCT s.order_id) AS bookings,
        COALESCE(SUM(s.amount_sell_usd), 0) AS total_sell,
        COALESCE(SUM(DATEDIFF('day', b.arrival_date, b.departure_date)), 0) AS total_nights
    FROM analytics_dw.sales_data s
    JOIN public.booking b ON s.order_id = b.id
    WHERE s.brand_name IN ({BRANDS})
      AND s.country_name_en IN ({COUNTRIES_SQL})
      AND b.arrival_date BETWEEN '{MAY_START}' AND '{MAY_END}'
      AND s.cancelled_at IS NULL
      AND b.is_gross IS TRUE
    GROUP BY 1,2,3,4

    UNION ALL

    SELECT
        DATE_TRUNC('week', b.created_date_time)::date AS booking_week,
        CASE WHEN s.country_name_en IN ('Turkey','Turkiye') THEN 'Turkey'
             ELSE s.country_name_en END AS destination,
        {BRAND_GROUP_SQL} AS brand_group,
        'ly' AS year_label,
        COUNT(DISTINCT s.order_id) AS bookings,
        COALESCE(SUM(s.amount_sell_usd), 0) AS total_sell,
        COALESCE(SUM(DATEDIFF('day', b.arrival_date, b.departure_date)), 0) AS total_nights
    FROM analytics_dw.sales_data s
    JOIN public.booking b ON s.order_id = b.id
    WHERE s.brand_name IN ({BRANDS})
      AND s.country_name_en IN ({COUNTRIES_SQL})
      AND b.arrival_date BETWEEN '{MAY_START_LY}' AND '{MAY_END_LY}'
      AND s.cancelled_at IS NULL
      AND b.is_gross IS TRUE
    GROUP BY 1,2,3,4
    ORDER BY year_label, booking_week
    """
    return _run_sql(sql)


def _load_cancel_rate():
    """Block 4: Cancel rate by week for Turkey/Egypt — CY vs LY"""
    sql = f"""
    SELECT
        DATE_TRUNC('week', s.created_at)::date AS week_start,
        CASE WHEN s.country_name_en IN ('Turkey','Turkiye') THEN 'Turkey'
             ELSE s.country_name_en END AS destination,
        {BRAND_GROUP_SQL} AS brand_group,
        'cy' AS year_label,
        COUNT(DISTINCT s.order_id) AS total_bookings,
        COUNT(DISTINCT CASE WHEN s.cancelled_at IS NOT NULL THEN s.order_id END) AS cancelled_bookings,
        COUNT(DISTINCT CASE WHEN s.cancelled_at IS NULL THEN s.order_id END) AS active_bookings
    FROM analytics_dw.sales_data s
    WHERE s.brand_name IN ({BRANDS})
      AND s.country_name_en IN ({COUNTRIES_SQL})
      AND s.created_at >= '2026-01-01' AND s.created_at < '2026-04-28'
    GROUP BY 1,2,3,4

    UNION ALL

    SELECT
        DATE_TRUNC('week', s.created_at)::date AS week_start,
        CASE WHEN s.country_name_en IN ('Turkey','Turkiye') THEN 'Turkey'
             ELSE s.country_name_en END AS destination,
        {BRAND_GROUP_SQL} AS brand_group,
        'ly' AS year_label,
        COUNT(DISTINCT s.order_id) AS total_bookings,
        COUNT(DISTINCT CASE WHEN s.cancelled_at IS NOT NULL THEN s.order_id END) AS cancelled_bookings,
        COUNT(DISTINCT CASE WHEN s.cancelled_at IS NULL THEN s.order_id END) AS active_bookings
    FROM analytics_dw.sales_data s
    WHERE s.brand_name IN ({BRANDS})
      AND s.country_name_en IN ({COUNTRIES_SQL})
      AND s.created_at >= '2025-01-01' AND s.created_at < '2025-04-28'
    GROUP BY 1,2,3,4
    ORDER BY year_label, week_start
    """
    return _run_sql(sql)


def _load_sessions():
    """Block 5: Sessions & Conversion Rate for Turkey/Egypt — weekly CY vs LY"""
    sql = f"""
    SELECT
        DATE_TRUNC('week', created_date)::date AS week_start,
        CASE WHEN country_name_en IN ('Turkey','Turkiye') THEN 'Turkey'
             ELSE country_name_en END AS destination,
        'cy' AS year_label,
        SUM(sessions) AS sessions,
        SUM(GBB) AS gbb
    FROM analytics_dw.b2c_performance_dashboard_source_short
    WHERE country_name_en IN ({COUNTRIES_SQL})
      AND created_date >= '2026-01-01' AND created_date < '2026-04-28'
      AND is_technical_appsflyer_session <> 'true'
      AND brand_name NOT IN ('www.zen_brand.com', 'zen_brand.com')
    GROUP BY 1,2,3

    UNION ALL

    SELECT
        DATE_TRUNC('week', created_date)::date AS week_start,
        CASE WHEN country_name_en IN ('Turkey','Turkiye') THEN 'Turkey'
             ELSE country_name_en END AS destination,
        'ly' AS year_label,
        SUM(sessions) AS sessions,
        SUM(GBB) AS gbb
    FROM analytics_dw.b2c_performance_dashboard_source_short
    WHERE country_name_en IN ({COUNTRIES_SQL})
      AND created_date >= '2025-01-01' AND created_date < '2025-04-28'
      AND is_technical_appsflyer_session <> 'true'
      AND brand_name NOT IN ('www.zen_brand.com', 'zen_brand.com')
    GROUP BY 1,2,3

    UNION ALL

    -- Zen sessions separately
    SELECT
        DATE_TRUNC('week', created_date)::date AS week_start,
        CASE WHEN country_name_en IN ('Turkey','Turkiye') THEN 'Turkey'
             ELSE country_name_en END AS destination,
        'cy' AS year_label,
        SUM(sessions) AS sessions,
        SUM(GBB) AS gbb
    FROM analytics_dw.b2c_performance_dashboard_source_zen
    WHERE country_name_en IN ({COUNTRIES_SQL})
      AND created_date >= '2026-01-01' AND created_date < '2026-04-28'
      AND is_technical_appsflyer_session <> 'true'
    GROUP BY 1,2,3

    UNION ALL

    SELECT
        DATE_TRUNC('week', created_date)::date AS week_start,
        CASE WHEN country_name_en IN ('Turkey','Turkiye') THEN 'Turkey'
             ELSE country_name_en END AS destination,
        'ly' AS year_label,
        SUM(sessions) AS sessions,
        SUM(GBB) AS gbb
    FROM analytics_dw.b2c_performance_dashboard_source_zen
    WHERE country_name_en IN ({COUNTRIES_SQL})
      AND created_date >= '2025-01-01' AND created_date < '2025-04-28'
      AND is_technical_appsflyer_session <> 'true'
    GROUP BY 1,2,3
    ORDER BY year_label, week_start
    """
    return _run_sql(sql)


def _load_sankey():
    """User displacement: where did ALL LY travelers go after conflict? Top 30 LY destinations."""
    sql = f"""
    WITH ly_bookings AS (
        SELECT DISTINCT b.user_id,
            CASE WHEN s.country_name_en IN ('Turkey','Turkiye') THEN 'Turkey'
                 ELSE COALESCE(NULLIF(s.country_name_en, ''), 'Unknown') END AS ly_destination
        FROM analytics_dw.sales_data s
        JOIN public.booking b ON s.order_id = b.id
        WHERE s.brand_name IN ('b2c_brand_main','whitelabel_brand')
          AND s.cancelled_at IS NULL
          AND b.arrival_date >= '2025-01-01' AND b.arrival_date <= '2025-12-31'
    ),
    top_dest AS (
        SELECT ly_destination, COUNT(DISTINCT user_id) AS cnt
        FROM ly_bookings
        GROUP BY 1
        ORDER BY cnt DESC
        LIMIT 30
    ),
    ly_user_ids AS (
        SELECT DISTINCT lb.user_id,
            CASE WHEN td.ly_destination IS NOT NULL THEN lb.ly_destination
                 ELSE 'Other Countries' END AS ly_destination
        FROM ly_bookings lb
        LEFT JOIN top_dest td ON lb.ly_destination = td.ly_destination
    ),
    cy_bookings AS (
        SELECT DISTINCT b.user_id,
            CASE WHEN s.country_name_en IN ('Turkey','Turkiye') THEN 'Turkey'
                 ELSE COALESCE(NULLIF(s.country_name_en, ''), 'Unknown') END AS cy_destination,
            s.cancelled_at IS NULL AS is_active,
            s.commission_and_override_usd AS commission
        FROM analytics_dw.sales_data s
        JOIN public.booking b ON s.order_id = b.id
        WHERE s.brand_name IN ('b2c_brand_main','whitelabel_brand')
          AND DATE(b.created_date_time) >= '2026-02-28'
          AND b.is_gross IS TRUE
    )
    SELECT
        lu.ly_destination AS source,
        COALESCE(cb.cy_destination, 'No Booking') AS target,
        COUNT(DISTINCT lu.user_id) AS users,
        COALESCE(SUM(CASE WHEN cb.is_active THEN cb.commission ELSE 0 END), 0) AS commission
    FROM ly_user_ids lu
    LEFT JOIN cy_bookings cb ON lu.user_id = cb.user_id
    GROUP BY 1, 2
    ORDER BY users DESC
    """
    return _run_sql(sql)


def _load_sessions_share():
    """Sessions share by destination country — ISO week, CY + LY, B2C_Company only.
    From b2c_performance_dashboard_source_short."""
    sql = """
    SELECT 'cy' AS period,
        DATE_PART('isoyear', created_date)::int AS iso_year,
        DATE_PART('week', created_date)::int AS iso_week,
        COALESCE(NULLIF(country_name_en, ''), 'Unknown') AS destination,
        SUM(sessions) AS sessions
    FROM analytics_dw.b2c_performance_dashboard_source_short
    WHERE created_date >= '2026-01-01'
      AND created_date <= CURRENT_DATE
      AND brand_name IN ('b2c_brand_main')
      AND is_technical_appsflyer_session <> 'true'
    GROUP BY 1, 2, 3, 4

    UNION ALL

    SELECT 'ly' AS period,
        DATE_PART('isoyear', created_date)::int AS iso_year,
        DATE_PART('week', created_date)::int AS iso_week,
        COALESCE(NULLIF(country_name_en, ''), 'Unknown') AS destination,
        SUM(sessions) AS sessions
    FROM analytics_dw.b2c_performance_dashboard_source_short
    WHERE created_date >= '2025-01-01'
      AND created_date <= DATE(CURRENT_DATE - INTERVAL '1 year')
      AND brand_name IN ('b2c_brand_main')
      AND is_technical_appsflyer_session <> 'true'
    GROUP BY 1, 2, 3, 4
    ORDER BY 1, 3, 4
    """
    return _run_sql(sql)


def _load_may_pipeline():
    """May arrivals pipeline: active vs cancelled by arrival date"""
    sql = f"""
    SELECT
        b.arrival_date::date AS arrival_day,
        CASE WHEN s.country_name_en IN ('Turkey','Turkiye') THEN 'Turkey'
             ELSE s.country_name_en END AS destination,
        {BRAND_GROUP_SQL} AS brand_group,
        'cy' AS year_label,
        COUNT(DISTINCT CASE WHEN s.cancelled_at IS NULL THEN s.order_id END) AS active_bookings,
        COUNT(DISTINCT CASE WHEN s.cancelled_at IS NOT NULL THEN s.order_id END) AS cancelled_bookings,
        COALESCE(SUM(CASE WHEN s.cancelled_at IS NULL THEN s.commission_and_override_usd ELSE 0 END), 0) AS active_commission,
        COALESCE(SUM(CASE WHEN s.cancelled_at IS NULL THEN s.amount_sell_usd ELSE 0 END), 0) AS active_sell
    FROM analytics_dw.sales_data s
    JOIN public.booking b ON s.order_id = b.id
    WHERE s.brand_name IN ({BRANDS})
      AND s.country_name_en IN ({COUNTRIES_SQL})
      AND b.arrival_date BETWEEN '{MAY_START}' AND '{MAY_END}'
      AND b.is_gross IS TRUE
    GROUP BY 1,2,3,4

    UNION ALL

    SELECT
        b.arrival_date::date AS arrival_day,
        CASE WHEN s.country_name_en IN ('Turkey','Turkiye') THEN 'Turkey'
             ELSE s.country_name_en END AS destination,
        {BRAND_GROUP_SQL} AS brand_group,
        'ly' AS year_label,
        COUNT(DISTINCT CASE WHEN s.cancelled_at IS NULL THEN s.order_id END) AS active_bookings,
        COUNT(DISTINCT CASE WHEN s.cancelled_at IS NOT NULL THEN s.order_id END) AS cancelled_bookings,
        COALESCE(SUM(CASE WHEN s.cancelled_at IS NULL THEN s.commission_and_override_usd ELSE 0 END), 0) AS active_commission,
        COALESCE(SUM(CASE WHEN s.cancelled_at IS NULL THEN s.amount_sell_usd ELSE 0 END), 0) AS active_sell
    FROM analytics_dw.sales_data s
    JOIN public.booking b ON s.order_id = b.id
    WHERE s.brand_name IN ({BRANDS})
      AND s.country_name_en IN ({COUNTRIES_SQL})
      AND b.arrival_date BETWEEN '{MAY_START_LY}' AND '{MAY_END_LY}'
      AND b.is_gross IS TRUE
    GROUP BY 1,2,3,4
    ORDER BY year_label, arrival_day
    """
    return _run_sql(sql)


# ---------------------------------------------------------------------------
# API Endpoints
# ---------------------------------------------------------------------------
@may_bp.route('/')
def index():
    return render_template_string(TEMPLATE)


@may_bp.route('/api/weekly_trends')
def api_weekly_trends():
    brand = request.args.get('brand', 'all')
    data, ready = _get_cached('weekly_trends', _load_weekly_trends)
    if not ready:
        return jsonify({'status': 'loading'}), 202
    df = data.copy()
    if brand != 'all':
        df = df[df['brand_group'] == brand]
    # Aggregate by week + destination + year
    grp = df.groupby(['year_label', 'week_start', 'destination']).agg(
        active_bookings=('active_bookings', 'sum'),
        cancelled_bookings=('cancelled_bookings', 'sum'),
        total_bookings=('total_bookings', 'sum'),
        active_commission=('active_commission', 'sum'),
        cancelled_commission=('cancelled_commission', 'sum'),
        active_sell=('active_sell', 'sum'),
        cancelled_sell=('cancelled_sell', 'sum'),
    ).reset_index()
    rows = []
    for _, r in grp.iterrows():
        rows.append({
            'year': r['year_label'],
            'week': r['week_start'].strftime('%Y-%m-%d'),
            'destination': r['destination'],
            'active_bookings': int(r['active_bookings']),
            'cancelled_bookings': int(r['cancelled_bookings']),
            'total_bookings': int(r['total_bookings']),
            'active_commission': round(float(r['active_commission']), 2),
            'cancelled_commission': round(float(r['cancelled_commission']), 2),
            'active_sell': round(float(r['active_sell']), 2),
        })
    return jsonify({'rows': rows})


@may_bp.route('/api/booking_window')
def api_booking_window():
    brand = request.args.get('brand', 'all')
    data, ready = _get_cached('booking_window', _load_booking_window)
    if not ready:
        return jsonify({'status': 'loading'}), 202
    df = data.copy()
    if brand != 'all':
        df = df[df['brand_group'] == brand]
    # Bin lead days
    bins = [0, 1, 7, 14, 30, 60, 90, 999]
    labels = ['0-1 days', '2-7 days', '8-14 days', '15-30 days', '31-60 days', '61-90 days', '90+ days']
    df['lead_bin'] = pd.cut(df['lead_days'], bins=bins, labels=labels, right=True)
    grp = df.groupby(['year_label', 'destination', 'lead_bin']).agg(
        bookings=('bookings', 'sum'),
        commission=('commission', 'sum'),
        sell=('sell', 'sum'),
    ).reset_index()
    rows = []
    for _, r in grp.iterrows():
        rows.append({
            'year': r['year_label'],
            'destination': r['destination'],
            'lead_bin': str(r['lead_bin']),
            'bookings': int(r['bookings']),
            'commission': round(float(r['commission']), 2),
            'sell': round(float(r['sell']), 2),
        })
    return jsonify({'rows': rows})


@may_bp.route('/api/adr')
def api_adr():
    brand = request.args.get('brand', 'all')
    data, ready = _get_cached('adr', _load_adr)
    if not ready:
        return jsonify({'status': 'loading'}), 202
    df = data.copy()
    if brand != 'all':
        df = df[df['brand_group'] == brand]
    grp = df.groupby(['year_label', 'booking_week', 'destination']).agg(
        bookings=('bookings', 'sum'),
        total_sell=('total_sell', 'sum'),
        total_nights=('total_nights', 'sum'),
    ).reset_index()
    rows = []
    for _, r in grp.iterrows():
        nights = float(r['total_nights'])
        adr = round(float(r['total_sell']) / nights, 2) if nights > 0 else 0
        alos = round(nights / float(r['bookings']), 1) if float(r['bookings']) > 0 else 0
        rows.append({
            'year': r['year_label'],
            'week': r['booking_week'].strftime('%Y-%m-%d'),
            'destination': r['destination'],
            'bookings': int(r['bookings']),
            'adr': adr,
            'alos': alos,
            'total_sell': round(float(r['total_sell']), 2),
        })
    return jsonify({'rows': rows})


@may_bp.route('/api/cancel_rate')
def api_cancel_rate():
    brand = request.args.get('brand', 'all')
    data, ready = _get_cached('cancel_rate', _load_cancel_rate)
    if not ready:
        return jsonify({'status': 'loading'}), 202
    df = data.copy()
    if brand != 'all':
        df = df[df['brand_group'] == brand]
    grp = df.groupby(['year_label', 'week_start', 'destination']).agg(
        total_bookings=('total_bookings', 'sum'),
        cancelled_bookings=('cancelled_bookings', 'sum'),
        active_bookings=('active_bookings', 'sum'),
    ).reset_index()
    rows = []
    for _, r in grp.iterrows():
        total = int(r['total_bookings'])
        cancelled = int(r['cancelled_bookings'])
        rate = round(cancelled / total * 100, 2) if total > 0 else 0
        rows.append({
            'year': r['year_label'],
            'week': r['week_start'].strftime('%Y-%m-%d'),
            'destination': r['destination'],
            'total_bookings': total,
            'cancelled_bookings': cancelled,
            'active_bookings': int(r['active_bookings']),
            'cancel_rate': rate,
        })
    return jsonify({'rows': rows})


@may_bp.route('/api/sankey')
def api_sankey():
    data, ready = _get_cached('sankey', _load_sankey)
    if not ready:
        return jsonify({'status': 'loading'}), 202
    df = data.copy()
    # Top 15 destinations + group rest as "Other"
    top_targets = df.groupby('target')['users'].sum().nlargest(30).index.tolist()
    df['target_grouped'] = df['target'].apply(lambda x: x if x in top_targets else 'Other')
    grp = df.groupby(['source', 'target_grouped']).agg(
        users=('users', 'sum'),
        commission=('commission', 'sum'),
    ).reset_index()
    rows = []
    for _, r in grp.iterrows():
        rows.append({
            'source': r['source'],
            'target': r['target_grouped'],
            'users': int(r['users']),
            'commission': round(float(r['commission']), 2),
        })
    return jsonify({'rows': sorted(rows, key=lambda x: -x['users'])})


@may_bp.route('/api/sessions')
def api_sessions():
    data, ready = _get_cached('sessions', _load_sessions)
    if not ready:
        return jsonify({'status': 'loading'}), 202
    df = data.copy()
    # Aggregate (zen + non-zen combined)
    grp = df.groupby(['year_label', 'week_start', 'destination']).agg(
        sessions=('sessions', 'sum'),
        gbb=('gbb', 'sum'),
    ).reset_index()
    rows = []
    for _, r in grp.iterrows():
        sess = int(r['sessions'])
        gbb = int(r['gbb'])
        cr = round(gbb / sess * 100, 2) if sess > 0 else 0
        rows.append({
            'year': r['year_label'],
            'week': r['week_start'].strftime('%Y-%m-%d'),
            'destination': r['destination'],
            'sessions': sess,
            'gbb': gbb,
            'conversion_rate': cr,
        })
    return jsonify({'rows': rows})


@may_bp.route('/api/sessions_share')
def api_sessions_share():
    data, ready = _get_cached('sessions_share', _load_sessions_share)
    if not ready:
        return jsonify({'status': 'loading'}), 202
    df = data.copy()
    if df.empty:
        return jsonify({'weeks': [], 'countries': [], 'stats': []})

    # Split CY and LY
    df_cy = df[df['period'] == 'cy'].copy()
    df_ly = df[df['period'] == 'ly'].copy()

    df_cy['week_label'] = df_cy['iso_year'].astype(str) + '-W' + df_cy['iso_week'].astype(str).str.zfill(2)
    df_ly['week_label'] = df_ly['iso_year'].astype(str) + '-W' + df_ly['iso_week'].astype(str).str.zfill(2)

    # CY week totals and weeks list
    cy_week_totals = df_cy.groupby('week_label')['sessions'].sum().to_dict()
    weeks = sorted(df_cy['week_label'].unique().tolist())

    # LY week totals — use CY week numbers for alignment
    # LY data has 2025 iso_year, so we need to remap: 2025-W01 → align with 2026-W01
    ly_week_totals_raw = df_ly.groupby('iso_week')['sessions'].sum().to_dict()
    # Build LY week labels aligned to CY format (same week numbers)
    ly_iso_weeks = sorted(df_ly['iso_week'].unique().tolist())

    # Top 20 for chart (CY only)
    top20 = df_cy.groupby('destination')['sessions'].sum().nlargest(20).index.tolist()
    df_top = df_cy[df_cy['destination'].isin(top20)].copy()
    countries_chart = df_top.groupby('destination')['sessions'].sum().sort_values(ascending=False).index.tolist()
    series = {}
    abs_series = {}
    for c in countries_chart:
        cdf = df_top[df_top['destination'] == c].set_index('week_label')['sessions'].to_dict()
        series[c] = [round(float(cdf.get(w, 0)) / cy_week_totals.get(w, 1) * 100, 2) for w in weeks]
        abs_series[c] = [int(cdf.get(w, 0)) for w in weeks]

    # Build LY series for YoY comparison — all countries, aligned by iso_week
    # For each CY week (e.g. 2026-W05), find corresponding LY week (iso_week=5 in 2025 data)
    ly_series = {}
    ly_abs_series = {}
    all_countries_set = set(df_cy['destination'].unique()) | set(df_ly['destination'].unique())
    for c in all_countries_set:
        ly_cdf = df_ly[df_ly['destination'] == c]
        ly_by_week = ly_cdf.set_index('iso_week')['sessions'].to_dict()
        cy_vals = []
        ly_vals = []
        for w in weeks:
            # Extract iso_week number from week label like "2026-W05"
            wn = int(w.split('-W')[1])
            ly_sess = int(ly_by_week.get(wn, 0))
            ly_total = ly_week_totals_raw.get(wn, 1)
            ly_share = round(float(ly_sess) / ly_total * 100, 2) if ly_total > 0 else 0
            ly_vals.append(ly_share)
            cy_vals.append(ly_sess)
        ly_series[c] = ly_vals
        ly_abs_series[c] = cy_vals

    # Build CY share series for ALL countries (for YoY expandable rows)
    all_cy_series = {}
    all_cy_abs = {}
    for c in df_cy['destination'].unique():
        cdf = df_cy[df_cy['destination'] == c].set_index('week_label')['sessions'].to_dict()
        all_cy_series[c] = [round(float(cdf.get(w, 0)) / cy_week_totals.get(w, 1) * 100, 2) for w in weeks]
        all_cy_abs[c] = [int(cdf.get(w, 0)) for w in weeks]

    # Stats for ALL countries (not just top 20)
    conflict_week = '2026-W09'
    ci = weeks.index(conflict_week) if conflict_week in weeks else len(weeks)
    pre_weeks = weeks[:ci]
    post_weeks = weeks[ci:]

    all_countries = df_cy.groupby('destination')['sessions'].sum().sort_values(ascending=False).index.tolist()
    stats = []
    for c in all_countries:
        cdf = df_cy[df_cy['destination'] == c].set_index('week_label')['sessions'].to_dict()
        pct_vals = [float(cdf.get(w, 0)) / cy_week_totals.get(w, 1) * 100 for w in weeks]
        abs_vals = [int(cdf.get(w, 0)) for w in weeks]

        pre_pcts = pct_vals[:ci]
        post_pcts = pct_vals[ci:]
        pre_abs = abs_vals[:ci]
        post_abs = abs_vals[ci:]

        pre_avg = float(np.mean(pre_pcts)) if pre_pcts else 0
        post_avg = float(np.mean(post_pcts)) if post_pcts else 0
        pre_std = float(np.std(pre_pcts, ddof=1)) if len(pre_pcts) > 1 else 0
        post_std = float(np.std(post_pcts, ddof=1)) if len(post_pcts) > 1 else 0
        pre_sess = sum(pre_abs)
        post_sess = sum(post_abs)
        total_sess = pre_sess + post_sess

        diff_pp = post_avg - pre_avg

        # YoY change: CY avg share vs LY avg share (same weeks)
        ly_cdf = df_ly[df_ly['destination'] == c]
        ly_by_week = ly_cdf.set_index('iso_week')['sessions'].to_dict()
        ly_pct_vals = []
        for w in weeks:
            wn = int(w.split('-W')[1])
            ly_s = float(ly_by_week.get(wn, 0))
            ly_t = ly_week_totals_raw.get(wn, 1)
            ly_pct_vals.append(ly_s / ly_t * 100 if ly_t > 0 else 0)
        cy_avg_all = float(np.mean(pct_vals)) if pct_vals else 0
        ly_avg_all = float(np.mean(ly_pct_vals)) if ly_pct_vals else 0
        yoy_diff_pp = cy_avg_all - ly_avg_all
        pct_change = ((cy_avg_all - ly_avg_all) / ly_avg_all * 100) if ly_avg_all > 0.01 else 0

        # Confidence score 1-10: is this a real trend or noise?
        effect_d = abs(diff_pp) / pre_std if pre_std > 0.01 else 10
        if pre_avg > 0.01:
            same_dir = sum(1 for p in post_pcts if (p - pre_avg) * diff_pp > 0)
            consistency = same_dir / len(post_pcts) if post_pcts else 0
        else:
            consistency = 0.5
        n_factor = min(1.0, len(post_pcts) / 6)
        mag_factor = min(1.0, abs(diff_pp) / 2.0)
        t_val = 0
        if pre_std > 0 and post_std > 0 and len(pre_pcts) > 1 and len(post_pcts) > 1:
            se = np.sqrt(pre_std**2 / len(pre_pcts) + post_std**2 / len(post_pcts))
            t_val = abs(diff_pp) / se if se > 0 else 0
        t_factor = min(1.0, t_val / 3.0)

        raw_score = (effect_d * 0.25 + consistency * 0.25 + n_factor * 0.15 +
                     mag_factor * 0.15 + t_factor * 0.20)
        confidence = max(1, min(10, round(raw_score * 10)))

        stats.append({
            'country': c,
            'pre_avg': round(pre_avg, 2),
            'post_avg': round(post_avg, 2),
            'diff_pp': round(diff_pp, 2),
            'pct_change': round(pct_change, 1),
            'ly_avg': round(ly_avg_all, 2),
            'cy_avg': round(cy_avg_all, 2),
            'yoy_diff_pp': round(yoy_diff_pp, 2),
            'pre_std': round(pre_std, 2),
            'post_std': round(post_std, 2),
            'pre_sess': pre_sess,
            'post_sess': post_sess,
            'total_sess': total_sess,
            'confidence': confidence,
            'direction': 'up' if diff_pp > 0 else ('down' if diff_pp < 0 else 'flat'),
        })

    return jsonify({
        'weeks': weeks, 'countries': countries_chart, 'series': series,
        'abs_series': abs_series, 'all_cy_series': all_cy_series, 'all_cy_abs': all_cy_abs,
        'ly_series': ly_series, 'ly_abs_series': ly_abs_series,
        'stats': stats, 'conflict_week': conflict_week,
    })


@may_bp.route('/api/may_pipeline')
def api_may_pipeline():
    brand = request.args.get('brand', 'all')
    data, ready = _get_cached('may_pipeline', _load_may_pipeline)
    if not ready:
        return jsonify({'status': 'loading'}), 202
    df = data.copy()
    if brand != 'all':
        df = df[df['brand_group'] == brand]
    grp = df.groupby(['year_label', 'arrival_day', 'destination']).agg(
        active_bookings=('active_bookings', 'sum'),
        cancelled_bookings=('cancelled_bookings', 'sum'),
        active_commission=('active_commission', 'sum'),
        active_sell=('active_sell', 'sum'),
    ).reset_index()
    rows = []
    for _, r in grp.iterrows():
        rows.append({
            'year': r['year_label'],
            'day': r['arrival_day'].strftime('%Y-%m-%d'),
            'destination': r['destination'],
            'active_bookings': int(r['active_bookings']),
            'cancelled_bookings': int(r['cancelled_bookings']),
            'active_commission': round(float(r['active_commission']), 2),
            'active_sell': round(float(r['active_sell']), 2),
        })
    return jsonify({'rows': rows})


# ---------------------------------------------------------------------------
# HTML Template
# ---------------------------------------------------------------------------
TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>May Destinations Analysis — Turkey & Egypt</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4"></script>
<style>
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;background:#f0f2f5;color:#2d3436;padding:20px}
.wrap{max-width:1800px;margin:0 auto}
h1{font-size:24px;margin-bottom:4px}
.subtitle{color:#636e72;font-size:14px;margin-bottom:20px}
.filters{background:#fff;border-radius:12px;padding:16px 24px;margin-bottom:20px;display:flex;align-items:center;gap:20px;box-shadow:0 1px 3px rgba(0,0,0,.08)}
.filters label{font-weight:600;font-size:13px;color:#636e72}
.filters select,.filters button{padding:6px 12px;border-radius:6px;border:1px solid #dfe6e9;font-size:13px}
.filters button{background:#6c5ce7;color:#fff;border:none;cursor:pointer;font-weight:600}
.filters button:hover{background:#5b4cdb}
.brand-btn{padding:6px 14px;border-radius:20px;border:1px solid #dfe6e9;background:#fff;cursor:pointer;font-size:13px;font-weight:500}
.brand-btn.active{background:#6c5ce7;color:#fff;border-color:#6c5ce7}
.section{background:#fff;border-radius:12px;padding:24px;margin-bottom:20px;box-shadow:0 1px 3px rgba(0,0,0,.08)}
.section h2{font-size:18px;margin-bottom:4px}
.section .desc{color:#636e72;font-size:13px;margin-bottom:16px}
.chart-row{display:flex;gap:20px;flex-wrap:wrap}
.chart-box{flex:1;min-width:400px}
.chart-box h3{font-size:14px;color:#636e72;margin-bottom:8px;text-align:center}
canvas{width:100%!important}
table{width:100%;border-collapse:collapse;font-size:13px;margin-top:12px}
th,td{padding:8px 12px;text-align:right;border-bottom:1px solid #f0f2f5}
th{background:#f8f9fa;font-weight:600;color:#636e72;font-size:12px;text-transform:uppercase}
td:first-child,th:first-child{text-align:left}
.num-up{color:#00b894;font-weight:600}
.num-down{color:#d63031;font-weight:600}
.loading{text-align:center;padding:40px;color:#636e72;font-size:14px}
.verdict-box{background:#faf5ff;border:2px solid #6c5ce7;border-radius:12px;padding:20px;margin-top:20px}
.verdict-box h3{color:#6c5ce7;margin-bottom:8px}
.tab-row{display:flex;gap:8px;margin-bottom:16px}
.tab-btn{padding:6px 16px;border-radius:20px;border:1px solid #dfe6e9;background:#fff;cursor:pointer;font-size:13px}
.tab-btn.active{background:#e17055;color:#fff;border-color:#e17055}
</style>
</head>
<body>
<div class="wrap">
<h1>May Destinations Analysis — User Displacement</h1>
<p class="subtitle">B2C_Company + Whitelabel brands only. Where did last year's travelers go after the conflict?</p>

<!-- User Displacement Sankey -->
<div class="section">
    <h2>6. User Displacement — Where Did Last Year's Travelers Go After Conflict?</h2>
    <p class="desc">Left side: Top 30 destination countries in 2025 (by unique users, active bookings). Right side: where those same users booked after conflict start (Feb 28, 2026). "No Booking" = users who haven't booked anything yet. Shows displacement and demand redirection patterns.</p>
    <div style="margin:10px 0"><label style="cursor:pointer;font-size:13px;background:#dfe6e9;padding:6px 14px;border-radius:6px;user-select:none"><input type="checkbox" id="hideNoBooking" onchange="renderSankey()" style="margin-right:6px">Hide "No Booking"</label></div>
    <div id="sankey-container" style="position:relative;min-height:400px;display:flex;justify-content:center"></div>
    <div id="sankey-table"></div>
</div>

<!-- Sessions Share Trendline -->
<div class="section">
    <h2>7. Sessions Share by Destination — Weekly Trend (B2C_Company)</h2>
    <p class="desc">Shows what % of total B2C_Company sessions each destination country accounts for, by ISO week from January 2026 to today. Top 20 countries by total sessions. Use this to spot shifts in search demand across destinations after the conflict.</p>
    <div id="sess-share-loading" style="text-align:center;padding:30px;color:#636e72">Loading sessions data...</div>
    <div style="position:relative;height:420px"><canvas id="sessShareChart"></canvas></div>
    <div id="sess-share-table" style="margin-top:16px"></div>
</div>


<script>
const API='/may_analysis/api';
let selectedBrand='all';
let TRENDS=null,BW=null,ADR=null,CR=null,SESS=null,SANKEY=null,PIPE=null,SESS_SHARE=null;
let charts={};

function setBrand(b){
    selectedBrand=b;
    document.querySelectorAll('.brand-btn').forEach(el=>{
        el.classList.toggle('active',el.textContent.toLowerCase().includes(b==='all'?'all':b));
    });
    loadAll();
}

function getMetric(){return document.getElementById('metricSel').value}
function rerender(){renderTrends();renderBW();renderADR();renderCR();renderSessions();renderSankey();renderPipe();buildVerdict()}

function fmtN(v){
    if(v>=1e6)return(v/1e6).toFixed(1)+'M';
    if(v>=1e3)return(v/1e3).toFixed(1)+'K';
    return v.toFixed(0);
}
function fmtC(v){
    if(Math.abs(v)>=1e6)return'$'+(v/1e6).toFixed(1)+'M';
    if(Math.abs(v)>=1e3)return'$'+(v/1e3).toFixed(1)+'K';
    return'$'+v.toFixed(0);
}

function destroyChart(id){if(charts[id]){charts[id].destroy();delete charts[id]}}

// ---- Polling loaders ----
async function loadEndpoint(url, key, setter){
    const u=url+(url.includes('?')?'&':'?')+'brand='+selectedBrand;
    try{
        const r=await fetch(u);
        if(r.status===202){setTimeout(()=>loadEndpoint(url,key,setter),3000);return}
        const d=await r.json();
        setter(d);
    }catch(e){console.error(key,e);setTimeout(()=>loadEndpoint(url,key,setter),5000)}
}

function loadAll(){
    loadEndpoint(API+'/sankey','sankey',d=>{SANKEY=d.rows;renderSankey()});
    loadEndpoint(API+'/sessions_share','sess-share-loading',d=>{SESS_SHARE=d;renderSessionsShare()});
}

// ---- Block 1: Weekly Trends ----
function renderTrends(){
    if(!TRENDS)return;
    const m=getMetric();
    const valKey=m==='bookings'?'active_bookings':m==='commission'?'active_commission':'active_sell';
    ['Turkey','Egypt'].forEach(dest=>{
        const id='trend-'+dest.toLowerCase();
        destroyChart(id);
        const cy=TRENDS.filter(r=>r.year==='cy'&&r.destination===dest).sort((a,b)=>a.week.localeCompare(b.week));
        const ly=TRENDS.filter(r=>r.year==='ly'&&r.destination===dest).sort((a,b)=>a.week.localeCompare(b.week));
        const cyWeeks=cy.map(r=>{const d=new Date(r.week);return'W'+String(Math.ceil(((d-new Date(d.getFullYear(),0,1))/86400000+1)/7)).padStart(2,'0')});
        const lyWeeks=ly.map(r=>{const d=new Date(r.week);return'W'+String(Math.ceil(((d-new Date(d.getFullYear(),0,1))/86400000+1)/7)).padStart(2,'0')});
        const allWeeks=[...new Set([...cyWeeks,...lyWeeks])].sort();
        const cyMap={};cy.forEach((r,i)=>{cyMap[cyWeeks[i]]=r[valKey]});
        const lyMap={};ly.forEach((r,i)=>{lyMap[lyWeeks[i]]=r[valKey]});
        charts[id]=new Chart(document.getElementById(id),{
            type:'bar',
            data:{
                labels:allWeeks,
                datasets:[
                    {label:'2026',data:allWeeks.map(w=>cyMap[w]||0),backgroundColor:'rgba(108,92,231,0.7)'},
                    {label:'2025',data:allWeeks.map(w=>lyMap[w]||0),backgroundColor:'rgba(178,171,210,0.4)'},
                ]
            },
            options:{responsive:true,plugins:{legend:{position:'top'}},scales:{y:{beginAtZero:true}}}
        });
    });
    // Summary table
    const m2=getMetric();
    let html='<table><thead><tr><th>Destination</th><th>Current Year Total</th><th>Last Year Total</th><th>Year over Year %</th><th>Trend</th></tr></thead><tbody>';
    ['Turkey','Egypt'].forEach(dest=>{
        const cyTotal=TRENDS.filter(r=>r.year==='cy'&&r.destination===dest).reduce((a,r)=>a+r[valKey],0);
        const lyTotal=TRENDS.filter(r=>r.year==='ly'&&r.destination===dest).reduce((a,r)=>a+r[valKey],0);
        const yoy=lyTotal>0?((cyTotal-lyTotal)/lyTotal*100).toFixed(1):'N/A';
        const cls=parseFloat(yoy)>0?'num-up':'num-down';
        const fmt=m2==='bookings'?fmtN:fmtC;
        // Trend: last 3 weeks acceleration
        const cyWeeks=TRENDS.filter(r=>r.year==='cy'&&r.destination===dest).sort((a,b)=>a.week.localeCompare(b.week));
        let trend='Stable';
        if(cyWeeks.length>=3){
            const last3=cyWeeks.slice(-3).map(r=>r[valKey]);
            if(last3[2]>last3[1]&&last3[1]>last3[0])trend='Accelerating';
            else if(last3[2]<last3[1]&&last3[1]<last3[0])trend='Decelerating';
        }
        html+=`<tr><td style="font-weight:600">${dest}</td><td>${fmt(cyTotal)}</td><td>${fmt(lyTotal)}</td><td class="${cls}">${yoy}%</td><td>${trend}</td></tr>`;
    });
    html+='</tbody></table>';
    document.getElementById('trend-summary').innerHTML=html;
}

// ---- Block 2: Booking Window ----
function renderBW(){
    if(!BW)return;
    const valKey='bookings';
    ['Turkey','Egypt'].forEach(dest=>{
        const id='bw-'+dest.toLowerCase();
        destroyChart(id);
        const bins=['0-1 days','2-7 days','8-14 days','15-30 days','31-60 days','61-90 days','90+ days'];
        const cy=BW.filter(r=>r.year==='cy'&&r.destination===dest);
        const ly=BW.filter(r=>r.year==='ly'&&r.destination===dest);
        const cyMap={};cy.forEach(r=>{cyMap[r.lead_bin]=(cyMap[r.lead_bin]||0)+r[valKey]});
        const lyMap={};ly.forEach(r=>{lyMap[r.lead_bin]=(lyMap[r.lead_bin]||0)+r[valKey]});
        charts[id]=new Chart(document.getElementById(id),{
            type:'bar',
            data:{
                labels:bins,
                datasets:[
                    {label:'2026',data:bins.map(b=>cyMap[b]||0),backgroundColor:'rgba(108,92,231,0.7)'},
                    {label:'2025',data:bins.map(b=>lyMap[b]||0),backgroundColor:'rgba(178,171,210,0.4)'},
                ]
            },
            options:{responsive:true,plugins:{legend:{position:'top'}},scales:{y:{beginAtZero:true}}}
        });
    });
    // Summary: median lead time
    let html='<table><thead><tr><th>Destination</th><th>Year</th><th>Total May Bookings</th><th>Bookings 30+ days ahead</th><th>Early Booking Share</th></tr></thead><tbody>';
    ['Turkey','Egypt'].forEach(dest=>{
        ['cy','ly'].forEach(yr=>{
            const rows=BW.filter(r=>r.year===yr&&r.destination===dest);
            const total=rows.reduce((a,r)=>a+r.bookings,0);
            const early=rows.filter(r=>['31-60 days','61-90 days','90+ days'].includes(r.lead_bin)).reduce((a,r)=>a+r.bookings,0);
            const share=total>0?(early/total*100).toFixed(1):'0';
            html+=`<tr><td style="font-weight:600">${dest}</td><td>${yr==='cy'?'2026':'2025'}</td><td>${fmtN(total)}</td><td>${fmtN(early)}</td><td>${share}%</td></tr>`;
        });
    });
    html+='</tbody></table>';
    document.getElementById('bw-summary').innerHTML=html;
}

// ---- Block 3: ADR ----
function renderADR(){
    if(!ADR)return;
    ['Turkey','Egypt'].forEach(dest=>{
        const id='adr-'+dest.toLowerCase();
        destroyChart(id);
        const cy=ADR.filter(r=>r.year==='cy'&&r.destination===dest).sort((a,b)=>a.week.localeCompare(b.week));
        const ly=ADR.filter(r=>r.year==='ly'&&r.destination===dest).sort((a,b)=>a.week.localeCompare(b.week));
        const cyWeeks=cy.map(r=>'W'+r.week.slice(5,10));
        const lyWeeks=ly.map(r=>'W'+r.week.slice(5,10));
        const allWeeks=[...new Set([...cyWeeks,...lyWeeks])].sort();
        const cyMap={};cy.forEach((r,i)=>{cyMap[cyWeeks[i]]=r.adr});
        const lyMap={};ly.forEach((r,i)=>{lyMap[lyWeeks[i]]=r.adr});
        charts[id]=new Chart(document.getElementById(id),{
            type:'line',
            data:{
                labels:allWeeks,
                datasets:[
                    {label:'2026 ADR',data:allWeeks.map(w=>cyMap[w]||null),borderColor:'#6c5ce7',tension:0.3,pointRadius:4},
                    {label:'2025 ADR',data:allWeeks.map(w=>lyMap[w]||null),borderColor:'#b2abe2',borderDash:[5,5],tension:0.3,pointRadius:3},
                ]
            },
            options:{responsive:true,plugins:{legend:{position:'top'}},scales:{y:{beginAtZero:false,title:{display:true,text:'USD / night'}}}}
        });
    });
    // Summary
    let html='<table><thead><tr><th>Destination</th><th>Year</th><th>Average ADR</th><th>Average Length of Stay</th></tr></thead><tbody>';
    ['Turkey','Egypt'].forEach(dest=>{
        ['cy','ly'].forEach(yr=>{
            const rows=ADR.filter(r=>r.year===yr&&r.destination===dest);
            const totalSell=rows.reduce((a,r)=>a+r.total_sell,0);
            const totalNights=rows.reduce((a,r)=>a+r.bookings*r.alos,0);
            const avgAdr=totalNights>0?(totalSell/totalNights).toFixed(0):'N/A';
            const avgAlos=rows.length>0?(rows.reduce((a,r)=>a+r.alos,0)/rows.length).toFixed(1):'N/A';
            html+=`<tr><td style="font-weight:600">${dest}</td><td>${yr==='cy'?'2026':'2025'}</td><td>$${avgAdr}</td><td>${avgAlos} nights</td></tr>`;
        });
    });
    html+='</tbody></table>';
    document.getElementById('adr-summary').innerHTML=html;
}

// ---- Block 4: Cancel Rate ----
function renderCR(){
    if(!CR)return;
    ['Turkey','Egypt'].forEach(dest=>{
        const id='cr-'+dest.toLowerCase();
        destroyChart(id);
        const cy=CR.filter(r=>r.year==='cy'&&r.destination===dest).sort((a,b)=>a.week.localeCompare(b.week));
        const ly=CR.filter(r=>r.year==='ly'&&r.destination===dest).sort((a,b)=>a.week.localeCompare(b.week));
        const cyWeeks=cy.map(r=>'W'+r.week.slice(5,10));
        const lyWeeks=ly.map(r=>'W'+r.week.slice(5,10));
        const allWeeks=[...new Set([...cyWeeks,...lyWeeks])].sort();
        const cyMap={};cy.forEach((r,i)=>{cyMap[cyWeeks[i]]=r.cancel_rate});
        const lyMap={};ly.forEach((r,i)=>{lyMap[lyWeeks[i]]=r.cancel_rate});
        charts[id]=new Chart(document.getElementById(id),{
            type:'line',
            data:{
                labels:allWeeks,
                datasets:[
                    {label:'2026',data:allWeeks.map(w=>cyMap[w]||null),borderColor:'#d63031',tension:0.3,pointRadius:4},
                    {label:'2025',data:allWeeks.map(w=>lyMap[w]||null),borderColor:'#fab1a0',borderDash:[5,5],tension:0.3,pointRadius:3},
                ]
            },
            options:{responsive:true,plugins:{legend:{position:'top'}},scales:{y:{beginAtZero:true,title:{display:true,text:'Cancel Rate %'}}}}
        });
    });
    // Summary
    let html='<table><thead><tr><th>Destination</th><th>Year</th><th>Average Cancel Rate</th><th>Last 3 Weeks Cancel Rate</th><th>Trend</th></tr></thead><tbody>';
    ['Turkey','Egypt'].forEach(dest=>{
        ['cy','ly'].forEach(yr=>{
            const rows=CR.filter(r=>r.year===yr&&r.destination===dest).sort((a,b)=>a.week.localeCompare(b.week));
            const avg=rows.length>0?(rows.reduce((a,r)=>a+r.cancel_rate,0)/rows.length).toFixed(1):'N/A';
            const last3=rows.slice(-3);
            const avg3=last3.length>0?(last3.reduce((a,r)=>a+r.cancel_rate,0)/last3.length).toFixed(1):'N/A';
            let trend='Stable';
            if(last3.length>=3){
                if(last3[2].cancel_rate>last3[1].cancel_rate&&last3[1].cancel_rate>last3[0].cancel_rate)trend='Rising';
                else if(last3[2].cancel_rate<last3[1].cancel_rate&&last3[1].cancel_rate<last3[0].cancel_rate)trend='Falling';
            }
            const cls=trend==='Rising'?'num-down':trend==='Falling'?'num-up':'';
            html+=`<tr><td style="font-weight:600">${dest}</td><td>${yr==='cy'?'2026':'2025'}</td><td>${avg}%</td><td>${avg3}%</td><td class="${cls}">${trend}</td></tr>`;
        });
    });
    html+='</tbody></table>';
    document.getElementById('cr-summary').innerHTML=html;
}

// ---- Block 5: Sessions & Conversion ----
function renderSessions(){
    if(!SESS)return;
    // Sessions charts
    ['Turkey','Egypt'].forEach(dest=>{
        const id='sess-'+dest.toLowerCase();
        destroyChart(id);
        const cy=SESS.filter(r=>r.year==='cy'&&r.destination===dest).sort((a,b)=>a.week.localeCompare(b.week));
        const ly=SESS.filter(r=>r.year==='ly'&&r.destination===dest).sort((a,b)=>a.week.localeCompare(b.week));
        const cyWeeks=cy.map(r=>{const d=new Date(r.week);return'W'+String(Math.ceil(((d-new Date(d.getFullYear(),0,1))/86400000+1)/7)).padStart(2,'0')});
        const lyWeeks=ly.map(r=>{const d=new Date(r.week);return'W'+String(Math.ceil(((d-new Date(d.getFullYear(),0,1))/86400000+1)/7)).padStart(2,'0')});
        const allWeeks=[...new Set([...cyWeeks,...lyWeeks])].sort();
        const cyMap={};cy.forEach((r,i)=>{cyMap[cyWeeks[i]]=r.sessions});
        const lyMap={};ly.forEach((r,i)=>{lyMap[lyWeeks[i]]=r.sessions});
        charts[id]=new Chart(document.getElementById(id),{
            type:'bar',
            data:{
                labels:allWeeks,
                datasets:[
                    {label:'2026',data:allWeeks.map(w=>cyMap[w]||0),backgroundColor:'rgba(0,184,148,0.7)'},
                    {label:'2025',data:allWeeks.map(w=>lyMap[w]||0),backgroundColor:'rgba(178,210,171,0.4)'},
                ]
            },
            options:{responsive:true,plugins:{legend:{position:'top'}},scales:{y:{beginAtZero:true}}}
        });
    });
    // Conversion rate charts
    ['Turkey','Egypt'].forEach(dest=>{
        const id='conv-'+dest.toLowerCase();
        destroyChart(id);
        const cy=SESS.filter(r=>r.year==='cy'&&r.destination===dest).sort((a,b)=>a.week.localeCompare(b.week));
        const ly=SESS.filter(r=>r.year==='ly'&&r.destination===dest).sort((a,b)=>a.week.localeCompare(b.week));
        const cyWeeks=cy.map(r=>{const d=new Date(r.week);return'W'+String(Math.ceil(((d-new Date(d.getFullYear(),0,1))/86400000+1)/7)).padStart(2,'0')});
        const lyWeeks=ly.map(r=>{const d=new Date(r.week);return'W'+String(Math.ceil(((d-new Date(d.getFullYear(),0,1))/86400000+1)/7)).padStart(2,'0')});
        const allWeeks=[...new Set([...cyWeeks,...lyWeeks])].sort();
        const cyMap={};cy.forEach((r,i)=>{cyMap[cyWeeks[i]]=r.conversion_rate});
        const lyMap={};ly.forEach((r,i)=>{lyMap[lyWeeks[i]]=r.conversion_rate});
        charts[id]=new Chart(document.getElementById(id),{
            type:'line',
            data:{
                labels:allWeeks,
                datasets:[
                    {label:'2026 Conversion Rate',data:allWeeks.map(w=>cyMap[w]||null),borderColor:'#00b894',tension:0.3,pointRadius:4},
                    {label:'2025 Conversion Rate',data:allWeeks.map(w=>lyMap[w]||null),borderColor:'#b2dbd5',borderDash:[5,5],tension:0.3,pointRadius:3},
                ]
            },
            options:{responsive:true,plugins:{legend:{position:'top'}},scales:{y:{beginAtZero:true,title:{display:true,text:'Conversion Rate %'}}}}
        });
    });
    // Summary table
    let html='<table><thead><tr><th>Destination</th><th>Year</th><th>Total Sessions</th><th>Total Bookings (GBB)</th><th>Conversion Rate</th><th>Session Year over Year %</th></tr></thead><tbody>';
    ['Turkey','Egypt'].forEach(dest=>{
        const cySess=SESS.filter(r=>r.year==='cy'&&r.destination===dest);
        const lySess=SESS.filter(r=>r.year==='ly'&&r.destination===dest);
        const cyTotalS=cySess.reduce((a,r)=>a+r.sessions,0);
        const cyTotalG=cySess.reduce((a,r)=>a+r.gbb,0);
        const lyTotalS=lySess.reduce((a,r)=>a+r.sessions,0);
        const lyTotalG=lySess.reduce((a,r)=>a+r.gbb,0);
        const cyCR=cyTotalS>0?(cyTotalG/cyTotalS*100).toFixed(2):'0';
        const lyCR=lyTotalS>0?(lyTotalG/lyTotalS*100).toFixed(2):'0';
        const sessYoy=lyTotalS>0?((cyTotalS-lyTotalS)/lyTotalS*100).toFixed(1):'N/A';
        const cls1=parseFloat(sessYoy)>0?'num-up':'num-down';
        html+=`<tr><td style="font-weight:600">${dest}</td><td>2026</td><td>${fmtN(cyTotalS)}</td><td>${fmtN(cyTotalG)}</td><td>${cyCR}%</td><td class="${cls1}">${sessYoy}%</td></tr>`;
        html+=`<tr><td style="font-weight:600">${dest}</td><td>2025</td><td>${fmtN(lyTotalS)}</td><td>${fmtN(lyTotalG)}</td><td>${lyCR}%</td><td>\u2014</td></tr>`;
    });
    html+='</tbody></table>';
    document.getElementById('sess-summary').innerHTML=html;
}

// ---- Sankey ----
let _sankeyHighlight=null;
function renderSankey(){
    if(!SANKEY||!SANKEY.length)return;
    const hideNB=document.getElementById('hideNoBooking')&&document.getElementById('hideNoBooking').checked;
    const data=hideNB?SANKEY.filter(r=>r.target!=='No Booking'):SANKEY;
    const container=document.getElementById('sankey-container');
    const cw=Math.min(container.clientWidth||1350, 1350);

    // Aggregate sources & targets
    const srcMap={};
    data.forEach(r=>{srcMap[r.source]=(srcMap[r.source]||0)+r.users});
    const sources=Object.keys(srcMap).sort((a,b)=>srcMap[b]-srcMap[a]);

    const tgtMap={};
    data.forEach(r=>{tgtMap[r.target]=(tgtMap[r.target]||0)+r.users});
    const targets=Object.keys(tgtMap).sort((a,b)=>{
        if(a==='No Booking')return 1;if(b==='No Booking')return -1;
        return tgtMap[b]-tgtMap[a];
    });

    const totalUsers=data.reduce((a,r)=>a+r.users,0);

    // Use sqrt scaling so Russia doesn't dominate
    const srcTotal=sources.reduce((a,s)=>a+Math.sqrt(srcMap[s]),0);
    const tgtTotal=targets.reduce((a,t)=>a+Math.sqrt(tgtMap[t]),0);

    const ROW_MIN=22, GAP=3, BAR=14;
    const LPAD=170, RPAD=210;
    const W=cw;
    const LX=LPAD, RX=W-RPAD;

    // Compute total height based on number of items
    const maxRows=Math.max(sources.length, targets.length);
    const H=Math.max(700, maxRows*(ROW_MIN+GAP)+80);
    const totalH=H-60;

    // Color palette
    const hues=[0,210,120,45,280,170,330,90,25,200,60,300,150,240,15,180,350,75,135,260,105,225,195,315,50,270,345,30,160,250];
    const srcColors={};
    sources.forEach((s,i)=>{srcColors[s]=`hsl(${hues[i%hues.length]},65%,55%)`});
    const tgtColors={};
    targets.forEach((t,i)=>{tgtColors[t]=t==='No Booking'?'#b2bec3':t==='Other Countries'?'#dfe6e9':`hsl(${hues[(i+5)%hues.length]},55%,60%)`});

    // Compute positions with sqrt scaling
    const srcY={};let sy=40;
    sources.forEach(s=>{
        const h=Math.max(ROW_MIN,(Math.sqrt(srcMap[s])/srcTotal)*totalH);
        srcY[s]={y:sy,h};sy+=h+GAP;
    });
    const tgtY={};let ty=40;
    targets.forEach(t=>{
        const h=Math.max(ROW_MIN,(Math.sqrt(tgtMap[t])/tgtTotal)*totalH);
        tgtY[t]={y:ty,h};ty+=h+GAP;
    });
    const svgH=Math.max(H,sy+30,ty+30);

    // Tooltip
    let tooltip=document.getElementById('sankey-tip');
    if(!tooltip){
        tooltip=document.createElement('div');
        tooltip.id='sankey-tip';
        tooltip.style.cssText='position:fixed;padding:8px 12px;background:rgba(0,0,0,.85);color:#fff;border-radius:6px;font-size:12px;pointer-events:none;z-index:9999;display:none;max-width:320px;line-height:1.5';
        document.body.appendChild(tooltip);
    }

    // Build SVG
    let svg=`<svg width="${W}" height="${svgH}" style="font-family:-apple-system,sans-serif;font-size:12px;cursor:default">`;
    svg+='<defs>';
    sources.forEach((s,i)=>{
        svg+=`<linearGradient id="sg${i}" x1="0" x2="1" y1="0" y2="0"><stop offset="0%" stop-color="${srcColors[s]}" stop-opacity="0.55"/><stop offset="100%" stop-color="${srcColors[s]}" stop-opacity="0.12"/></linearGradient>`;
    });
    svg+='</defs>';

    // Links
    const links=[];
    const srcOff={},tgtOff={};
    sources.forEach(s=>{srcOff[s]=0});
    targets.forEach(t=>{tgtOff[t]=0});
    const sortedData=[...data].sort((a,b)=>b.users-a.users);
    sortedData.forEach((r,idx)=>{
        if(!srcY[r.source]||!tgtY[r.target])return;
        const sh=Math.max(1,(r.users/srcMap[r.source])*srcY[r.source].h);
        const th=Math.max(1,(r.users/tgtMap[r.target])*tgtY[r.target].h);
        const sy0=srcY[r.source].y+srcOff[r.source];
        const ty0=tgtY[r.target].y+tgtOff[r.target];
        srcOff[r.source]+=sh;
        tgtOff[r.target]+=th;
        const si=sources.indexOf(r.source);
        const sw=Math.max(1.5,Math.min(sh,th));
        const x1=LX+BAR,x2=RX;
        const mx=(x1+x2)/2;
        svg+=`<path class="sk-link" data-idx="${idx}" data-src="${r.source}" data-tgt="${r.target}" d="M${x1},${sy0+sh/2} C${mx},${sy0+sh/2} ${mx},${ty0+th/2} ${x2},${ty0+th/2}" stroke="url(#sg${si})" stroke-width="${sw}" fill="none" opacity="0.4" style="transition:opacity 0.15s"/>`;
        links.push({idx,source:r.source,target:r.target,users:r.users,commission:r.commission});
    });

    // Source bars + labels
    sources.forEach(s=>{
        const pct=(srcMap[s]/totalUsers*100).toFixed(1);
        svg+=`<rect class="sk-src" data-name="${s}" x="${LX}" y="${srcY[s].y}" width="${BAR}" height="${srcY[s].h}" fill="${srcColors[s]}" rx="4" style="cursor:pointer;transition:opacity 0.15s"/>`;
        svg+=`<text x="${LX-8}" y="${srcY[s].y+srcY[s].h/2}" text-anchor="end" dominant-baseline="middle" font-weight="600" font-size="12" fill="#2d3436" style="cursor:pointer" class="sk-src-lbl" data-name="${s}">${s}</text>`;
        svg+=`<text x="${LX-8}" y="${srcY[s].y+srcY[s].h/2+14}" text-anchor="end" font-size="10" fill="#636e72">${fmtN(srcMap[s])} (${pct}%)</text>`;
    });

    // Target bars + labels
    targets.forEach(t=>{
        const pct=(tgtMap[t]/totalUsers*100).toFixed(1);
        const isNB=t==='No Booking';
        svg+=`<rect class="sk-tgt" data-name="${t}" x="${RX}" y="${tgtY[t].y}" width="${BAR}" height="${tgtY[t].h}" fill="${tgtColors[t]}" rx="3" style="cursor:pointer;transition:opacity 0.15s"${isNB?' stroke="#d63031" stroke-width="1.5" stroke-dasharray="4,2"':''}/>`;
        svg+=`<text x="${RX+BAR+8}" y="${tgtY[t].y+tgtY[t].h/2}" dominant-baseline="middle" font-weight="${isNB?'700':'500'}" font-size="12" fill="${isNB?'#d63031':'#2d3436'}" style="cursor:pointer" class="sk-tgt-lbl" data-name="${t}">${t}</text>`;
        svg+=`<text x="${RX+BAR+8}" y="${tgtY[t].y+tgtY[t].h/2+14}" font-size="10" fill="#636e72">${fmtN(tgtMap[t])} (${pct}%)</text>`;
    });

    // Column headers
    svg+=`<text x="${LX+BAR/2}" y="22" text-anchor="middle" font-size="14" font-weight="700" fill="#636e72">2025 Destination</text>`;
    svg+=`<text x="${RX+BAR/2}" y="22" text-anchor="middle" font-size="14" font-weight="700" fill="#636e72">After Feb 28, 2026</text>`;

    svg+='</svg>';
    container.innerHTML=svg;

    // Interactivity
    const svgEl=container.querySelector('svg');
    const allLinks=svgEl.querySelectorAll('.sk-link');
    const allSrc=svgEl.querySelectorAll('.sk-src,.sk-src-lbl');
    const allTgt=svgEl.querySelectorAll('.sk-tgt,.sk-tgt-lbl');

    function highlight(type,name){
        _sankeyHighlight={type,name};
        allLinks.forEach(p=>{
            const match=(type==='src'&&p.dataset.src===name)||(type==='tgt'&&p.dataset.tgt===name);
            p.style.opacity=match?'0.8':'0.04';
            if(match)p.style.strokeWidth=parseFloat(p.getAttribute('stroke-width'))*1.3+'';
        });
    }
    function unhighlight(){
        _sankeyHighlight=null;
        allLinks.forEach(p=>{p.style.opacity='0.4';p.style.strokeWidth=''});
    }
    function showTip(e,html){
        tooltip.innerHTML=html;
        tooltip.style.display='block';
        tooltip.style.left=(e.clientX+14)+'px';
        tooltip.style.top=(e.clientY-12)+'px';
    }
    function hideTip(){tooltip.style.display='none'}

    allSrc.forEach(el=>{
        el.addEventListener('mouseenter',e=>{
            const name=el.dataset.name;
            highlight('src',name);
            const flows=sortedData.filter(r=>r.source===name).sort((a,b)=>b.users-a.users).slice(0,10);
            let html=`<b>${name}</b> — ${fmtN(srcMap[name])} users<br><br>Top flows after conflict:<br>`;
            flows.forEach(f=>{
                const pct=(f.users/srcMap[name]*100).toFixed(1);
                html+=`→ ${f.target}: ${fmtN(f.users)} (${pct}%)<br>`;
            });
            showTip(e,html);
        });
        el.addEventListener('mouseleave',()=>{unhighlight();hideTip()});
        el.addEventListener('mousemove',e=>{tooltip.style.left=(e.clientX+14)+'px';tooltip.style.top=(e.clientY-12)+'px'});
    });

    allTgt.forEach(el=>{
        el.addEventListener('mouseenter',e=>{
            const name=el.dataset.name;
            highlight('tgt',name);
            const flows=sortedData.filter(r=>r.target===name).sort((a,b)=>b.users-a.users).slice(0,10);
            let html=`<b>${name}</b> — ${fmtN(tgtMap[name])} users<br><br>Came from:<br>`;
            flows.forEach(f=>{
                const pct=(f.users/tgtMap[name]*100).toFixed(1);
                html+=`← ${f.source}: ${fmtN(f.users)} (${pct}%)<br>`;
            });
            showTip(e,html);
        });
        el.addEventListener('mouseleave',()=>{unhighlight();hideTip()});
        el.addEventListener('mousemove',e=>{tooltip.style.left=(e.clientX+14)+'px';tooltip.style.top=(e.clientY-12)+'px'});
    });

    allLinks.forEach(p=>{
        p.addEventListener('mouseenter',e=>{
            const idx=parseInt(p.dataset.idx);
            const r=sortedData[idx];
            if(!r)return;
            allLinks.forEach(pp=>{pp.style.opacity=pp===p?'0.85':'0.04'});
            p.style.strokeWidth=parseFloat(p.getAttribute('stroke-width'))*1.5+'';
            const pct=(r.users/srcMap[r.source]*100).toFixed(1);
            showTip(e,`<b>${r.source} → ${r.target}</b><br>${fmtN(r.users)} users (${pct}% of ${r.source})<br>Commission: ${fmtC(r.commission)}`);
        });
        p.addEventListener('mouseleave',()=>{unhighlight();hideTip()});
        p.addEventListener('mousemove',e=>{tooltip.style.left=(e.clientX+14)+'px';tooltip.style.top=(e.clientY-12)+'px'});
    });

    // Table
    let html='<table><thead><tr><th>2025 Destination</th><th>After Feb 28 Destination</th><th>Users</th><th>Share of Source</th><th>Share of Total</th><th>Commission</th></tr></thead><tbody>';
    const tableData=hideNB?sortedData.filter(r=>r.target!=='No Booking'):sortedData;
    tableData.slice(0,40).forEach(r=>{
        const srcPct=(r.users/srcMap[r.source]*100).toFixed(1);
        const totPct=(r.users/totalUsers*100).toFixed(1);
        const isNB=r.target==='No Booking';
        html+=`<tr style="${isNB?'color:#d63031':''}"><td style="font-weight:600">${r.source}</td><td style="font-weight:${isNB?'700':'400'}">${r.target}</td><td>${fmtN(r.users)}</td><td>${srcPct}%</td><td>${totPct}%</td><td>${fmtC(r.commission)}</td></tr>`;
    });
    html+='</tbody></table>';
    document.getElementById('sankey-table').innerHTML=html;
}

// ---- Sessions Share — Line Chart ----
let sessShareChart=null;
const _ssPalette=[
    '#e6194b','#3cb44b','#4363d8','#f58231','#911eb4',
    '#42d4f4','#f032e6','#bcbd22','#17becf','#469990',
    '#e377c2','#9A6324','#800000','#aaffc3','#808000',
    '#000075','#ff6384','#36a2eb','#ff9f40','#636e72'
];

function renderSessionsShare(){
    if(!SESS_SHARE||!SESS_SHARE.weeks||!SESS_SHARE.weeks.length)return;
    document.getElementById('sess-share-loading').style.display='none';
    const {weeks, countries, series, abs_series}=SESS_SHARE;
    const ctx=document.getElementById('sessShareChart').getContext('2d');
    if(sessShareChart){sessShareChart.destroy();sessShareChart=null}

    const conflictWeek=SESS_SHARE.conflict_week||'2026-W09';

    const datasets=countries.map((c,i)=>({
        label:c,
        data:series[c],
        borderColor:_ssPalette[i%_ssPalette.length],
        backgroundColor:_ssPalette[i%_ssPalette.length]+'18',
        borderWidth:2.5,
        pointRadius:3,
        pointHoverRadius:6,
        pointBackgroundColor:_ssPalette[i%_ssPalette.length],
        tension:0.3,
        fill:false,
    }));

    sessShareChart=new Chart(ctx,{
        type:'line',
        data:{labels:weeks,datasets},
        options:{
            responsive:true,
            maintainAspectRatio:false,
            devicePixelRatio:2,
            interaction:{mode:'nearest',axis:'x',intersect:false},
            plugins:{
                legend:{
                    position:'bottom',
                    labels:{boxWidth:12,font:{size:11},padding:10,usePointStyle:true},
                },
                tooltip:{
                    backgroundColor:'rgba(0,0,0,.88)',
                    titleFont:{size:13,weight:'bold'},
                    bodyFont:{size:12},
                    padding:12,
                    callbacks:{
                        title:function(items){return items[0]?items[0].label:''},
                        label:function(c){
                            const abs=(abs_series[c.dataset.label]||[])[c.dataIndex]||0;
                            const fN=n=>n>=1e3?(n/1e3).toFixed(1)+'K':n;
                            return ' '+c.dataset.label+': '+c.parsed.y.toFixed(2)+'% ('+fN(abs)+' sessions)';
                        }
                    }
                }
            },
            scales:{
                x:{ticks:{font:{size:10}},grid:{color:'#f0f2f5'}},
                y:{beginAtZero:true,title:{display:true,text:'% of Total Sessions',font:{size:12,weight:'bold'}},
                   ticks:{callback:v=>v.toFixed(1)+'%',font:{size:10}},grid:{color:'#f0f2f5'}}
            },
            onHover:function(e,elements){
                // Highlight hovered line, dim others
                const chart=sessShareChart;
                if(!chart)return;
                if(elements.length){
                    const dsIdx=elements[0].datasetIndex;
                    chart.data.datasets.forEach((ds,i)=>{
                        ds.borderWidth=i===dsIdx?4:1;
                        ds.borderColor=_ssPalette[i%_ssPalette.length]+(i===dsIdx?'':'55');
                    });
                }else{
                    chart.data.datasets.forEach((ds,i)=>{
                        ds.borderWidth=2.5;
                        ds.borderColor=_ssPalette[i%_ssPalette.length];
                    });
                }
                chart.update('none');
            }
        },
        plugins:[{
            id:'conflictLine',
            afterDraw(chart){
                const xScale=chart.scales.x;
                const idx=weeks.indexOf(conflictWeek);
                if(idx<0)return;
                const xPos=xScale.getPixelForValue(idx);
                if(xPos>=xScale.left&&xPos<=xScale.right){
                    const ctx2=chart.ctx;
                    ctx2.save();
                    ctx2.beginPath();ctx2.setLineDash([6,3]);ctx2.strokeStyle='#d63031';ctx2.lineWidth=2.5;
                    ctx2.moveTo(xPos,chart.chartArea.top);ctx2.lineTo(xPos,chart.chartArea.bottom);ctx2.stroke();
                    ctx2.setLineDash([]);ctx2.fillStyle='#d63031';ctx2.font='bold 11px sans-serif';ctx2.textAlign='center';
                    ctx2.fillText('Conflict Start (Feb 28)',xPos,chart.chartArea.top-5);
                    ctx2.restore();
                }
            }
        }]
    });
    _ssRenderTable();
}

let _ssSortCol='diff_pp', _ssSortAsc=false;
let _ssExpandedCountry=null;
let _ssYoyCharts={};

function ssSort(el){
    const col=el.dataset.col;
    if(_ssSortCol===col)_ssSortAsc=!_ssSortAsc;
    else{_ssSortCol=col;_ssSortAsc=false}
    _ssExpandedCountry=null;
    _ssRenderTable();
}

function ssToggleExpand(country){
    // Destroy any existing YoY chart
    Object.keys(_ssYoyCharts).forEach(k=>{_ssYoyCharts[k].destroy();delete _ssYoyCharts[k]});
    if(_ssExpandedCountry===country){
        _ssExpandedCountry=null;
    }else{
        _ssExpandedCountry=country;
    }
    _ssRenderTable();
}

function _ssRenderYoyChart(country){
    if(!SESS_SHARE||!SESS_SHARE.ly_series)return;
    const weeks=SESS_SHARE.weeks||[];
    // Use all_cy_series which has data for ALL countries, not just top 20
    const cyData=(SESS_SHARE.all_cy_series&&SESS_SHARE.all_cy_series[country])||SESS_SHARE.series[country]||[];
    const lySeries=SESS_SHARE.ly_series[country]||[];
    const canvasId='yoy-chart-'+country.replace(/[^a-zA-Z0-9]/g,'_');
    const canvas=document.getElementById(canvasId);
    if(!canvas)return;
    if(!cyData.length&&!lySeries.length)return;

    // YoY % change labels
    const yoyPct=weeks.map((w,i)=>{
        const cy=cyData[i]||0;
        const ly=lySeries[i]||0;
        if(ly>0.01)return((cy-ly)/ly*100).toFixed(0);
        if(cy>0.01)return'+inf';
        return '0';
    });

    const conflictWeek=SESS_SHARE.conflict_week||'2026-W09';
    const ci=weeks.indexOf(conflictWeek);

    // Build background colors for CY bars — blue before conflict, darker blue after
    const cyColors=weeks.map((w,i)=>i>=ci?'rgba(108,92,231,0.85)':'rgba(108,92,231,0.55)');
    const lyColors=weeks.map((w,i)=>i>=ci?'rgba(178,171,210,0.65)':'rgba(178,171,210,0.4)');

    const chart=new Chart(canvas.getContext('2d'),{
        type:'bar',
        data:{
            labels:weeks,
            datasets:[
                {label:'2026 Share %',data:cyData,backgroundColor:cyColors,borderRadius:3,barPercentage:0.85,categoryPercentage:0.8},
                {label:'2025 Share %',data:lySeries,backgroundColor:lyColors,borderRadius:3,barPercentage:0.85,categoryPercentage:0.8}
            ]
        },
        options:{
            responsive:true,
            maintainAspectRatio:false,
            devicePixelRatio:2,
            plugins:{
                legend:{position:'top',labels:{font:{size:11},boxWidth:12,padding:8}},
                tooltip:{
                    backgroundColor:'rgba(0,0,0,.88)',
                    titleFont:{size:12,weight:'bold'},
                    bodyFont:{size:11},
                    padding:10,
                    callbacks:{
                        afterBody:function(items){
                            const idx=items[0]?items[0].dataIndex:0;
                            const cy=cyData[idx]||0;
                            const ly=lySeries[idx]||0;
                            const diff=(cy-ly).toFixed(2);
                            const pct=ly>0.01?((cy-ly)/ly*100).toFixed(1):'N/A';
                            return 'YoY Change: '+(diff>0?'+':'')+diff+' pp ('+pct+'%)';
                        }
                    }
                }
            },
            scales:{
                x:{ticks:{font:{size:9},maxRotation:45},grid:{display:false}},
                y:{beginAtZero:true,title:{display:true,text:'Session Share %',font:{size:11}},ticks:{callback:v=>v.toFixed(1)+'%',font:{size:10}},grid:{color:'#f0f2f5'}}
            }
        },
        plugins:[{
            id:'yoyLabels',
            afterDatasetsDraw(chart){
                const ctx2=chart.ctx;
                const meta0=chart.getDatasetMeta(0);
                ctx2.save();
                ctx2.font='bold 9px sans-serif';
                ctx2.textAlign='center';
                meta0.data.forEach((bar,i)=>{
                    const cy=cyData[i]||0;
                    const ly=lySeries[i]||0;
                    if(ly<0.01&&cy<0.01)return;
                    const pct=ly>0.01?((cy-ly)/ly*100).toFixed(0):'new';
                    const sign=parseFloat(pct)>0?'+':'';
                    const color=parseFloat(pct)>5?'#00b894':parseFloat(pct)<-5?'#d63031':'#636e72';
                    ctx2.fillStyle=color;
                    ctx2.fillText(sign+pct+'%',bar.x,bar.y-4);
                });
                ctx2.restore();
            }
        },{
            id:'conflictLine2',
            afterDraw(chart){
                const xScale=chart.scales.x;
                if(ci<0)return;
                const xPos=xScale.getPixelForValue(ci);
                if(xPos>=xScale.left&&xPos<=xScale.right){
                    const ctx2=chart.ctx;
                    ctx2.save();
                    ctx2.beginPath();ctx2.setLineDash([5,3]);ctx2.strokeStyle='#d63031';ctx2.lineWidth=2;
                    ctx2.moveTo(xPos,chart.chartArea.top);ctx2.lineTo(xPos,chart.chartArea.bottom);ctx2.stroke();
                    ctx2.setLineDash([]);
                    ctx2.restore();
                }
            }
        }]
    });
    _ssYoyCharts[country]=chart;
}

function _ssRenderTable(){
    if(!SESS_SHARE||!SESS_SHARE.stats)return;
    const stats=SESS_SHARE.stats;
    if(!stats.length)return;

    // Sort
    const sorted=[...stats].sort((a,b)=>{
        let av=a[_ssSortCol],bv=b[_ssSortCol];
        if(typeof av==='string'){av=av.toLowerCase();bv=bv.toLowerCase()}
        if(av<bv)return _ssSortAsc?-1:1;
        if(av>bv)return _ssSortAsc?1:-1;
        return 0;
    });

    const fmtN=n=>{if(n>=1e6)return(n/1e6).toFixed(1)+'M';if(n>=1e3)return(n/1e3).toFixed(1)+'K';return n.toLocaleString()};
    const arrow=col=>_ssSortCol===col?(_ssSortAsc?' \u2191':' \u2193'):'';

    // Confidence badge colors
    const confColor=c=>{
        if(c>=8)return'background:#00b894;color:#fff';
        if(c>=6)return'background:#00cec9;color:#fff';
        if(c>=4)return'background:#fdcb6e;color:#2d3436';
        if(c>=2)return'background:#e17055;color:#fff';
        return'background:#b2bec3;color:#fff';
    };
    const confLabel=c=>{
        if(c>=8)return'Strong trend';
        if(c>=6)return'Likely trend';
        if(c>=4)return'Possible';
        if(c>=2)return'Weak signal';
        return'Noise';
    };

    let h='<div style="display:flex;justify-content:space-between;align-items:baseline;margin-bottom:8px">';
    h+='<h3 style="font-size:15px;color:#2d3436">Session Share Change — All Destinations (Before vs After Conflict)</h3>';
    h+='<span style="font-size:12px;color:#636e72">Click column headers to sort. Click a row to expand YoY comparison chart.</span></div>';
    h+='<div style="max-height:800px;overflow-y:auto">';
    h+='<table style="font-size:12px" id="ssStatsTable"><thead style="position:sticky;top:0;z-index:2"><tr>';
    const cols=[
        {key:'country',label:'Destination',align:'left'},
        {key:'pre_sess',label:'Sessions Before'},
        {key:'post_sess',label:'Sessions After'},
        {key:'total_sess',label:'Total Sessions'},
        {key:'pre_avg',label:'Share Before %'},
        {key:'post_avg',label:'Share After %'},
        {key:'diff_pp',label:'Change (pp)'},
        {key:'ly_avg',label:'LY Share %'},
        {key:'cy_avg',label:'CY Share %'},
        {key:'pct_change',label:'YoY Change %'},
        {key:'confidence',label:'Confidence (1\u201310)'},
    ];
    cols.forEach(c=>{
        const al=c.align||'right';
        h+='<th style="text-align:'+al+';cursor:pointer;user-select:none;white-space:nowrap;background:#f8f9fa;position:sticky;top:0;z-index:2" onclick="ssSort(this)" data-col="'+c.key+'">'+c.label+arrow(c.key)+'</th>';
    });
    h+='</tr></thead><tbody>';

    sorted.forEach(r=>{
        const diffColor=r.diff_pp>0.3?'#00b894':r.diff_pp<-0.3?'#d63031':'#636e72';
        const pctColor=r.pct_change>5?'#00b894':r.pct_change<-5?'#d63031':'#636e72';
        const pctStr=r.pct_change>0?'+'+r.pct_change+'%':r.pct_change+'%';
        const diffStr=(r.diff_pp>0?'+':'')+r.diff_pp.toFixed(2);
        const dir=r.direction==='up'?'\u25B2':r.direction==='down'?'\u25BC':'\u2014';
        const dirC=r.direction==='up'?'#00b894':r.direction==='down'?'#d63031':'#636e72';
        const isExpanded=_ssExpandedCountry===r.country;
        const expandIcon=isExpanded?'\u25BC':'\u25B6';
        const rowBg=isExpanded?'background:#f0f2ff;':'';

        h+='<tr class="ss-row" style="cursor:pointer;'+rowBg+'" data-country="'+r.country.replace(/"/g,'&quot;')+'">';
        h+='<td style="text-align:left;font-weight:500;white-space:nowrap"><span style="color:#6c5ce7;font-size:10px;margin-right:4px">'+expandIcon+'</span>'+r.country+'</td>';
        h+='<td class="num">'+fmtN(r.pre_sess)+'</td>';
        h+='<td class="num">'+fmtN(r.post_sess)+'</td>';
        h+='<td class="num" style="font-weight:600">'+fmtN(r.total_sess)+'</td>';
        h+='<td class="num">'+r.pre_avg.toFixed(2)+'%</td>';
        h+='<td class="num">'+r.post_avg.toFixed(2)+'%</td>';
        h+='<td class="num" style="color:'+diffColor+';font-weight:700"><span style="color:'+dirC+'">'+dir+'</span> '+diffStr+' pp</td>';
        h+='<td class="num">'+(r.ly_avg||0).toFixed(2)+'%</td>';
        h+='<td class="num">'+(r.cy_avg||0).toFixed(2)+'%</td>';
        h+='<td class="num" style="color:'+pctColor+';font-weight:700">'+pctStr+'</td>';
        h+='<td class="num"><span style="display:inline-block;padding:2px 8px;border-radius:10px;font-size:11px;font-weight:700;'+confColor(r.confidence)+'">'+r.confidence+'/10</span> <span style="font-size:10px;color:#636e72">'+confLabel(r.confidence)+'</span></td>';
        h+='</tr>';

        // Expandable YoY row
        if(isExpanded){
            const canvasId='yoy-chart-'+r.country.replace(/[^a-zA-Z0-9]/g,'_');
            h+='<tr><td colspan="11" style="padding:12px 16px;background:#f8f9ff;border-left:3px solid #6c5ce7">';
            h+='<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px">';
            h+='<span style="font-weight:700;font-size:13px;color:#6c5ce7">'+r.country+' — Year over Year Session Share Comparison</span>';
            h+='<span style="font-size:11px;color:#636e72">2026 vs 2025 by ISO week | YoY % shown above 2026 bars</span>';
            h+='</div>';
            h+='<div style="position:relative;height:260px"><canvas id="'+canvasId+'"></canvas></div>';
            h+='</td></tr>';
        }
    });
    h+='</tbody></table></div>';

    // Methodology note
    h+='<div style="margin-top:10px;padding:10px 14px;background:#f8f9fa;border-radius:8px;font-size:11px;color:#636e72;line-height:1.6">';
    h+='<b>Confidence Score Methodology (1\u201310):</b> Combines 5 factors: ';
    h+='<b>Effect size</b> (how large the change is vs pre-conflict variance, 25%), ';
    h+='<b>Consistency</b> (do all post-conflict weeks move in the same direction, 25%), ';
    h+='<b>T-test significance</b> (Welch t-test comparing pre vs post means, 20%), ';
    h+='<b>Sample size</b> (number of post-conflict weeks, 15%), ';
    h+='<b>Magnitude</b> (absolute size of pp change, 15%). ';
    h+='Score 8-10 = strong trend, 6-7 = likely trend, 4-5 = possible, 1-3 = likely noise/fluctuation.';
    h+='</div>';

    document.getElementById('sess-share-table').innerHTML=h;

    // Attach click handlers via event delegation
    document.querySelectorAll('.ss-row').forEach(tr=>{
        tr.addEventListener('click',function(){ssToggleExpand(this.dataset.country)});
    });

    // Render YoY chart if expanded
    if(_ssExpandedCountry){
        setTimeout(()=>_ssRenderYoyChart(_ssExpandedCountry),50);
    }
}

// ---- Block 7: May Pipeline ----
function renderPipe(){
    if(!PIPE)return;
    const m=getMetric();
    const valKey=m==='bookings'?'active_bookings':m==='commission'?'active_commission':'active_sell';
    ['Turkey','Egypt'].forEach(dest=>{
        const id='pipe-'+dest.toLowerCase();
        destroyChart(id);
        const cy=PIPE.filter(r=>r.year==='cy'&&r.destination===dest).sort((a,b)=>a.day.localeCompare(b.day));
        const ly=PIPE.filter(r=>r.year==='ly'&&r.destination===dest).sort((a,b)=>a.day.localeCompare(b.day));
        charts[id]=new Chart(document.getElementById(id),{
            type:'bar',
            data:{
                labels:cy.map(r=>r.day.slice(5)),
                datasets:[
                    {label:'2026 Active',data:cy.map(r=>r[valKey]),backgroundColor:'rgba(0,184,148,0.7)'},
                    {type:'line',label:'2025 Active',data:ly.map(r=>r[valKey]),borderColor:'#636e72',borderDash:[5,5],pointRadius:0,tension:0.3},
                ]
            },
            options:{responsive:true,plugins:{legend:{position:'top'}},scales:{y:{beginAtZero:true}}}
        });
    });
    // Summary
    let html='<table><thead><tr><th>Destination</th><th>Current Year May Active</th><th>Last Year May Active</th><th>Year over Year %</th></tr></thead><tbody>';
    ['Turkey','Egypt'].forEach(dest=>{
        const cyTotal=PIPE.filter(r=>r.year==='cy'&&r.destination===dest).reduce((a,r)=>a+r[valKey],0);
        const lyTotal=PIPE.filter(r=>r.year==='ly'&&r.destination===dest).reduce((a,r)=>a+r[valKey],0);
        const yoy=lyTotal>0?((cyTotal-lyTotal)/lyTotal*100).toFixed(1):'N/A';
        const cls=parseFloat(yoy)>0?'num-up':'num-down';
        const fmt=m==='bookings'?fmtN:fmtC;
        html+=`<tr><td style="font-weight:600">${dest}</td><td>${fmt(cyTotal)}</td><td>${fmt(lyTotal)}</td><td class="${cls}">${yoy}%</td></tr>`;
    });
    html+='</tbody></table>';
    document.getElementById('pipe-summary').innerHTML=html;
}

// ---- Auto-Verdict ----
function buildVerdict(){
    if(!TRENDS||!BW||!CR||!SESS||!PIPE)return;
    const m=getMetric();
    const valKey=m==='bookings'?'active_bookings':m==='commission'?'active_commission':'active_sell';
    let verdicts=[];
    ['Turkey','Egypt'].forEach(dest=>{
        let signals=[];
        // 1. Trend
        const cyTrend=TRENDS.filter(r=>r.year==='cy'&&r.destination===dest).reduce((a,r)=>a+r[valKey],0);
        const lyTrend=TRENDS.filter(r=>r.year==='ly'&&r.destination===dest).reduce((a,r)=>a+r[valKey],0);
        const trendYoy=lyTrend>0?((cyTrend-lyTrend)/lyTrend*100):0;
        if(trendYoy>10)signals.push({text:'Bookings growing Year over Year ('+trendYoy.toFixed(0)+'%)',positive:true});
        else if(trendYoy<-10)signals.push({text:'Bookings declining Year over Year ('+trendYoy.toFixed(0)+'%)',positive:false});
        else signals.push({text:'Bookings flat Year over Year ('+trendYoy.toFixed(0)+'%)',positive:null});

        // 2. Pipeline
        const cyPipe=PIPE.filter(r=>r.year==='cy'&&r.destination===dest).reduce((a,r)=>a+r[valKey],0);
        const lyPipe=PIPE.filter(r=>r.year==='ly'&&r.destination===dest).reduce((a,r)=>a+r[valKey],0);
        const pipeYoy=lyPipe>0?((cyPipe-lyPipe)/lyPipe*100):0;
        if(pipeYoy>10)signals.push({text:'May pipeline ahead of Last Year ('+pipeYoy.toFixed(0)+'%)',positive:true});
        else if(pipeYoy<-10)signals.push({text:'May pipeline behind Last Year ('+pipeYoy.toFixed(0)+'%)',positive:false});
        else signals.push({text:'May pipeline roughly equal to Last Year',positive:null});

        // 3. Cancel rate
        const crRows=CR.filter(r=>r.year==='cy'&&r.destination===dest).sort((a,b)=>a.week.localeCompare(b.week));
        const crLast3=crRows.slice(-3);
        const avgCR=crLast3.length>0?(crLast3.reduce((a,r)=>a+r.cancel_rate,0)/crLast3.length):0;
        if(avgCR>40)signals.push({text:'Cancel rate elevated ('+avgCR.toFixed(0)+'%) — organic growth may be illusory',positive:false});
        else if(avgCR>25)signals.push({text:'Cancel rate moderate ('+avgCR.toFixed(0)+'%)',positive:null});
        else signals.push({text:'Cancel rate healthy ('+avgCR.toFixed(0)+'%)',positive:true});

        // 4. Booking window
        const bwRows=BW.filter(r=>r.year==='cy'&&r.destination===dest);
        const bwTotal=bwRows.reduce((a,r)=>a+r.bookings,0);
        const bwEarly=bwRows.filter(r=>['31-60 days','61-90 days','90+ days'].includes(r.lead_bin)).reduce((a,r)=>a+r.bookings,0);
        const earlyShare=bwTotal>0?(bwEarly/bwTotal*100):0;
        if(earlyShare>30)signals.push({text:'Early booking share high ('+earlyShare.toFixed(0)+'%) — still time to influence',positive:true});
        else signals.push({text:'Early booking share low ('+earlyShare.toFixed(0)+'%) — booking window may be too short',positive:false});

        // 5. Sessions & Conversion
        const cySess=SESS.filter(r=>r.year==='cy'&&r.destination===dest);
        const lySess=SESS.filter(r=>r.year==='ly'&&r.destination===dest);
        const cyTotalS=cySess.reduce((a,r)=>a+r.sessions,0);
        const lyTotalS=lySess.reduce((a,r)=>a+r.sessions,0);
        const cyTotalG=cySess.reduce((a,r)=>a+r.gbb,0);
        const sessYoy=lyTotalS>0?((cyTotalS-lyTotalS)/lyTotalS*100):0;
        const cyCR=cyTotalS>0?(cyTotalG/cyTotalS*100):0;
        const lyCR2=lyTotalS>0?(lySess.reduce((a,r)=>a+r.gbb,0)/lyTotalS*100):0;
        if(sessYoy>10&&cyCR>=lyCR2)signals.push({text:'Sessions growing ('+sessYoy.toFixed(0)+'%) and conversion stable — real demand',positive:true});
        else if(sessYoy>10&&cyCR<lyCR2*0.8)signals.push({text:'Sessions growing ('+sessYoy.toFixed(0)+'%) but conversion dropping — price/inventory issue',positive:false});
        else if(sessYoy<-10)signals.push({text:'Sessions declining ('+sessYoy.toFixed(0)+'%) — low demand',positive:false});
        else signals.push({text:'Sessions flat ('+sessYoy.toFixed(0)+'%)',positive:null});

        const positiveCount=signals.filter(s=>s.positive===true).length;
        const negativeCount=signals.filter(s=>s.positive===false).length;
        let verdict='NEUTRAL — more data needed';
        let color='#636e72';
        if(positiveCount>=3){verdict='RECOMMENDED — strong signals to push';color='#00b894'}
        else if(positiveCount>=2&&negativeCount<=1){verdict='WORTH TRYING — mixed but leaning positive';color='#e17055'}
        else if(negativeCount>=3){verdict='NOT RECOMMENDED — signals are negative';color='#d63031'}
        else if(negativeCount>=2){verdict='RISKY — several negative signals';color='#d63031'}

        verdicts.push({dest,signals,verdict,color});
    });

    let html='';
    verdicts.forEach(v=>{
        html+=`<div style="margin-bottom:16px"><h4 style="color:${v.color}">${v.dest}: ${v.verdict}</h4><ul style="margin:8px 0 0 20px;font-size:13px">`;
        v.signals.forEach(s=>{
            const icon=s.positive===true?'✅':s.positive===false?'❌':'➡️';
            html+=`<li>${icon} ${s.text}</li>`;
        });
        html+='</ul></div>';
    });
    document.getElementById('verdict-content').innerHTML=html;
    document.getElementById('verdict-section').style.display='block';
}

// Start
loadAll();
</script>
</div><!-- .wrap -->
</body>
</html>
"""
