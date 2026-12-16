FROM python:3.12-slim AS base
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY database/queries ./database/queries
FROM base AS integration
RUN pip install --no-cache-dir "httpx==0.28.1"
COPY tests/integration.py tests/concurrency.py ./
USER 10001
CMD ["python", "-u", "integration.py"]

FROM base AS api
USER 10001
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
