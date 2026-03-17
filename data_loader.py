# -*- coding: utf-8 -*-
"""
Модуль загрузки данных из Vertica
УПРОЩЕННАЯ ВЕРСИЯ - только supply_demand_tool
"""

import vertica_python
import pandas as pd
from config import VERTICA_CONFIG, CSV_FILES
import os
from datetime import datetime
import traceback

class DataLoader:
    """Класс для загрузки данных из Vertica"""
    
    def __init__(self):
        self.conn_info = VERTICA_CONFIG
        
    def _execute_query(self, query):
        """Выполнить SQL запрос и вернуть DataFrame"""
        print(f"[{datetime.now()}] Выполняем запрос...")
        print(f"[{datetime.now()}] Подключаемся к Vertica: {self.conn_info.get('host')}:{self.conn_info.get('port')}")
        
        try:
            with vertica_python.connect(**self.conn_info) as connection:
                print(f"[{datetime.now()}] Подключение установлено!")
                cur = connection.cursor()
                cur.execute(query)
                data = cur.fetchall()
                columns = [desc[0] for desc in cur.description]
            
            df = pd.DataFrame(data, columns=columns)
            print(f"[{datetime.now()}] Загружено {len(df):,} строк")
            return df
        except Exception as e:
            print(f"[{datetime.now()}] ❌ ОШИБКА подключения к Vertica: {e}")
            print(f"[{datetime.now()}] Traceback: {traceback.format_exc()}")
            raise
    
    def load_supply_demand(self, save_csv=True):
        """Загрузить данные supply & demand из dbt"""
        print("\n" + "="*80)
        print("ЗАГРУЗКА: Supply & Demand Data (Основной источник)")
        print("="*80)
        
        query = """
            SELECT * 
            FROM analytics_dw.supply_demand_tool
            WHERE booking_date >= CURRENT_DATE - 90
            ORDER BY booking_date DESC
        """
        
        df = self._execute_query(query)
        
        if save_csv and len(df) > 0:
            os.makedirs('data', exist_ok=True)
            df.to_csv(CSV_FILES['supply_demand'], index=False)
            print(f"✅ Сохранено в {CSV_FILES['supply_demand']}")
            # Проверяем что файл создан
            if os.path.exists(CSV_FILES['supply_demand']):
                file_size = os.path.getsize(CSV_FILES['supply_demand']) / 1024 / 1024
                print(f"✅ Файл создан, размер: {file_size:.2f} MB")
            else:
                print(f"❌ Файл НЕ создан!")
        
        return df
    
    def load_all(self):
        """Загрузить все датасеты"""
        print("\n" + "="*80)
        print("ЗАГРУЗКА ДАННЫХ")
        print(f"[{datetime.now()}]")
        print("="*80)

        datasets = {}

        # Supply & Demand
        try:
            datasets['supply_demand'] = self.load_supply_demand()
            print(f"✅ supply_demand загружен: {len(datasets['supply_demand']):,} строк")
        except Exception as e:
            print(f"❌ Ошибка загрузки supply_demand: {e}")
            print(f"❌ Traceback: {traceback.format_exc()}")
            datasets['supply_demand'] = None

        print("\n" + "="*80)
        print("ЗАГРУЗКА ЗАВЕРШЕНА")
        print("="*80)

        return datasets


def load_from_csv():
    """Загрузить данные из сохраненных CSV файлов"""
    datasets = {}

    # Supply & Demand
    filepath = CSV_FILES['supply_demand']
    print(f"[{datetime.now()}] Проверяем файл: {filepath}")

    if os.path.exists(filepath):
        file_size = os.path.getsize(filepath) / 1024 / 1024
        print(f"📂 Загружаем supply_demand из {filepath} ({file_size:.2f} MB)")
        try:
            datasets['supply_demand'] = pd.read_csv(filepath)
            print(f"   ✅ Загружено {len(datasets['supply_demand']):,} строк")
        except Exception as e:
            print(f"   ❌ Ошибка чтения CSV: {e}")
            datasets['supply_demand'] = None
    else:
        print(f"⚠️  Файл {filepath} не найден - нужно загрузить из Vertica")
        datasets['supply_demand'] = None

    return datasets


if __name__ == "__main__":
    # Тестовый запуск
    loader = DataLoader()
    datasets = loader.load_all()
    
    print("\n" + "="*80)
    print("СТАТИСТИКА ЗАГРУЖЕННЫХ ДАННЫХ")
    print("="*80)
    
    for name, df in datasets.items():
        if df is not None:
            print(f"\n{name}:")
            print(f"  Строк: {len(df):,}")
            print(f"  Колонок: {len(df.columns)}")
            print(f"  Размер: {df.memory_usage(deep=True).sum() / 1024 / 1024:.2f} MB")
