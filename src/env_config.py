"""
src/env_config.py

Centralized configuration management for the Vectorly platform.
"""

import os
import logging

from dotenv import load_dotenv

load_dotenv()


class EnvConfig:
    """
    Centralized configuration for environment variables.
    """

    # Logging configuration _______________________________________________________________________

    LOG_LEVEL: int = logging.getLevelNamesMapping().get(
        os.getenv("LOG_LEVEL", "DEBUG").upper(),
        logging.DEBUG
    )
    LOG_DATE_FORMAT: str = os.getenv("LOG_DATE_FORMAT", "%Y-%m-%d %H:%M:%S")
    LOG_FORMAT: str = os.getenv("LOG_FORMAT", "[%(asctime)s] %(levelname)s:%(name)s:%(message)s")


    # API server location __________________________________________________________________________

    AI_VOICE_API_PORT: int = int(os.getenv("AI_VOICE_API_PORT", "8080"))
    AI_VOICE_API_HOSTNAME: str = os.getenv("AI_VOICE_API_HOSTNAME", "api.example.com")


    # OpenAI _______________________________________________________________________________________

    OPENAI_API_KEY: str | None = os.getenv("OPENAI_API_KEY")
    OPENAI_REALTIME_API_URL: str = os.getenv(
        "OPENAI_REALTIME_API_URL",
        "wss://api.openai.com/v1/realtime?model=gpt-4o-realtime-preview"
    )
    VOICE_AGENT_SERVER_PORT: int = int(os.getenv("VOICE_AGENT_SERVER_PORT", "8000"))


    # Voice stream ________________________________________________________________________________

    VOICE_STREAM_TTL: int = int(os.getenv("VOICE_STREAM_TTL", "300"))  # token expiry (default 5 minutes)
    VOICE_STREAM_SECRET: str | None = os.getenv("VOICE_STREAM_SECRET")  # internal HMAC key for voice stream tokens


    # Asterisk/ARI ________________________________________________________________________________

    ARI_BASE: str = os.getenv("ARI_BASE", "http://127.0.0.1:8088/ari")  # ARI running on localhost:8088
    ARI_USER: str = os.getenv("ARI_USER", "ariuser")  # ensure this matches value in ari.conf
    ARI_PASS: str = os.getenv("ARI_PASS", "your-password")  # ensure this matches value in ari.conf
    ARI_APP: str = os.getenv("ARI_APP", "voice-agent")
    EXTERNAL_MEDIA_HOST: str = os.getenv("EXTERNAL_MEDIA_HOST", "127.0.0.1")
    ECS_MEDIA_WSS_URL: str = os.getenv(
        "ECS_MEDIA_WSS_URL",
        "wss://voice.client0.internal.vectorly.app/voice/voice"
    )


    # RTP Port Range ______________________________________________________________________________

    RTP_PORT_START: int = int(os.getenv("RTP_PORT_START", "10000"))
    RTP_PORT_END: int = int(os.getenv("RTP_PORT_END", "10299"))


    # RTP / μ-law Audio ___________________________________________________________________________

    RTP_PT_PCMU: int = 0  # RTP payload type for μ-law
    RTP_VERSION: int = 2   # RTP version
    RTP_HEADER_LEN: int = 12  # RTP header length in bytes
    ULAW_SR: int = 8000   # μ-law sample rate (Hz)
    FRAME_SAMPLES: int = 160  # 20 ms @ 8 kHz
    FRAME_BYTES: int = 160    # μ-law = 1 byte/sample


    # Class methods _______________________________________________________________________________

    @classmethod
    def validate(cls) -> None:
        """
        Validate required configuration.
        """
        if cls.OPENAI_API_KEY is None:
            raise ValueError("OPENAI_API_KEY environment variable is required")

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
EnvConfig.validate()
