"""
src/servers/openclaw_voice_agent.py

Voice agent server that bridges Asterisk phone calls to OpenClaw bots.
Uses OpenAI Whisper for STT and OpenAI TTS for text-to-speech.

Audio pipeline:
    Caller audio (ulaw) -> STT (Whisper) -> Text -> OpenClaw -> Text -> TTS -> ulaw -> Caller
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional

import httpx
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from config.voice_config import VoiceConfig, OpenClawBotConfig, get_voice_config
from utils.logger import get_logger


# Constants
logger = get_logger(__name__)

# Audio constants for ulaw
ULAW_SAMPLE_RATE = 8000
ULAW_BYTES_PER_SAMPLE = 1
FRAME_DURATION_MS = 20
FRAME_SAMPLES = ULAW_SAMPLE_RATE * FRAME_DURATION_MS // 1000  # 160 samples

# In-memory call tracking
active_calls: dict[str, CallSession] = {}
call_history: list[dict] = []


# FastAPI App
app = FastAPI(
    title="OpenClaw Voice Agent",
    version="1.0.0",
    docs_url="/docs",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Data models

@dataclass
class TranscriptEntry:
    """A single transcript entry."""
    role: str  # "user" or "assistant"
    text: str
    timestamp: datetime = field(default_factory=datetime.utcnow)

    def to_dict(self) -> dict:
        return {
            "role": self.role,
            "text": self.text,
            "timestamp": self.timestamp.isoformat(),
        }


@dataclass
class CallSession:
    """Holds state for a single call session."""
    call_id: str
    stream_sid: Optional[str] = None
    caller_number: Optional[str] = None
    callee_number: Optional[str] = None
    bot_name: str = "primary"

    # State
    is_greeting_done: bool = False
    is_call_done: bool = False
    is_processing: bool = False

    # Audio buffers
    audio_buffer: bytes = b""
    last_audio_time: float = field(default_factory=time.time)

    # Timing
    start_time: datetime = field(default_factory=datetime.utcnow)
    last_activity_time: float = field(default_factory=time.time)

    # Conversation
    transcript: list[TranscriptEntry] = field(default_factory=list)
    conversation_history: list[dict] = field(default_factory=list)

    def add_transcript(self, role: str, text: str) -> None:
        """Add entry to transcript."""
        self.transcript.append(TranscriptEntry(role=role, text=text))

    def get_duration_seconds(self) -> float:
        """Get call duration in seconds."""
        return (datetime.utcnow() - self.start_time).total_seconds()

    def to_dict(self) -> dict:
        """Convert to dictionary for API responses."""
        return {
            "call_id": self.call_id,
            "stream_sid": self.stream_sid,
            "caller_number": self.caller_number,
            "callee_number": self.callee_number,
            "bot_name": self.bot_name,
            "is_active": not self.is_call_done,
            "duration_seconds": self.get_duration_seconds(),
            "transcript": [t.to_dict() for t in self.transcript],
            "start_time": self.start_time.isoformat(),
        }


class OutboundCallRequest(BaseModel):
    """Request to initiate an outbound call."""
    to_number: str
    from_number: Optional[str] = None
    bot_name: str = "primary"
    greeting: Optional[str] = None


# OpenClaw Client

class OpenClawClient:
    """Client for calling OpenClaw chat completions API."""

    def __init__(self, config: OpenClawBotConfig):
        self.config = config
        self.base_url = config.url.rstrip("/")

    async def chat(
        self,
        messages: list[dict],
        system_prompt: Optional[str] = None,
    ) -> str:
        """
        Send messages to OpenClaw and get response.

        Args:
            messages: List of message dicts with 'role' and 'content'
            system_prompt: Optional system prompt to prepend

        Returns:
            Assistant's response text
        """
        # Build messages with optional system prompt
        all_messages = []
        if system_prompt:
            all_messages.append({"role": "system", "content": system_prompt})
        all_messages.extend(messages)

        payload = {
            "model": self.config.model,
            "messages": all_messages,
            "max_tokens": 500,  # Keep responses concise for voice
            "temperature": 0.7,
        }

        headers = {
            "Authorization": f"Bearer {self.config.token}",
            "Content-Type": "application/json",
        }

        url = f"{self.base_url}/v1/chat/completions"

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(url, json=payload, headers=headers)
            response.raise_for_status()
            data = response.json()

        # Extract response text
        choices = data.get("choices", [])
        if not choices:
            return "I'm sorry, I didn't get a response."

        return choices[0].get("message", {}).get("content", "")


# STT Processor (OpenAI Whisper)

class STTProcessor:
    """Speech-to-text using OpenAI Whisper API."""

    def __init__(self, api_key: str, model: str = "whisper-1"):
        self.api_key = api_key
        self.model = model
        self.url = "https://api.openai.com/v1/audio/transcriptions"

    async def transcribe(self, audio_data: bytes) -> str:
        """
        Transcribe ulaw audio to text.

        Args:
            audio_data: Raw ulaw audio bytes

        Returns:
            Transcribed text
        """
        if len(audio_data) < 1600:  # Less than 200ms of audio
            return ""

        # Convert ulaw to WAV format for Whisper
        wav_data = self._ulaw_to_wav(audio_data)

        headers = {
            "Authorization": f"Bearer {self.api_key}",
        }

        files = {
            "file": ("audio.wav", io.BytesIO(wav_data), "audio/wav"),
            "model": (None, self.model),
            "language": (None, "en"),
        }

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                self.url,
                headers=headers,
                files=files,
            )
            response.raise_for_status()
            data = response.json()

        return data.get("text", "").strip()

    def _ulaw_to_wav(self, ulaw_data: bytes) -> bytes:
        """Convert ulaw audio to WAV format."""
        import struct

        # ulaw to linear PCM conversion table
        def ulaw_to_linear(u_val: int) -> int:
            u_val = ~u_val
            sign = u_val & 0x80
            exponent = (u_val >> 4) & 0x07
            mantissa = u_val & 0x0F
            sample = ((mantissa << 3) + 0x84) << exponent
            sample -= 0x84
            return -sample if sign else sample

        # Convert ulaw bytes to linear PCM
        pcm_samples = []
        for byte in ulaw_data:
            pcm_samples.append(ulaw_to_linear(byte))

        # Create WAV file in memory
        wav_buffer = io.BytesIO()

        # WAV header
        num_samples = len(pcm_samples)
        data_size = num_samples * 2  # 16-bit samples
        file_size = 36 + data_size

        # RIFF header
        wav_buffer.write(b"RIFF")
        wav_buffer.write(struct.pack("<I", file_size))
        wav_buffer.write(b"WAVE")

        # fmt chunk
        wav_buffer.write(b"fmt ")
        wav_buffer.write(struct.pack("<I", 16))  # chunk size
        wav_buffer.write(struct.pack("<H", 1))   # PCM format
        wav_buffer.write(struct.pack("<H", 1))   # mono
        wav_buffer.write(struct.pack("<I", ULAW_SAMPLE_RATE))  # sample rate
        wav_buffer.write(struct.pack("<I", ULAW_SAMPLE_RATE * 2))  # byte rate
        wav_buffer.write(struct.pack("<H", 2))   # block align
        wav_buffer.write(struct.pack("<H", 16))  # bits per sample

        # data chunk
        wav_buffer.write(b"data")
        wav_buffer.write(struct.pack("<I", data_size))
        for sample in pcm_samples:
            wav_buffer.write(struct.pack("<h", max(-32768, min(32767, sample))))

        return wav_buffer.getvalue()


# TTS Processor (OpenAI TTS)

class TTSProcessor:
    """Text-to-speech using OpenAI TTS API."""

    def __init__(
        self,
        api_key: str,
        model: str = "tts-1",
        voice: str = "alloy",
    ):
        self.api_key = api_key
        self.model = model
        self.voice = voice
        self.url = "https://api.openai.com/v1/audio/speech"

    async def synthesize(self, text: str) -> bytes:
        """
        Synthesize text to ulaw audio.

        Args:
            text: Text to synthesize

        Returns:
            ulaw audio bytes
        """
        if not text.strip():
            return b""

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        payload = {
            "model": self.model,
            "input": text,
            "voice": self.voice,
            "response_format": "pcm",  # Get raw PCM
            "speed": 1.0,
        }

        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.post(
                self.url,
                headers=headers,
                json=payload,
            )
            response.raise_for_status()
            pcm_data = response.content

        # Convert PCM to ulaw
        return self._pcm_to_ulaw(pcm_data)

    def _pcm_to_ulaw(self, pcm_data: bytes) -> bytes:
        """
        Convert PCM audio (24kHz, 16-bit) to ulaw (8kHz).
        OpenAI TTS returns 24kHz 16-bit mono PCM.
        """
        import struct

        # Linear to ulaw conversion
        def linear_to_ulaw(sample: int) -> int:
            BIAS = 0x84
            CLIP = 32635

            sign = 0
            if sample < 0:
                sign = 0x80
                sample = -sample

            if sample > CLIP:
                sample = CLIP

            sample += BIAS

            # Find exponent and mantissa
            exponent = 7
            exp_mask = 0x4000
            while exponent > 0:
                if sample & exp_mask:
                    break
                exponent -= 1
                exp_mask >>= 1

            mantissa = (sample >> (exponent + 3)) & 0x0F
            ulaw_byte = ~(sign | (exponent << 4) | mantissa) & 0xFF

            return ulaw_byte

        # Parse 16-bit PCM samples (24kHz from OpenAI)
        pcm_samples = []
        for i in range(0, len(pcm_data) - 1, 2):
            sample = struct.unpack("<h", pcm_data[i:i+2])[0]
            pcm_samples.append(sample)

        # Resample from 24kHz to 8kHz (simple decimation by 3)
        resampled = pcm_samples[::3]

        # Convert to ulaw
        ulaw_bytes = bytes(linear_to_ulaw(s) for s in resampled)

        return ulaw_bytes


# Audio buffer manager

class AudioBufferManager:
    """Manages audio buffering for VAD-like behavior."""

    def __init__(
        self,
        buffer_duration_ms: int = 3000,
        silence_duration_ms: int = 700,
    ):
        self.buffer_duration_ms = buffer_duration_ms
        self.silence_duration_ms = silence_duration_ms
        self.buffer: bytes = b""
        self.last_audio_time: float = time.time()
        self.silence_start: Optional[float] = None

    def add_audio(self, audio_data: bytes) -> None:
        """Add audio data to buffer."""
        self.buffer += audio_data

        # Check for silence (very simple energy detection)
        if self._is_silent(audio_data):
            if self.silence_start is None:
                self.silence_start = time.time()
        else:
            self.silence_start = None
            self.last_audio_time = time.time()

        # Limit buffer size (keep last N seconds)
        max_bytes = (self.buffer_duration_ms * ULAW_SAMPLE_RATE // 1000)
        if len(self.buffer) > max_bytes:
            self.buffer = self.buffer[-max_bytes:]

    def _is_silent(self, audio_data: bytes, threshold: int = 20) -> bool:
        """Check if audio chunk is silent based on amplitude.

        In μ-law encoding:
        - Lower 7 bits represent amplitude (0x7F mask)
        - Amplitude 127 (0x7F) = silence, amplitude 0 = maximum volume
        - Bit 7 is the sign bit (doesn't affect amplitude)

        So deviation from silence = 127 - (byte & 0x7F)

        Higher threshold = more tolerant of background noise (less false silence detection).
        """
        if not audio_data:
            return True
        # In μ-law, strip sign bit and measure distance from silence (127)
        deviations = [127 - (b & 0x7F) for b in audio_data]
        avg_deviation = sum(deviations) / len(deviations)
        return avg_deviation < threshold

    def should_process(self) -> bool:
        """Check if we should process the buffer (silence detected after speech)."""
        if not self.buffer:
            return False

        # Check if we have enough silence after speech
        if self.silence_start is not None:
            silence_duration = (time.time() - self.silence_start) * 1000
            if silence_duration >= self.silence_duration_ms and len(self.buffer) > 1600:
                return True

        return False

    def get_and_clear(self) -> bytes:
        """Get buffer contents and clear."""
        data = self.buffer
        self.buffer = b""
        self.silence_start = None
        return data


# Main call handler

async def process_call_turn(
    session: CallSession,
    openclaw_client: OpenClawClient,
    stt: STTProcessor,
    tts: TTSProcessor,
    audio_data: bytes,
) -> bytes:
    """
    Process a turn in the conversation.

    Args:
        session: Call session state
        openclaw_client: OpenClaw API client
        stt: Speech-to-text processor
        tts: Text-to-speech processor
        audio_data: Caller's audio

    Returns:
        Response audio (ulaw)
    """
    session.is_processing = True

    try:
        # 1. Transcribe caller audio
        logger.info(f"[{session.call_id}] Transcribing {len(audio_data)} bytes of audio")
        user_text = await stt.transcribe(audio_data)

        if not user_text.strip():
            logger.info(f"[{session.call_id}] Empty transcription, skipping")
            return b""

        logger.info(f"[{session.call_id}] User: {user_text}")
        session.add_transcript("user", user_text)

        # 2. Add to conversation history
        session.conversation_history.append({
            "role": "user",
            "content": user_text,
        })

        # 3. Get response from OpenClaw
        logger.info(f"[{session.call_id}] Calling OpenClaw...")
        assistant_text = await openclaw_client.chat(session.conversation_history)

        logger.info(f"[{session.call_id}] Assistant: {assistant_text}")
        session.add_transcript("assistant", assistant_text)

        # 4. Add to conversation history
        session.conversation_history.append({
            "role": "assistant",
            "content": assistant_text,
        })

        # 5. Check for call end signals
        end_phrases = ["goodbye", "bye", "have a nice day", "take care"]
        if any(phrase in assistant_text.lower() for phrase in end_phrases):
            session.is_call_done = True

        # 6. Synthesize response
        logger.info(f"[{session.call_id}] Synthesizing response...")
        response_audio = await tts.synthesize(assistant_text)
        logger.info(f"[{session.call_id}] Generated {len(response_audio)} bytes of audio")

        session.last_activity_time = time.time()

        return response_audio

    except Exception as e:
        logger.error(f"[{session.call_id}] Error processing turn: {e}", exc_info=True)
        # Return a fallback response
        try:
            return await tts.synthesize("I'm sorry, I had trouble understanding. Could you repeat that?")
        except Exception:
            return b""
    finally:
        session.is_processing = False


async def send_greeting(
    session: CallSession,
    tts: TTSProcessor,
    ws: WebSocket,
    greeting_text: str,
) -> None:
    """Send initial greeting audio."""
    logger.info(f"[{session.call_id}] Sending greeting: {greeting_text}")

    session.add_transcript("assistant", greeting_text)
    session.conversation_history.append({
        "role": "assistant",
        "content": greeting_text,
    })

    # Synthesize greeting
    greeting_audio = await tts.synthesize(greeting_text)

    if greeting_audio:
        # Send audio in chunks
        await send_audio_to_asterisk(ws, session.stream_sid, greeting_audio)

    session.is_greeting_done = True
    session.last_activity_time = time.time()


async def send_audio_to_asterisk(
    ws: WebSocket,
    stream_sid: str,
    audio_data: bytes,
) -> None:
    """Send audio to Asterisk via WebSocket."""
    # Send in 20ms chunks (160 bytes for ulaw at 8kHz)
    chunk_size = FRAME_SAMPLES

    for i in range(0, len(audio_data), chunk_size):
        chunk = audio_data[i:i + chunk_size]

        # Pad if needed
        if len(chunk) < chunk_size:
            chunk = chunk + bytes([0xFF] * (chunk_size - len(chunk)))

        # Encode as base64
        payload = base64.b64encode(chunk).decode("ascii")

        await ws.send_json({
            "event": "media",
            "streamSid": stream_sid,
            "media": {"payload": payload},
        })

        # Pace the sending (20ms per chunk)
        await asyncio.sleep(0.02)


async def monitor_call(
    session: CallSession,
    ws: WebSocket,
    config: VoiceConfig,
) -> None:
    """Monitor call for idle timeout and max duration."""
    try:
        while not session.is_call_done:
            await asyncio.sleep(1.0)

            # Check idle timeout
            idle_time = time.time() - session.last_activity_time
            if idle_time > config.call_idle_timeout_seconds:
                logger.info(f"[{session.call_id}] Call idle timeout after {idle_time:.1f}s")
                session.is_call_done = True
                break

            # Check max duration
            if session.get_duration_seconds() > config.call_max_duration_seconds:
                logger.info(f"[{session.call_id}] Call max duration reached")
                session.is_call_done = True
                break

    except asyncio.CancelledError:
        pass


# HTTP Endpoints

@app.get("/")
async def root() -> dict:
    """Root endpoint."""
    return {
        "service": "OpenClaw Voice Agent",
        "status": "running",
        "active_calls": len(active_calls),
    }


@app.get("/health")
async def health() -> JSONResponse:
    """Health check endpoint."""
    config = get_voice_config()
    errors = config.validate()

    return JSONResponse({
        "status": "ok" if not errors else "degraded",
        "active_calls": len(active_calls),
        "config_errors": errors,
    })


@app.get("/calls")
async def list_calls() -> dict:
    """List active calls."""
    return {
        "active_calls": len(active_calls),
        "calls": [session.to_dict() for session in active_calls.values()],
    }


@app.get("/calls/history")
async def get_call_history(limit: int = 50) -> dict:
    """Get call history."""
    return {
        "total": len(call_history),
        "calls": call_history[-limit:],
    }


@app.get("/calls/{call_id}")
async def get_call(call_id: str) -> dict:
    """Get call details."""
    session = active_calls.get(call_id)
    if session:
        return session.to_dict()

    # Check history
    for call in call_history:
        if call.get("call_id") == call_id:
            return call

    raise HTTPException(status_code=404, detail="Call not found")


@app.post("/calls/{call_id}/hangup")
async def hangup_call(call_id: str) -> dict:
    """Request call hangup."""
    session = active_calls.get(call_id)
    if not session:
        raise HTTPException(status_code=404, detail="Call not found")

    session.is_call_done = True
    return {"status": "ok", "message": "Hangup requested"}


# WebSocket Endpoint

@app.websocket("/call")
async def handle_call(ws: WebSocket):
    """
    Main WebSocket endpoint for handling calls from Asterisk shim.

    Protocol (Twilio Media Streams compatible):
    - start: {"event": "start", "start": {"streamSid": "...", "callSid": "...", ...}}
    - media: {"event": "media", "media": {"timestamp": ..., "payload": "..."}}
    - stop: {"event": "stop", ...}
    """
    config = get_voice_config()

    # Validate config
    errors = config.validate()
    if errors:
        logger.error(f"Configuration errors: {errors}")
        await ws.close(code=1008, reason="Server configuration error")
        return

    await ws.accept()

    session: Optional[CallSession] = None
    openclaw_client: Optional[OpenClawClient] = None
    stt: Optional[STTProcessor] = None
    tts: Optional[TTSProcessor] = None
    audio_buffer: Optional[AudioBufferManager] = None
    monitor_task: Optional[asyncio.Task] = None

    try:
        # Wait for start event
        logger.info("New WebSocket connection, waiting for start event...")

        async for raw_message in ws.iter_text():
            event = json.loads(raw_message)
            event_type = event.get("event")

            if event_type == "start":
                start_data = event.get("start", {})

                # Create session
                call_id = start_data.get("callSid", str(uuid.uuid4()))
                session = CallSession(
                    call_id=call_id,
                    stream_sid=start_data.get("streamSid"),
                    caller_number=start_data.get("customParameters", {}).get("From"),
                    callee_number=start_data.get("customParameters", {}).get("To"),
                    bot_name=start_data.get("customParameters", {}).get("bot", config.default_bot),
                )

                active_calls[call_id] = session
                logger.info(f"[{call_id}] Call started from {session.caller_number}")

                # Initialize processors
                bot_config = config.get_bot_config(session.bot_name)
                openclaw_client = OpenClawClient(bot_config)
                stt = STTProcessor(config.openai_api_key, config.stt_model)
                tts = TTSProcessor(config.openai_api_key, config.tts_model, config.tts_voice)
                audio_buffer = AudioBufferManager(
                    buffer_duration_ms=config.stt_buffer_duration_ms,
                    silence_duration_ms=config.stt_silence_duration_ms,
                )

                # Start monitoring
                monitor_task = asyncio.create_task(monitor_call(session, ws, config))

                # Send greeting
                greeting = start_data.get("customParameters", {}).get(
                    "greeting",
                    config.default_greeting
                )
                await send_greeting(session, tts, ws, greeting)

                continue

            if not session:
                logger.warning(f"Received {event_type} before start event")
                continue

            if event_type == "media":
                if session.is_call_done:
                    continue

                # Decode audio
                media_data = event.get("media", {})
                payload = media_data.get("payload", "")
                audio_data = base64.b64decode(payload)

                # Add to buffer
                audio_buffer.add_audio(audio_data)
                session.last_activity_time = time.time()

                # Debug logging every 50 frames (~1 second)
                if not hasattr(session, '_media_frame_count'):
                    session._media_frame_count = 0
                session._media_frame_count += 1
                if session._media_frame_count % 50 == 0:
                    # Calculate current audio level for debugging
                    if audio_data:
                        deviations = [127 - (b & 0x7F) for b in audio_data]
                        avg_level = sum(deviations) / len(deviations)
                    else:
                        avg_level = 0
                    logger.info(
                        f"[{session.call_id}] Audio stats: frames={session._media_frame_count}, "
                        f"buffer={len(audio_buffer.buffer)} bytes, "
                        f"audio_level={avg_level:.1f}, "
                        f"silence_start={audio_buffer.silence_start is not None}, "
                        f"should_process={audio_buffer.should_process()}"
                    )

                # Check if we should process (silence detected after speech)
                if audio_buffer.should_process() and not session.is_processing:
                    buffered_audio = audio_buffer.get_and_clear()

                    if len(buffered_audio) > 1600:  # At least 200ms of audio
                        # Process in background to not block receiving
                        response_audio = await process_call_turn(
                            session,
                            openclaw_client,
                            stt,
                            tts,
                            buffered_audio,
                        )

                        if response_audio:
                            await send_audio_to_asterisk(ws, session.stream_sid, response_audio)

                        # Check if call should end
                        if session.is_call_done:
                            # Give time for audio to play
                            await asyncio.sleep(2.0)
                            break

            elif event_type == "stop":
                logger.info(f"[{session.call_id}] Received stop event")
                session.is_call_done = True
                break

            elif event_type == "mark":
                # Audio playback mark - can be used for tracking
                pass

    except WebSocketDisconnect:
        logger.info(f"WebSocket disconnected")
    except Exception as e:
        logger.error(f"Error in call handler: {e}", exc_info=True)
    finally:
        # Cleanup
        if monitor_task:
            monitor_task.cancel()
            try:
                await monitor_task
            except asyncio.CancelledError:
                pass

        if session:
            # Save to history
            call_record = session.to_dict()
            call_record["end_time"] = datetime.utcnow().isoformat()
            call_history.append(call_record)

            # Remove from active
            if session.call_id in active_calls:
                del active_calls[session.call_id]

            logger.info(
                f"[{session.call_id}] Call ended. "
                f"Duration: {session.get_duration_seconds():.1f}s, "
                f"Turns: {len(session.transcript)}"
            )

        try:
            await ws.close()
        except Exception:
            pass


if __name__ == "__main__":
    import uvicorn

    config = get_voice_config()

    logger.info(f"Starting OpenClaw Voice Agent on port {config.voice_agent_port}")
    logger.info(f"OpenAI API Key: {'configured' if config.openai_api_key else 'MISSING'}")
    logger.info(f"Default bot: {config.default_bot}")

    uvicorn.run(
        app=app,
        host=config.voice_agent_host,
        port=config.voice_agent_port,
    )
