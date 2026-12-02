FROM python:3.13.18-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt

COPY main.py .
COPY src/ src/
COPY config/sections.json config/sections.json
COPY deploy/digitalocean_job.py deploy/

RUN mkdir -p /app/logs /app/articles \
    && chown 10001:10001 /app/logs /app/articles

USER 10001:10001
ENTRYPOINT ["python", "main.py"]
