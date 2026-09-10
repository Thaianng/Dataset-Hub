FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN python -m pip install --no-cache-dir --requirement requirements.txt

COPY cvat/cvat/apps/dataset_hub/storage_api /app/storage_api

CMD ["uvicorn", "storage_api.app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
