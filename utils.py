# -*- coding: utf-8 -*-
"""
Утилиты для расчета метрик и создания визуализаций
ИСПРАВЛЕННАЯ ВЕРСИЯ
"""

import pandas as pd
import numpy as np
import plotly.express as px
import plotly.graph_objects as go


# ============================================================================
# РАСЧЕТ МЕТРИК
# ============================================================================

def calculate_strike_rate(df):
    """
    Strike Rate = (Количество бронирований / Общее количество отелей) * 100
    Показывает какой процент отелей получил бронирования
    """
    if 'booking_count' not in df.columns or 'total_hotels' not in df.columns:
        return df
    
    df = df.copy()
    df['strike_rate'] = (df['booking_count'] / df['total_hotels'] * 100).fillna(0)
    return df


def calculate_conversion_rate(df):
    """
    Conversion Rate = (Бронирования / Показы) * 100
    Показывает эффективность конверсии показов в бронирования
    """
    if 'booking_count' not in df.columns or 'display_count' not in df.columns:
        return df
    
    df = df.copy()
    df['conversion_rate'] = (df['booking_count'] / df['display_count'] * 100).fillna(0)
    return df


def calculate_avg_bookings_per_hotel(df):
    """Средние бронирования на отель"""
    if 'booking_count' not in df.columns or 'total_hotels' not in df.columns:
        return df
    
    df = df.copy()
    df['avg_bookings_per_hotel'] = (df['booking_count'] / df['total_hotels']).fillna(0)
    return df


def calculate_position_effectiveness(df):
    """
    Position Effectiveness = Бронирования / Средняя позиция
    Чем выше значение, тем лучше позиционирование
    """
    if 'booking_count' not in df.columns or 'avg_position' not in df.columns:
        return df
    
    df = df.copy()
    df['position_effectiveness'] = (df['booking_count'] / df['avg_position']).fillna(0)
    return df


def calculate_revenue_per_hotel(df):
    """Выручка на отель"""
    if 'total_original_amount' not in df.columns or 'total_hotels' not in df.columns:
        return df
    
    df = df.copy()
    df['revenue_per_hotel'] = (df['total_original_amount'] / df['total_hotels']).fillna(0)
    return df


def calculate_all_metrics(df):
    """Рассчитать все доступные метрики"""
    df = calculate_strike_rate(df)
    df = calculate_conversion_rate(df)
    df = calculate_avg_bookings_per_hotel(df)
    df = calculate_position_effectiveness(df)
    df = calculate_revenue_per_hotel(df)
    return df


# ============================================================================
# СОЗДАНИЕ БАКЕТОВ
# ============================================================================

def create_position_buckets(df, position_col='avg_position'):
    """Создать бакеты для позиций"""
    if position_col not in df.columns:
        return df
    
    df = df.copy()
    df['position_bucket'] = pd.cut(
        df[position_col],
        bins=[0, 10, 20, 30, 50, 100, 1000],
        labels=['1-10', '11-20', '21-30', '31-50', '51-100', '100+']
    )
    return df


def create_parity_buckets(df, parity_col='b2c_parity_score'):
    """Создать бакеты для parity score"""
    if parity_col not in df.columns:
        return df
    
    df = df.copy()
    df['parity_bucket'] = pd.cut(
        df[parity_col],
        bins=[0, 90, 95, 98, 100, 110],
        labels=['<90%', '90-95%', '95-98%', '98-100%', '>100%']
    )
    return df


def create_price_diff_buckets(df, price_diff_col='yandex_avg_price_diff'):
    """Создать бакеты для price diff"""
    if price_diff_col not in df.columns:
        return df
    
    df = df.copy()
    df['price_diff_bucket'] = pd.cut(
        df[price_diff_col],
        bins=[-1, -0.1, -0.05, 0, 0.05, 0.1, 1],
        labels=['Дешевле >10%', 'Дешевле 5-10%', 'Дешевле <5%', 
                'Равно', 'Дороже <5%', 'Дороже >10%']
    )
    return df


# ============================================================================
# ФОРМАТИРОВАНИЕ
# ============================================================================

def format_number(num, decimals=0):
    """Форматировать число с разделителями"""
    if pd.isna(num):
        return "N/A"
    return f"{num:,.{decimals}f}"


