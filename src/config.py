"""
src/config.py

Centralized configuration management for the Vectorly platform.
"""

import os

from dotenv import load_dotenv

from data_models.enums import DeploymentStage
from utils.exceptions import MissingAPIKeyError
from utils.logger import logger

load_dotenv()

# TODO: make a config for each dockerized service specifying which env vars are required
class Config:
    """
    Centralized configuration for environment variables.
    """

    # deployment
    DEPLOYMENT_STAGE: DeploymentStage = os.getenv("DEPLOYMENT_STAGE", DeploymentStage.PRODUCTION)
    VERSION: str = os.getenv("VERSION", "0.0.1")

    # port on which server expect to be reached
    VECTORLY_API_PORT: int = int(os.getenv("VECTORLY_API_PORT", "8080"))

    # API endpoints
    VECTORLY_API_URL: str = os.getenv(
        "VECTORLY_API_URL",
        {
            DeploymentStage.PRODUCTION: "api.vectorly.app",
            DeploymentStage.BETA: "beta-api.vectorly.app", 
            DeploymentStage.SANDBOX: "sandbox-api.vectorly.app",
            DeploymentStage.LOCALHOST: f"localhost:{VECTORLY_API_PORT}",
        }.get(DEPLOYMENT_STAGE, "api.vectorly.app")
    )
    OPENAI_REALTIME_API_URL: str = os.getenv(
        "OPENAI_REALTIME_API_URL",
        "wss://api.openai.com/v1/realtime?model=gpt-4o-realtime-preview"
    )

    # API Keys
    OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY")
    ANTHROPIC_API_KEY: str | None = os.getenv("ANTHROPIC_API_KEY")
    TWILIO_ACCOUNT_SID: str | None = os.getenv("TWILIO_ACCOUNT_SID")
    TWILIO_AUTH_TOKEN: str | None = os.getenv("TWILIO_AUTH_TOKEN")

    # voice stream
    VOICE_STREAM_TTL: int = int(os.getenv("VOICE_STREAM_TTL", "300"))  # token expiry (default 5 minutes)
    VOICE_STREAM_SECRET: str | None = os.getenv("VOICE_STREAM_SECRET")  # internal HMAC key for voice stream tokens

    # Vectorly Microservice APIs
    MICROSERVICE_AI_AGENT_GRAPHS_API_URL: str | None = os.getenv(
        "MICROSERVICE_AI_AGENT_GRAPHS_API_URL",
        "https://uwc4bszuyc.execute-api.us-east-1.amazonaws.com"  # default to prod
    )

    @classmethod
    def validate(cls) -> None:
        """
        Validate required configuration.
        """
        # required vars
        if not cls.OPENAI_API_KEY:
            logger.error("Missing OPENAI_API_KEY in environment")
            raise MissingAPIKeyError("Missing OPENAI_API_KEY in environment")

        # optional vars
        if not cls.MICROSERVICE_AI_AGENT_GRAPHS_API_URL:
            logger.warning("MICROSERVICE_AI_AGENT_GRAPHS_API_URL is not set in environment")

    @classmethod
    def as_dict(cls) -> dict[str, str | None]:
        """
        Return a dictionary of all UPPERCASE class attributes and their values.
        Return:
            dict[str, str | None]: A dictionary of all UPPERCASE class attributes and their values.
        """
        return {
            key: getattr(cls, key)
            for key in dir(cls)
            if key.isupper()
        }


# validate on import
Config.validate()

# export for backward compatibility
OPENAI_API_KEY = Config.OPENAI_API_KEY
