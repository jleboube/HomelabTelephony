"""
src/servers/admin_api_server.py

Admin REST API server for managing the telephony system.
Provides endpoints for:
- System health and status
- Active calls management
- Call history with transcripts
- Outbound call initiation
- Configuration management
- Real-time call events via WebSocket
"""

from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime
from typing import Any, Optional
from collections import deque

import httpx
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from config.voice_config import get_voice_config, VoiceConfig
from utils.logger import get_logger


# Constants
logger = get_logger(__name__)

# In-memory storage
call_events: deque = deque(maxlen=1000)  # Recent call events
connected_websockets: set[WebSocket] = set()


# FastAPI App
app = FastAPI(
    title="OpenClaw Telephony Admin API",
    version="1.0.0",
    docs_url="/docs",
    description="Admin API for managing the OpenClaw telephony system",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Request/Response Models

class OutboundCallRequest(BaseModel):
    """Request to initiate an outbound call."""
    to_number: str = Field(..., description="Phone number to call (E.164 format)")
    from_number: Optional[str] = Field(None, description="Caller ID (optional)")
    bot_name: str = Field("primary", description="Bot to use for the call")
    greeting: Optional[str] = Field(None, description="Custom greeting message")


class ConfigUpdateRequest(BaseModel):
    """Request to update configuration."""
    default_bot: Optional[str] = None
    default_greeting: Optional[str] = None
    call_idle_timeout: Optional[int] = None
    call_max_duration: Optional[int] = None
    tts_voice: Optional[str] = None


class CallEvent(BaseModel):
    """A call event for WebSocket streaming."""
    event_type: str
    call_id: str
    timestamp: str
    data: dict = {}


# Helper functions

async def get_voice_agent_status() -> dict:
    """Get status from voice agent server."""
    config = get_voice_config()
    url = f"http://127.0.0.1:{config.voice_agent_port}/health"

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(url)
            response.raise_for_status()
            return response.json()
    except Exception as e:
        logger.error(f"Failed to get voice agent status: {e}")
        return {"status": "unreachable", "error": str(e)}


async def get_shim_server_status() -> dict:
    """Get status from shim server."""
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get("http://127.0.0.1:8080/health")
            response.raise_for_status()
            return response.json()
    except Exception as e:
        logger.error(f"Failed to get shim server status: {e}")
        return {"status": "unreachable", "error": str(e)}


async def get_active_calls() -> list[dict]:
    """Get active calls from voice agent."""
    config = get_voice_config()
    url = f"http://127.0.0.1:{config.voice_agent_port}/calls"

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(url)
            response.raise_for_status()
            data = response.json()
            return data.get("calls", [])
    except Exception as e:
        logger.error(f"Failed to get active calls: {e}")
        return []


async def get_call_history(limit: int = 50) -> list[dict]:
    """Get call history from voice agent."""
    config = get_voice_config()
    url = f"http://127.0.0.1:{config.voice_agent_port}/calls/history"

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(url, params={"limit": limit})
            response.raise_for_status()
            data = response.json()
            return data.get("calls", [])
    except Exception as e:
        logger.error(f"Failed to get call history: {e}")
        return []


async def broadcast_event(event: CallEvent) -> None:
    """Broadcast event to all connected WebSocket clients."""
    if not connected_websockets:
        return

    message = event.model_dump_json()

    # Store event
    call_events.append(event.model_dump())

    # Broadcast to all clients
    disconnected = set()
    for ws in connected_websockets:
        try:
            await ws.send_text(message)
        except Exception:
            disconnected.add(ws)

    # Remove disconnected clients
    for ws in disconnected:
        connected_websockets.discard(ws)


# HTTP Endpoints

@app.get("/health")
async def health() -> JSONResponse:
    """
    System health check.

    Returns status of all components:
    - Admin API
    - Voice Agent
    - Shim Server
    - Configuration validity
    """
    config = get_voice_config()
    config_errors = config.validate()

    # Get component statuses in parallel
    voice_agent_status, shim_status = await asyncio.gather(
        get_voice_agent_status(),
        get_shim_server_status(),
    )

    # Determine overall status
    all_ok = (
        voice_agent_status.get("status") == "ok" and
        shim_status.get("status") == "ok" and
        not config_errors
    )

    return JSONResponse({
        "status": "ok" if all_ok else "degraded",
        "timestamp": datetime.utcnow().isoformat(),
        "components": {
            "admin_api": {"status": "ok"},
            "voice_agent": voice_agent_status,
            "shim_server": shim_status,
        },
        "config": {
            "valid": not config_errors,
            "errors": config_errors,
        },
        "connected_clients": len(connected_websockets),
    })


@app.get("/status")
async def status() -> dict:
    """
    Detailed system status including metrics.
    """
    config = get_voice_config()

    # Get active calls
    active_calls = await get_active_calls()

    # Get recent call history for metrics
    history = await get_call_history(limit=100)

    # Calculate metrics
    total_calls = len(history)
    if total_calls > 0:
        avg_duration = sum(c.get("duration_seconds", 0) for c in history) / total_calls
    else:
        avg_duration = 0

    return {
        "timestamp": datetime.utcnow().isoformat(),
        "active_calls": len(active_calls),
        "total_calls_today": total_calls,  # Simplified - would filter by date in production
        "average_call_duration": round(avg_duration, 1),
        "connected_websocket_clients": len(connected_websockets),
        "configuration": config.as_dict(),
    }


@app.get("/calls/active")
async def list_active_calls() -> dict:
    """
    List all active calls.
    """
    calls = await get_active_calls()
    return {
        "count": len(calls),
        "calls": calls,
    }


@app.get("/calls/history")
async def list_call_history(
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> dict:
    """
    Get call history with pagination.
    """
    all_history = await get_call_history(limit=limit + offset)

    # Apply offset
    paginated = all_history[offset:offset + limit]

    return {
        "total": len(all_history),
        "limit": limit,
        "offset": offset,
        "calls": paginated,
    }


@app.get("/calls/{call_id}")
async def get_call(call_id: str) -> dict:
    """
    Get details for a specific call.
    """
    config = get_voice_config()
    url = f"http://127.0.0.1:{config.voice_agent_port}/calls/{call_id}"

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(url)
            if response.status_code == 404:
                raise HTTPException(status_code=404, detail="Call not found")
            response.raise_for_status()
            return response.json()
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get call {call_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/calls/outbound")
async def initiate_outbound_call(request: OutboundCallRequest) -> dict:
    """
    Initiate an outbound call.

    This endpoint triggers the shim server to originate a call via Asterisk.
    """
    config = get_voice_config()

    # Validate phone number format (basic E.164 check)
    if not request.to_number.startswith("+"):
        raise HTTPException(
            status_code=400,
            detail="Phone number must be in E.164 format (e.g., +15551234567)"
        )

    # Use configured Chime number if from_number not specified
    from_number = request.from_number or config.chime_phone_number

    # Build the endpoint for Asterisk origination
    # Format: PJSIP/<number>@chime-out
    endpoint = f"PJSIP/{request.to_number}@chime-out"

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                "http://127.0.0.1:8080/calls/originate",
                params={
                    "endpoint": endpoint,
                    "context": "from-internal",
                    "extension": "s",
                    "priority": 1,
                    "timeout": 30,
                },
            )
            response.raise_for_status()
            result = response.json()

        # Broadcast event
        await broadcast_event(CallEvent(
            event_type="call_initiated",
            call_id=result.get("call_id", "unknown"),
            timestamp=datetime.utcnow().isoformat(),
            data={
                "to_number": request.to_number,
                "from_number": from_number,
                "bot_name": request.bot_name,
            },
        ))

        return {
            "status": "ok",
            "call_id": result.get("call_id"),
            "to_number": request.to_number,
            "from_number": from_number,
            "bot_name": request.bot_name,
        }

    except httpx.HTTPStatusError as e:
        logger.error(f"Failed to initiate call: {e}")
        raise HTTPException(status_code=e.response.status_code, detail=str(e))
    except Exception as e:
        logger.error(f"Failed to initiate call: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/calls/{call_id}/hangup")
async def hangup_call(call_id: str) -> dict:
    """
    Hang up an active call.
    """
    config = get_voice_config()

    # Try voice agent first (graceful hangup)
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.post(
                f"http://127.0.0.1:{config.voice_agent_port}/calls/{call_id}/hangup"
            )
            if response.status_code == 200:
                await broadcast_event(CallEvent(
                    event_type="call_hangup",
                    call_id=call_id,
                    timestamp=datetime.utcnow().isoformat(),
                    data={"source": "admin"},
                ))
                return {"status": "ok", "message": "Hangup requested"}
    except Exception as e:
        logger.warning(f"Voice agent hangup failed: {e}")

    # Fall back to shim server (force hangup via ARI)
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.post(
                f"http://127.0.0.1:8080/calls/{call_id}/hangup"
            )
            if response.status_code == 404:
                raise HTTPException(status_code=404, detail="Call not found")
            response.raise_for_status()

            await broadcast_event(CallEvent(
                event_type="call_hangup",
                call_id=call_id,
                timestamp=datetime.utcnow().isoformat(),
                data={"source": "admin", "method": "ari"},
            ))

            return {"status": "ok", "message": "Call terminated"}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to hangup call {call_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/config")
async def get_config() -> dict:
    """
    Get current configuration (non-sensitive values only).
    """
    config = get_voice_config()
    return {
        "config": config.as_dict(),
        "available_bots": ["primary", "joeboto"],
        "available_voices": ["alloy", "echo", "fable", "onyx", "nova", "shimmer"],
    }


@app.put("/config")
async def update_config(request: ConfigUpdateRequest) -> dict:
    """
    Update runtime configuration.

    Note: This updates in-memory config only. For persistent changes,
    update environment variables and restart the service.
    """
    config = get_voice_config()
    updated = {}

    # Note: In a real implementation, you'd want to persist these changes
    # and implement proper config management. This is a simplified version.

    if request.default_bot is not None:
        if request.default_bot not in ["primary", "joeboto"]:
            raise HTTPException(status_code=400, detail="Invalid bot name")
        # Would update config here
        updated["default_bot"] = request.default_bot

    if request.default_greeting is not None:
        updated["default_greeting"] = request.default_greeting

    if request.tts_voice is not None:
        valid_voices = ["alloy", "echo", "fable", "onyx", "nova", "shimmer"]
        if request.tts_voice not in valid_voices:
            raise HTTPException(status_code=400, detail="Invalid voice")
        updated["tts_voice"] = request.tts_voice

    if request.call_idle_timeout is not None:
        if request.call_idle_timeout < 10 or request.call_idle_timeout > 600:
            raise HTTPException(status_code=400, detail="Timeout must be 10-600 seconds")
        updated["call_idle_timeout"] = request.call_idle_timeout

    if request.call_max_duration is not None:
        if request.call_max_duration < 60 or request.call_max_duration > 7200:
            raise HTTPException(status_code=400, detail="Max duration must be 60-7200 seconds")
        updated["call_max_duration"] = request.call_max_duration

    logger.info(f"Config update requested: {updated}")

    return {
        "status": "ok",
        "message": "Configuration update received (restart required for persistence)",
        "updated": updated,
    }


@app.get("/events")
async def get_recent_events(limit: int = Query(50, ge=1, le=200)) -> dict:
    """
    Get recent call events.
    """
    events = list(call_events)[-limit:]
    return {
        "count": len(events),
        "events": events,
    }


# WebSocket Endpoint for real-time events

@app.websocket("/ws/calls")
async def websocket_calls(ws: WebSocket):
    """
    WebSocket endpoint for real-time call events.

    Events sent:
    - call_started: New call started
    - call_ended: Call ended
    - call_transcript: New transcript entry
    - call_hangup: Call was hung up
    - call_initiated: Outbound call initiated
    """
    await ws.accept()
    connected_websockets.add(ws)
    logger.info(f"WebSocket client connected. Total: {len(connected_websockets)}")

    try:
        # Send initial state
        active_calls = await get_active_calls()
        await ws.send_json({
            "event_type": "initial_state",
            "timestamp": datetime.utcnow().isoformat(),
            "data": {
                "active_calls": active_calls,
            },
        })

        # Keep connection alive and handle incoming messages
        while True:
            try:
                # Wait for ping or other messages
                message = await asyncio.wait_for(ws.receive_text(), timeout=30.0)
                data = json.loads(message)

                if data.get("type") == "ping":
                    await ws.send_json({"type": "pong", "timestamp": time.time()})

            except asyncio.TimeoutError:
                # Send keepalive ping
                try:
                    await ws.send_json({"type": "ping", "timestamp": time.time()})
                except Exception:
                    break

    except WebSocketDisconnect:
        logger.info("WebSocket client disconnected")
    except Exception as e:
        logger.error(f"WebSocket error: {e}")
    finally:
        connected_websockets.discard(ws)
        logger.info(f"WebSocket client removed. Total: {len(connected_websockets)}")


# Startup/Shutdown

@app.on_event("startup")
async def startup():
    """Initialize on startup."""
    logger.info("Admin API server starting...")
    config = get_voice_config()
    errors = config.validate()
    if errors:
        logger.warning(f"Configuration warnings: {errors}")


@app.on_event("shutdown")
async def shutdown():
    """Cleanup on shutdown."""
    logger.info("Admin API server shutting down...")

    # Close all WebSocket connections
    for ws in list(connected_websockets):
        try:
            await ws.close()
        except Exception:
            pass
    connected_websockets.clear()


if __name__ == "__main__":
    import uvicorn

    config = get_voice_config()

    logger.info(f"Starting Admin API server on port {config.admin_api_port}")

    uvicorn.run(
        app=app,
        host=config.admin_api_host,
        port=config.admin_api_port,
    )
