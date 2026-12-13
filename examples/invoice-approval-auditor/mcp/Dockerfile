FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY infra/ ./infra/
COPY mcp/ ./mcp/
COPY agent/domain/ ./agent/domain/

ENV PYTHONUNBUFFERED=1
EXPOSE 9090
ENTRYPOINT ["python3", "-m", "mcp.server", "--http", "--port", "9090"]
