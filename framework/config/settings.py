
import os
from pathlib import Path

import yaml
from dotenv import load_dotenv


# --------------------------------------------------
# Project paths
# --------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parents[2]

CONFIG_FILE = PROJECT_ROOT / "config" / "config.yaml"

ENV_FILE = PROJECT_ROOT / ".env"


# --------------------------------------------------
# Load environment variables
# --------------------------------------------------

load_dotenv(ENV_FILE)

# Optional: a local development database, so running the portal on this
# machine never changes the live one. Read before .env.local, so its
# DATABASE_URL wins.
load_dotenv(PROJECT_ROOT / ".env.development.local")

# Optional: values from `vercel env pull .env.local` (e.g. DATABASE_URL)
# for local development; never overrides .env or real env vars.
load_dotenv(PROJECT_ROOT / ".env.local")


# --------------------------------------------------
# Configuration Manager
# --------------------------------------------------

class Settings:

    def __init__(self):

        self._load_config()

    def _load_config(self):

        if not CONFIG_FILE.exists():
            raise FileNotFoundError(
                f"Configuration file not found: {CONFIG_FILE}"
            )

        with open(CONFIG_FILE, "r", encoding="utf-8") as file:
            config = yaml.safe_load(file) or {}

        self.environment = os.getenv(
            "SF_ENV",
            config.get("execution", {}).get("environment", "qa")
        ).lower()

        salesforce_config = config.get("salesforce", {})

        self.api_version = os.getenv(
            "SF_API_VERSION",
            salesforce_config.get("api_version", "v68.0")
        )

        self.timeout = int(
            salesforce_config.get("timeout", 30)
        )

        # The org's My Domain URL; comes from the org picked in the portal
        # (or SF_LOGIN_URL in .env). No built-in default.
        self.login_url = os.getenv("SF_LOGIN_URL", "").strip()

        self.log_level = config.get(
            "execution", {}
        ).get("log_level", "INFO")

    def get_summary(self):

        return {
            "environment": self.environment,
            "api_version": self.api_version,
            "timeout": self.timeout,
            "login_url": self.login_url,
            "log_level": self.log_level
        }


# --------------------------------------------------
# Shared settings instance
# --------------------------------------------------

settings = Settings()
