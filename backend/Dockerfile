FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir uv==0.8.14
COPY pyproject.toml uv.lock ./
COPY src ./src
RUN uv sync --frozen --no-dev
COPY alembic.ini ./
COPY migrations ./migrations
EXPOSE 8000
CMD [".venv/bin/uvicorn", "vendor_intelligence.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
