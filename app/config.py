import os

APP_ID = "durable-research-agent"
EXPECTED_MIGRATION = "001_initial"

DATABASE_URL = os.environ.get("DATABASE_URL", "postgres://postgres:postgres@localhost:5432/postgres")
MODEL_DELAY_SECONDS = float(os.environ.get("MODEL_DELAY_SECONDS", "2"))
