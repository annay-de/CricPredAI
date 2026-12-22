# CricpredAI: the whole site (Lab, Results, Matchups, Model, Auction) on one
# FastAPI server. Built by Hugging Face Spaces (Docker, port 7860); runs
# anywhere Docker runs. Auction rooms are kept in Postgres when the
# DATABASE_URL secret is set (Neon), otherwise in SQLite under /tmp.
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 AUCTION_DATA=/tmp/auction PORT=7860
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd -m -u 1000 user && mkdir -p /tmp/auction && chown user /tmp/auction

WORKDIR /home/user/app
COPY --chown=user requirements-web.txt ./
RUN pip install --no-cache-dir -r requirements-web.txt

COPY --chown=user . .
USER user
EXPOSE 7860
CMD ["sh", "-c", "uvicorn web.server:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips '*'"]
