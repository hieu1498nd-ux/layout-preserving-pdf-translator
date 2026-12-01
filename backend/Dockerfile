FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml ./
COPY app ./app
RUN pip install --no-cache-dir . \
    && useradd --create-home --uid 10001 appuser \
    && mkdir -p /data/uploads /home/appuser/.local/cache /home/appuser/.local/share/argos-translate \
    && chown -R appuser:appuser /app /data/uploads /home/appuser/.local
USER appuser
ENV HOME=/home/appuser
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
