"""
src/servers/voice_agent_server.py

A simple FastAPI server that bridges Asterisk phone calls to OpenAI Realtime API.
Handles incoming and outgoing calls with voice-to-voice conversation.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
import websockets
from websockets import ConnectionClosed

from env_config import EnvConfig


# Constants _______________________________________________________________________________________

logger = logging.getLogger(__name__)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)

# in-memory call tracking (replace with a proper DB in production)
active_calls: dict[str, CallState] = {}


# Server configuration ____________________________________________________________________________

# FastAPI App Setup
app = FastAPI(
    title="Asterisk-OpenAI Bridge Server",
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


# Data models _____________________________________________________________________________________

@dataclass
class CallState:
    """Holds mutable state for a single call session."""
    call_id: str | None = None
    stream_sid: str | None = None
    caller_number: str | None = None
    callee_number: str | None = None
    is_greeting_done: bool = False
    is_call_done: bool = False
    last_sound_timestamp: float | None = None
    latest_media_timestamp: int = 0
    response_start_timestamp: int | None = None
    last_assistant_item: str | None = None
    transcript: list[dict] = field(default_factory=list)
    start_time: datetime = field(default_factory=datetime.utcnow)


class InitiateCallRequest(BaseModel):
    """Request model for initiating outbound calls."""
    to_number: str
    from_number: str | None = None
    greeting: str | None = "Hello, how can I assist you today?"


# Agent configuration ______________________________________________________________________________

AGENT_INSTRUCTIONS = """You are a helpful phone assistant. Your role is to:
- Answer questions politely and professionally
- Help callers with their inquiries
- Collect information when needed
- End calls gracefully when the conversation is complete

