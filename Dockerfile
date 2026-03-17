# Используем официальный Python образ
FROM python:3.9-slim

# Устанавливаем рабочую директорию
WORKDIR /app

# Копируем requirements
COPY requirements.txt .

# Устанавливаем зависимости
RUN pip install --no-cache-dir -r requirements.txt

# Копируем все файлы проекта
COPY . .

# Явно копируем data директорию с CSV файлами
COPY data/ data/

# Copy plan CSV to separate dir (won't be overridden by K8s volume mount on /app/data)
RUN mkdir -p /app/plan_data && cp data/plan_2026_jan_may_compact.csv /app/plan_data/ 2>/dev/null || true
RUN cp data/plan_weekly_iso_Q1_2026.xlsx /app/plan_data/ 2>/dev/null || true
RUN cp data/plan_monthly_Q1_2026.xlsx /app/plan_data/ 2>/dev/null || true

# Unbuffered stdout so logs appear immediately
ENV PYTHONUNBUFFERED=1

# Открываем порт для Flask (8503 - тот же что был у Streamlit)
EXPOSE 8503

# Команда запуска Flask с gunicorn
CMD ["gunicorn", "--bind", "0.0.0.0:8503", "--workers", "1", "--threads", "4", "--timeout", "600", "--worker-class", "gthread", "app:app"]
