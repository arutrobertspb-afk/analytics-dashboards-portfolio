# -*- coding: utf-8 -*-
"""
Конфигурация подключений и путей
ИСПОЛЬЗУЕТ ПЕРЕМЕННЫЕ ОКРУЖЕНИЯ для безопасности
"""

import os
from dotenv import load_dotenv

# Загружаем переменные из .env (для локальной разработки)
load_dotenv()

# ============================================================================
# VERTICA DATABASE CONNECTION
# ============================================================================

VERTICA_CONFIG = {
    'host': os.getenv('VERTICA_HOST', 'localhost'),
    'port': int(os.getenv('VERTICA_PORT', 5433)),
    'user': os.getenv('VERTICA_USER', 'your_username'),
    'password': os.getenv('VERTICA_PASSWORD', 'your_password'),
    'database': os.getenv('VERTICA_DATABASE', 'your_database'),
    'read_timeout': 600,
    'unicode_error': 'replace',
    'connection_timeout': 10
}

# ============================================================================
# FILE PATHS
# ============================================================================

DATA_DIR = os.getenv('DATA_DIR', 'data')

CSV_FILES = {
    'supply_demand': os.path.join(DATA_DIR, 'supply_demand.csv')
}

# ============================================================================
# APPLICATION SETTINGS
# ============================================================================

# Streamlit settings
STREAMLIT_PORT = int(os.getenv('STREAMLIT_PORT', 8503))

# Data refresh interval (minutes)
DATA_REFRESH_INTERVAL = int(os.getenv('DATA_REFRESH_INTERVAL', 60))

# Debug mode
DEBUG = os.getenv('DEBUG', 'False').lower() == 'true'

# ============================================================================
# VALIDATION
# ============================================================================

def validate_config():
    """Проверить что все обязательные переменные установлены"""
    required_vars = [
        'VERTICA_HOST',
        'VERTICA_USER', 
        'VERTICA_PASSWORD',
        'VERTICA_DATABASE'
    ]
    
    missing = []
    for var in required_vars:
        if not os.getenv(var):
            missing.append(var)
    
    if missing:
        raise ValueError(
            f"Missing required environment variables: {', '.join(missing)}\n"
            "Please set them in .env file or environment"
        )

if __name__ == "__main__":
    # Тест конфигурации
    print("=" * 80)
    print("CONFIGURATION TEST")
    print("=" * 80)
    
    try:
        validate_config()
        print("✅ All required variables are set")
        print(f"\nVertica Host: {VERTICA_CONFIG['host']}")
        print(f"Vertica Port: {VERTICA_CONFIG['port']}")
        print(f"Vertica User: {VERTICA_CONFIG['user']}")
        print(f"Vertica Database: {VERTICA_CONFIG['database']}")
        print(f"\nData Directory: {DATA_DIR}")
        print(f"Streamlit Port: {STREAMLIT_PORT}")
    except ValueError as e:
        print(f"❌ Configuration error: {e}")
