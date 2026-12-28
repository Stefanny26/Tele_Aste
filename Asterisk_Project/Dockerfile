FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --system --uid 10001 --create-home app

COPY ./ .

USER app
EXPOSE 8000

# HTTP (/usuarios/registrar, /health) y WebSocket (/ws/{room}) en el mismo puerto.
CMD ["python", "-m", "app"]
