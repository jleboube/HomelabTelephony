"""
src/config/voice_config.py

Centralized configuration for OpenClaw voice integration.
"""

import os
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class OpenClawBotConfig:
    """Configuration for a single OpenClaw bot."""
    name: str
    url: str
    token: str
    model: str = "gpt-4"
    system_prompt: Optional[str] = None


@dataclass
class VoiceConfig:
    """
    Centralized configuration for OpenClaw voice integration.
    All settings are loaded from environment variables.
    """

    # OpenAI API (for STT/TTS)
    openai_api_key: str = field(
        default_factory=lambda: os.getenv("OPENAI_API_KEY", "")
    )

    # OpenAI TTS settings
    tts_model: str = field(
        default_factory=lambda: os.getenv("TTS_MODEL", "tts-1")
    )
    tts_voice: str = field(
        default_factory=lambda: os.getenv("TTS_VOICE", "alloy")
    )

    # OpenAI STT settings (Whisper)
    stt_model: str = field(
        default_factory=lambda: os.getenv("STT_MODEL", "whisper-1")
    )

    # OpenClaw Primary Bot
    openclaw_primary_url: str = field(
        default_factory=lambda: os.getenv(
            "OPENCLAW_PRIMARY_URL",
            "https://openclaw-api.yourdomain.com/primary"
        )
    )
    openclaw_primary_token: str = field(
        default_factory=lambda: os.getenv("OPENCLAW_PRIMARY_TOKEN", "")
    )
    openclaw_primary_model: str = field(
        default_factory=lambda: os.getenv("OPENCLAW_PRIMARY_MODEL", "gpt-4")
    )

    # OpenClaw Joeboto Bot
    openclaw_joeboto_url: str = field(
        default_factory=lambda: os.getenv(
            "OPENCLAW_JOEBOTO_URL",
            "https://openclaw-api.yourdomain.com/joeboto"
        )
    )
    openclaw_joeboto_token: str = field(
        default_factory=lambda: os.getenv("OPENCLAW_JOEBOTO_TOKEN", "")
    )
    openclaw_joeboto_model: str = field(
        default_factory=lambda: os.getenv("OPENCLAW_JOEBOTO_MODEL", "gpt-4")
    )

    # Default bot to use for calls
    default_bot: str = field(
        default_factory=lambda: os.getenv("DEFAULT_BOT", "primary")
    )

    # AWS Chime settings
    chime_voice_connector_host: str = field(
        default_factory=lambda: os.getenv("CHIME_VOICE_CONNECTOR_HOST", "")
    )
    chime_phone_number: str = field(
        default_factory=lambda: os.getenv("CHIME_PHONE_NUMBER", "")
    )

    # SIP Domain
    sip_domain: str = field(
        default_factory=lambda: os.getenv("SIP_DOMAIN", "sip.yourdomain.com")
    )

    # Voice Agent Server
    voice_agent_host: str = field(
        default_factory=lambda: os.getenv("VOICE_AGENT_HOST", "0.0.0.0")
    )
    voice_agent_port: int = field(
        default_factory=lambda: int(os.getenv("VOICE_AGENT_PORT", "8000"))
    )

    # Admin API Server
    admin_api_host: str = field(
        default_factory=lambda: os.getenv("ADMIN_API_HOST", "0.0.0.0")
    )
    admin_api_port: int = field(
        default_factory=lambda: int(os.getenv("ADMIN_API_PORT", "4000"))
    )

    # Audio settings
    audio_sample_rate: int = 8000  # ulaw sample rate
    audio_chunk_duration_ms: int = 20  # 20ms chunks
    silence_threshold_db: float = -40.0  # dB threshold for silence detection

    # Call settings
    call_idle_timeout_seconds: int = field(
        default_factory=lambda: int(os.getenv("CALL_IDLE_TIMEOUT", "60"))
    )
    call_max_duration_seconds: int = field(
        default_factory=lambda: int(os.getenv("CALL_MAX_DURATION", "3600"))
    )

    # Greeting message
    default_greeting: str = field(
        default_factory=lambda: os.getenv(
            "DEFAULT_GREETING",
            "Hello! How can I help you today?"
        )
    )

    # STT settings
    stt_buffer_duration_ms: int = field(
        default_factory=lambda: int(os.getenv("STT_BUFFER_DURATION_MS", "3000"))
    )
    stt_silence_duration_ms: int = field(
        default_factory=lambda: int(os.getenv("STT_SILENCE_DURATION_MS", "1200"))
    )

    def get_bot_config(self, bot_name: str) -> OpenClawBotConfig:
        """
        Get configuration for a specific bot.

        Args:
            bot_name: Name of the bot ("primary" or "joeboto")

        Returns:
            OpenClawBotConfig for the specified bot

        Raises:
            ValueError if bot_name is unknown
        """
        if bot_name == "primary":
            return OpenClawBotConfig(
                name="primary",
                url=self.openclaw_primary_url,
                token=self.openclaw_primary_token,
                model=self.openclaw_primary_model,
            )
        elif bot_name == "joeboto":
            return OpenClawBotConfig(
                name="joeboto",
                url=self.openclaw_joeboto_url,
                token=self.openclaw_joeboto_token,
                model=self.openclaw_joeboto_model,
            )
        else:
            raise ValueError(f"Unknown bot: {bot_name}")

    def get_default_bot_config(self) -> OpenClawBotConfig:
        """Get the default bot configuration."""
        return self.get_bot_config(self.default_bot)

    def validate(self) -> list[str]:
        """
        Validate the configuration.

        Returns:
            List of validation error messages (empty if valid)
        """
        errors = []

        if not self.openai_api_key:
            errors.append("OPENAI_API_KEY is required for STT/TTS")

        if self.default_bot == "primary":
            if not self.openclaw_primary_url:
                errors.append("OPENCLAW_PRIMARY_URL is required")
            if not self.openclaw_primary_token:
                errors.append("OPENCLAW_PRIMARY_TOKEN is required")
        elif self.default_bot == "joeboto":
            if not self.openclaw_joeboto_url:
                errors.append("OPENCLAW_JOEBOTO_URL is required")
            if not self.openclaw_joeboto_token:
                errors.append("OPENCLAW_JOEBOTO_TOKEN is required")

        return errors

    def as_dict(self) -> dict:
        """Return configuration as dictionary (excluding sensitive values)."""
        return {
            "tts_model": self.tts_model,
            "tts_voice": self.tts_voice,
            "stt_model": self.stt_model,
            "default_bot": self.default_bot,
            "sip_domain": self.sip_domain,
            "voice_agent_port": self.voice_agent_port,
            "admin_api_port": self.admin_api_port,
            "audio_sample_rate": self.audio_sample_rate,
            "call_idle_timeout_seconds": self.call_idle_timeout_seconds,
            "call_max_duration_seconds": self.call_max_duration_seconds,
            "stt_buffer_duration_ms": self.stt_buffer_duration_ms,
            "stt_silence_duration_ms": self.stt_silence_duration_ms,
            "chime_phone_number": self.chime_phone_number,
            "has_openai_key": bool(self.openai_api_key),
            "has_primary_token": bool(self.openclaw_primary_token),
            "has_joeboto_token": bool(self.openclaw_joeboto_token),
        }


# Global instance for easy import
_config: VoiceConfig | None = None


def get_voice_config() -> VoiceConfig:
    """Get the global VoiceConfig instance."""
    global _config
    if _config is None:
        _config = VoiceConfig()
    return _config
