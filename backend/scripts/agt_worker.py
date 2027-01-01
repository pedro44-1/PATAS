"""Submit pending fiscal documents to AGT and poll their validation status.

Usage: python -m scripts.agt_worker [--once] [--interval SECONDS]
"""
import argparse
import logging
import time
from uuid import uuid4

import redis

from src.core.config import settings
from src.core.database import SessionLocal
from src.services.agt.submission import run_cycle

LOCK_KEY = "patas:agt-worker:lock"
IDLE_SLEEP_SECONDS = 3600
logger = logging.getLogger("patas.agt_worker")


def run_once() -> dict | None:
    token = str(uuid4())
    client = redis.Redis.from_url(settings.REDIS_URL)
    lock_ttl = max(60, settings.AGT_POLL_INTERVAL_SECONDS * 4)
    try:
        acquired = client.set(LOCK_KEY, token, nx=True, ex=lock_ttl)
    except redis.RedisError as exc:
        logger.error("Redis unavailable; skipping AGT cycle: %s", exc)
        return None
    if not acquired:
        logger.info("AGT worker already running elsewhere; skipping")
        return None
    db = SessionLocal()
    try:
        result = run_cycle(db)
        logger.info("AGT cycle %s", result)
        return result
    except Exception:
        db.rollback()
        logger.exception("AGT cycle failed")
        return None
    finally:
        db.close()
        try:
            if client.get(LOCK_KEY) == token.encode():
                client.delete(LOCK_KEY)
        except redis.RedisError:
            logger.warning("Could not release AGT worker lock")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--interval", type=int, default=settings.AGT_POLL_INTERVAL_SECONDS)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    if args.once:
        run_once()
        return
    if not settings.AGT_WORKER_ENABLED:
        logger.info("AGT_WORKER_ENABLED is false; idling")
        while True:
            time.sleep(IDLE_SLEEP_SECONDS)
    while True:
        run_once()
        time.sleep(max(1, args.interval))


if __name__ == "__main__":
    main()
