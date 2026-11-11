FROM python:3.13-slim
WORKDIR /srv
COPY api/requirements.txt /srv/requirements.txt
RUN pip install --no-cache-dir -r /srv/requirements.txt \
    && useradd --system --uid 10001 appuser \
    && mkdir -p /srv/data \
    && chown -R appuser:appuser /srv/data
COPY api/ride_hailing /srv/ride_hailing
ENV RIDE_DB_PATH=/srv/data/rides.db PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER appuser
EXPOSE 8000
CMD ["uvicorn", "ride_hailing.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