def format_percent(num, decimals=1):
    """Форматировать процент"""
    if pd.isna(num):
        return "N/A"
    return f"{num:.{decimals}f}%"


def format_currency(num, currency='₽', decimals=0):
    """Форматировать валюту"""
    if pd.isna(num):
        return "N/A"
    return f"{num:,.{decimals}f} {currency}"


# ============================================================================
# ВИЗУАЛИЗАЦИИ
# ============================================================================

def create_metric_card(title, value, delta=None, delta_color="normal"):
    """Создать карточку метрики для Streamlit"""
    import streamlit as st
    
    if delta is not None:
        st.metric(title, value, delta=delta, delta_color=delta_color)
    else:
        st.metric(title, value)


def create_correlation_heatmap(df, columns, title="Корреляционная матрица"):
    """Создать тепловую карту корреляций"""
    corr_data = df[columns].corr()
    
    fig = px.imshow(
        corr_data,
        text_auto='.2f',
        aspect='auto',
        title=title,
        color_continuous_scale='RdBu_r',
        labels=dict(color="Корреляция")
    )
    
    fig.update_layout(height=600)
    return fig


def create_trend_chart(df, x_col, y_col, title, x_label, y_label, color=None):
    """Создать график тренда"""
    fig = px.line(
        df,
        x=x_col,
        y=y_col,
        title=title,
        labels={x_col: x_label, y_col: y_label},
        markers=True,
        color=color
    )
    
    fig.update_layout(
        hovermode='x unified',
        height=400
    )
    
    return fig


def create_scatter_with_trendline(df, x_col, y_col, title, size_col=None, color_col=None):
    """Создать scatter plot с линией тренда"""
    fig = px.scatter(
        df,
        x=x_col,
        y=y_col,
        size=size_col,
        color=color_col,
        title=title,
        trendline='ols',
        hover_data=df.columns
    )
    
    fig.update_layout(height=500)
    return fig


def create_bar_chart(df, x_col, y_col, title, orientation='v', color_col=None):
    """Создать bar chart"""
    fig = px.bar(
        df,
        x=x_col if orientation == 'v' else y_col,
        y=y_col if orientation == 'v' else x_col,
        title=title,
        orientation=orientation,
        color=color_col,
        text_auto=True
    )
    
    fig.update_traces(textposition='outside')
    fig.update_layout(height=400, showlegend=False if color_col is None else True)
    
    return fig


# ============================================================================
# АГРЕГАЦИИ
# ============================================================================

def aggregate_by_city(df):
    """Агрегировать данные по городам"""
    if 'city_en' not in df.columns:
        return None
    
    agg_dict = {}
    
    if 'booking_count' in df.columns:
        agg_dict['booking_count'] = 'sum'
    if 'total_hotels' in df.columns:
        agg_dict['total_hotels'] = 'mean'
    if 'display_count' in df.columns:
        agg_dict['display_count'] = 'sum'
    if 'total_original_amount' in df.columns:
        agg_dict['total_original_amount'] = 'sum'
    if 'avg_position' in df.columns:
        agg_dict['avg_position'] = 'mean'
    if 'b2c_parity_score' in df.columns:
        agg_dict['b2c_parity_score'] = 'mean'
    
    return df.groupby('city_en').agg(agg_dict).reset_index()


def aggregate_by_hotel_type(df):
    """Агрегировать данные по типу отеля"""
    if 'kind' not in df.columns:
        return None
    
    agg_dict = {}
    
    if 'booking_count' in df.columns:
        agg_dict['booking_count'] = 'sum'
    if 'total_hotels' in df.columns:
        agg_dict['total_hotels'] = 'mean'
    if 'total_original_amount' in df.columns:
        agg_dict['total_original_amount'] = 'sum'
    if 'rating' in df.columns:
        agg_dict['rating'] = 'mean'
    
    return df.groupby('kind').agg(agg_dict).reset_index()


if __name__ == "__main__":
    # Тестирование функций
    print("✅ Utils модуль успешно импортирован")
    print("Доступные функции:")
    print("  - calculate_strike_rate()")
    print("  - calculate_conversion_rate()")
    print("  - create_position_buckets()")
    print("  - create_correlation_heatmap()")
    print("  - И многие другие...")
