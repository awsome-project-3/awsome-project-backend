# API 이미지. DB 마이그레이션(alembic upgrade head)도 같은 이미지로 실행
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONUTF8=1

WORKDIR /srv

COPY requirements.txt constraints.txt ./
RUN pip install --no-cache-dir -r requirements.txt -c constraints.txt

COPY alembic.ini ./
COPY migrations ./migrations
COPY content ./content
COPY data/rag/manifest.jsonl ./data/rag/manifest.jsonl
COPY app ./app

# 관리자 권한 없는 사용자로 실행
RUN useradd --uid 10001 --create-home awsome
USER 10001

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