Be concise, friendly, and natural in your responses."""

AGENT_VOICE = "alloy"  # Options: alloy, echo, fable, onyx, nova, shimmer
AGENT_TEMPERATURE = 0.75


# Helper functions ________________________________________________________________________________

## Tools functions

def get_tools() -> list[dict[str, Any]]:
    """Define tools available to the OpenAI agent."""
    return [
        {
            "type": "function",
            "name": "end_call",
            "description": "End the phone call. Only use this after saying goodbye to the caller.",
            "parameters": {
                "type": "object",
                "properties": {
                    "reason": {
                        "type": "string",
                        "description": "Reason for ending the call",
                    }
                },
                "required": ["reason"],
            },
        }
    ]


def handle_tool_call(tool_name: str, tool_args: dict, state: CallState) -> str:
    """Handle tool calls from the OpenAI agent."""
    logger.info(f"Tool call: {tool_name} with args: {tool_args}")

    if tool_name == "end_call":
        reason = tool_args.get("reason", "Call completed")
        logger.info(f"Ending call: {reason}")
        state.is_call_done = True
        return f"Call will be ended. Reason: {reason}"

    else:
        return f"Unknown tool: {tool_name}"


## WebSocket Helper Functions

async def setup_openai_session(openai_ws: WebSocket) -> None:
    """Configure the OpenAI Realtime API session."""
    session_update = {
        "type": "session.update",
        "session": {
            "turn_detection": {
                "type": "server_vad",
                "threshold": 0.4,
                "prefix_padding_ms": 300,
                "silence_duration_ms": 500,
            },
            "input_audio_format": "g711_ulaw",
            "output_audio_format": "g711_ulaw",
            "modalities": ["text", "audio"],
            "voice": AGENT_VOICE,
            "temperature": AGENT_TEMPERATURE,
            "instructions": AGENT_INSTRUCTIONS,
            "tools": get_tools(),
            "tool_choice": "auto",
        },
    }
    await openai_ws.send(json.dumps(session_update))


async def send_initial_greeting(
    openai_ws: WebSocket,
    greeting_text: str | None = None
) -> None:
    """Send initial greeting to start the conversation."""
    if not greeting_text:
        greeting_text = "Greet the caller professionally."

    await openai_ws.send(
        json.dumps({
            "type": "conversation.item.create",
            "item": {
                "type": "message",
                "role": "user",
                "content": [{
                    "type": "input_text",
                    "text": greeting_text,
                }],
            },
        })
    )
    await openai_ws.send(json.dumps({"type": "response.create"}))


async def return_tool_result(
    openai_ws: WebSocket,
    call_id: str,
    result: str
) -> None:
    """Return tool call results back to OpenAI."""
    await openai_ws.send(
        json.dumps({
            "type": "conversation.item.create",
            "item": {
                "type": "function_call_output",
                "call_id": call_id,
                "output": json.dumps(result),
            },
        })
    )
    await openai_ws.send(json.dumps({"type": "response.create"}))


async def handle_speech_started(
    asterisk_ws: WebSocket,
    openai_ws: WebSocket,
    state: CallState
) -> None:
    """Handle caller interruption - truncate assistant audio."""
    if state.response_start_timestamp is None:
        return

    elapsed = state.latest_media_timestamp - state.response_start_timestamp

    if state.last_assistant_item:
        await openai_ws.send(
            json.dumps({
                "type": "conversation.item.truncate",
                "item_id": state.last_assistant_item,
                "content_index": 0,
                "audio_end_ms": elapsed,
            })
        )

    # Clear Asterisk playback buffer
    await asterisk_ws.send_json({"event": "clear", "streamSid": state.stream_sid})

    state.last_assistant_item = None
    state.response_start_timestamp = None


async def forward_asterisk_to_openai(
    asterisk_ws: WebSocket,
    openai_ws: WebSocket,
    state: CallState
) -> None:
    """Forward audio from Asterisk to OpenAI."""
    try:
        async for raw_message in asterisk_ws.iter_text():
            event = json.loads(raw_message)
            event_type = event.get("event")

            if event_type == "media" and openai_ws.close_code is None:
                state.latest_media_timestamp = int(event["media"]["timestamp"])
                state.last_sound_timestamp = time.time()

                # Forward audio to OpenAI (only after greeting is done)
                if state.is_greeting_done:
                    await openai_ws.send(
                        json.dumps({
                            "type": "input_audio_buffer.append",
                            "audio": event["media"]["payload"],
                        })
                    )

    except (WebSocketDisconnect, ConnectionClosed) as e:
        logger.warning(f"Asterisk WebSocket disconnected: {e}")
        raise
    except Exception as e:
        logger.error(f"Error in forward_asterisk_to_openai: {e}")
        raise


async def forward_openai_to_asterisk(
    asterisk_ws: WebSocket,
    openai_ws: WebSocket,
    state: CallState
) -> None:
    """Forward OpenAI responses back to Asterisk."""
    try:
        async for raw_message in openai_ws:
            message = json.loads(raw_message)
            msg_type = message.get("type")

            # Log important events
            if msg_type in ["session.created", "session.updated", "response.done"]:
                logger.debug(f"OpenAI event: {msg_type}")

            # Mark greeting as done after first audio completes
            if msg_type == "response.audio.done":
                if not state.is_greeting_done:
                    await asyncio.sleep(2)  # Wait for audio to play
                    state.is_greeting_done = True
                    logger.info("Greeting completed, enabling caller audio")

            # Forward assistant audio to Asterisk
            elif msg_type == "response.audio.delta":
                audio_payload = message["delta"]

                await asterisk_ws.send_json({
                    "event": "media",
                    "streamSid": state.stream_sid,
                    "media": {"payload": audio_payload},
                })

                state.last_sound_timestamp = time.time()

                # Track for potential interruption handling
                if state.response_start_timestamp is None:
                    state.response_start_timestamp = state.latest_media_timestamp
                if message.get("item_id"):
                    state.last_assistant_item = message["item_id"]

            # Handle transcripts
            elif msg_type == "conversation.item.input_audio_transcription.completed":
                transcript_text = message.get("transcript", "")
                if transcript_text:
                    logger.info(f"User: {transcript_text}")
                    state.transcript.append({
                        "role": "user",
                        "text": transcript_text,
                        "timestamp": datetime.utcnow().isoformat(),
                    })

            # Handle tool calls and assistant transcripts
            elif msg_type == "response.done":
                response = message.get("response", {})

                for item in response.get("output", []):
                    # Extract assistant transcript
                    if item.get("type") == "message" and item.get("role") == "assistant":
                        for content in item.get("content", []):
                            if content.get("type") == "audio" and "transcript" in content:
                                transcript = content["transcript"]
                                logger.info(f"Assistant: {transcript}")
                                state.transcript.append({
                                    "role": "assistant",
                                    "text": transcript,
                                    "timestamp": datetime.utcnow().isoformat(),
                                })

                    # Handle tool calls
                    elif item.get("type") == "function_call":
                        tool_name = item.get("name")
                        tool_args = item.get("arguments", {})

                        if isinstance(tool_args, str):
                            try:
                                tool_args = json.loads(tool_args)
                            except Exception:
                                tool_args = {}

                        result = handle_tool_call(tool_name, tool_args, state)

                        if tool_name == "end_call":
                            state.is_call_done = True
                        else:
                            await return_tool_result(
                                openai_ws,
                                item.get("call_id"),
                                result
                            )

            # Handle caller interruption
            elif msg_type == "input_audio_buffer.speech_started":
                if state.last_assistant_item:
                    await handle_speech_started(asterisk_ws, openai_ws, state)

    except (WebSocketDisconnect, ConnectionClosed) as e:
        logger.warning(f"OpenAI WebSocket disconnected: {e}")
        raise
    except Exception as e:
        logger.error(f"Error in forward_openai_to_asterisk: {e}")
        raise


async def monitor_call_end(
    asterisk_ws: WebSocket,
    openai_ws: WebSocket,
    state: CallState
) -> None:
    """Monitor call state and end when conditions are met."""
    try:
        while True:
            await asyncio.sleep(1)

            if state.last_sound_timestamp is None:
                continue

            time_since_sound = time.time() - state.last_sound_timestamp

            # End call if marked done and silent, or if idle too long
            if (state.is_call_done and time_since_sound > 2) or time_since_sound > 60:
                logger.info(f"Ending call: is_call_done={state.is_call_done}, idle={time_since_sound:.1f}s")
                await close_connections(asterisk_ws, openai_ws, state)
                return

    except asyncio.CancelledError:
        logger.debug("Call monitoring cancelled")
        raise
    except Exception as e:
        logger.error(f"Error in call monitoring: {e}")
        await close_connections(asterisk_ws, openai_ws, state)


async def close_connections(
    asterisk_ws: WebSocket,
    openai_ws: WebSocket,
    state: CallState
) -> None:
    """Close both WebSocket connections gracefully."""
    # Close OpenAI connection
    try:
        if openai_ws.close_code is None:
            await openai_ws.close()
    except Exception as e:
        logger.error(f"Error closing OpenAI WebSocket: {e}")

    # Close Asterisk connection
    try:
        await asterisk_ws.close()
    except Exception as e:
        logger.error(f"Error closing Asterisk WebSocket: {e}")

    # Log call summary
    duration = (datetime.utcnow() - state.start_time).total_seconds()
    logger.info(f"Call Summary:")
    logger.info(f"  Duration: {duration:.1f}s")
    logger.info(f"  Transcript entries: {len(state.transcript)}")
    logger.info(f"  Call ID: {state.call_id}")


# HTTP endpoints __________________________________________________________________________________

@app.get("/")
async def root() -> dict[str, Any]:
    """Health check endpoint."""
    return {
        "service": "Asterisk-OpenAI Bridge",
        "status": "running",
        "active_calls": len(active_calls),
    }


@app.get("/health")
async def health() -> JSONResponse:
    """Health check for load balancers."""
    return JSONResponse({"status": "ok"})


@app.post("/initiate-call")
async def initiate_call(request: InitiateCallRequest) -> dict[str, Any]:
    """
    Initiate an outbound call.

    In production, this would:
    1. Trigger Asterisk to dial the number
    2. Asterisk would then connect via WebSocket to /call endpoint
    3. Return call tracking information
    """
    call_id = f"call_{int(time.time() * 1000)}"

    # In production, integrate with Asterisk ARI (Asterisk REST Interface)
    # to actually place the call
    logger.info(f"Call initiation requested: {request.to_number}")
    return {
        "status": "initiated",
        "call_id": call_id,
        "to": request.to_number,
        "from": request.from_number,
        "message": "In production, this would trigger Asterisk to place the call",
    }


@app.get("/calls")
async def list_calls() -> dict[str, Any]:
    """List all active calls."""
    return {
        "active_calls": len(active_calls),
        "calls": [
            {
                "call_id": state.call_id,
                "caller": state.caller_number,
                "callee": state.callee_number,
                "duration": (datetime.utcnow() - state.start_time).total_seconds(),
            }
            for state in active_calls.values()
        ],
    }


@app.get("/calls/{call_id}")
async def get_call(call_id: str) -> dict[str, Any]:
    """Get information about a specific call."""
    state = active_calls.get(call_id)
    if not state:
        raise HTTPException(
            status_code=404,
            detail="Call not found"
        )

    return {
        "call_id": state.call_id,
        "caller": state.caller_number,
        "callee": state.callee_number,
        "duration": (datetime.utcnow() - state.start_time).total_seconds(),
        "transcript": state.transcript,
        "is_active": not state.is_call_done,
    }


# WebSocket Endpoint
@app.websocket("/call")
async def handle_call(ws: WebSocket):
    """
    Main WebSocket endpoint for handling calls from Asterisk.

    Asterisk should connect to this endpoint and send events in format:
    - start: {"event": "start", "start": {"streamSid": "...", "callSid": "...", ...}}
    - media: {"event": "media", "media": {"timestamp": ..., "payload": "..."}}
    """
    logger.info("New WebSocket connection from Asterisk")

    if not EnvConfig.OPENAI_API_KEY:
        logger.error("OPENAI_API_KEY not configured")
        await ws.close()
        return

    await ws.accept()
    state = CallState()

    # Step 1: Wait for 'start' event from Asterisk
    try:
        async for raw_message in ws.iter_text():
            event = json.loads(raw_message)
            if event.get("event") == "start":
                logger.info(f"Call started: {event}")

                start_data = event.get("start", {})
                state.stream_sid = start_data.get("streamSid")
                state.call_id = start_data.get("callSid", f"call_{int(time.time())}")

                # Extract call metadata
                custom_params = start_data.get("customParameters", {})
                state.caller_number = custom_params.get("From", "unknown")
                state.callee_number = custom_params.get("To", "unknown")

                active_calls[state.call_id] = state
                break

    except Exception as e:
        logger.error(f"Error waiting for start event: {e}")
        await ws.close()
        return

    # Step 2: Connect to OpenAI and bridge the call
    try:
        async with websockets.connect(
            uri=EnvConfig.OPENAI_REALTIME_API_URL,
            additional_headers={"Authorization": f"Bearer {EnvConfig.OPENAI_API_KEY}"},
        ) as openai_ws:

            # Setup OpenAI session
            await setup_openai_session(openai_ws)

            # Send initial greeting
            await send_initial_greeting(openai_ws)

            # Clear any buffered audio from Asterisk
            await ws.send_json({"event": "clear", "streamSid": state.stream_sid})

            # Start call monitoring
            monitor_task = asyncio.create_task(monitor_call_end(ws, openai_ws, state))

            try:
                # Run bidirectional audio forwarding
                await asyncio.gather(
                    forward_asterisk_to_openai(ws, openai_ws, state),
                    forward_openai_to_asterisk(ws, openai_ws, state),
                )
            except Exception as e:
                logger.info(f"Call ended: {e}")
            finally:
                # Cleanup
                monitor_task.cancel()
                try:
                    await monitor_task
                except asyncio.CancelledError:
                    pass

    except Exception as e:
        logger.error(f"Error connecting to OpenAI: {e}")

    finally:
        # Cleanup
        try:
            await ws.close()
        except Exception:
            pass

        # Remove from active calls
        if state.call_id in active_calls:
            del active_calls[state.call_id]

        logger.info(f"Call {state.call_id} ended")


if __name__ == "__main__":
    import uvicorn

    logger.info(f"Starting Asterisk-OpenAI Bridge Server on port {EnvConfig.VOICE_AGENT_SERVER_PORT}")
    logger.info(f"OpenAI API Key: {'✓ Configured' if EnvConfig.OPENAI_API_KEY else '✗ Missing'}")
    logger.info(f"\nEndpoints:")
    logger.info(f"  WebSocket: ws://localhost:{EnvConfig.VOICE_AGENT_SERVER_PORT}/call")
    logger.info(f"  Docs: http://localhost:{EnvConfig.VOICE_AGENT_SERVER_PORT}/docs")
    logger.info(f"  Health: http://localhost:{EnvConfig.VOICE_AGENT_SERVER_PORT}/health")

    uvicorn.run(
        app=app,
        host="0.0.0.0",
        port=EnvConfig.VOICE_AGENT_SERVER_PORT,
    )
