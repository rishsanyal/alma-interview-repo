FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    # We never pip-install our own package. Source is bind-mounted at /app in
    # development, and PYTHONPATH resolves it from there — which is what makes
    # uvicorn --reload actually reload.
    PYTHONPATH=/app/src

WORKDIR /app

# Requirements are copied alone, before any source, so editing code does not
# invalidate the dependency layer.
COPY apps/api/requirements.txt apps/api/requirements-dev.txt ./
RUN pip install --upgrade pip && pip install -r requirements-dev.txt

COPY apps/api/ ./

EXPOSE 8000
CMD ["uvicorn", "alma_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
