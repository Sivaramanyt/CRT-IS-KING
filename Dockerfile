FROM python:3.12-slim

WORKDIR /app

# Fonts for clean PNG chart labels in Telegram alerts
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY strategy ./strategy
COPY bot ./bot

ENV PYTHONUNBUFFERED=1
ENV PORT=8000

EXPOSE 8000

CMD ["/usr/local/bin/python3", "-m", "bot.server"]
