import psycopg

from app.config import DATABASE_URL


def connect(timeout=3):
    return psycopg.connect(DATABASE_URL, connect_timeout=timeout, autocommit=True)
