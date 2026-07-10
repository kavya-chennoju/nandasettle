FROM python:3.13-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src ./src
COPY SKILL.md .

ENV PYTHONPATH=/app/src
ENV ESCROW_DB=/data/escrow.db
EXPOSE 8000

CMD ["sh", "-c", "mkdir -p /data && uvicorn escrow.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
