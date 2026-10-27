FROM python:3.12-slim
WORKDIR /code
COPY pyproject.toml .
RUN pip install --no-cache-dir '.[dev]'
COPY . .
EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && python -m scripts.seed --if-empty && uvicorn app.main:app --host 0.0.0.0 --port 8000 --no-access-log"]
