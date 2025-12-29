"""
deployment/voice_server.py

Defines the voice server for the Vectorly platform.
"""

import asyncio
import base64
import json
import time
import uuid
from dataclasses import dataclass, field

from data_models.agent_models.agentic_os.tools import make_phone_call, send_email
from data_models.pt_engagement_demo.patient import Patient
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.concurrency import run_in_threadpool
from twilio.rest import Client
from twilio.twiml.voice_response import Connect, VoiceResponse
from utils.micro_service_utils import get_practice_info
from utils.agent_utils.pt_engagement_demo_utils import (
    _save_phone_call_to_db,
    _save_message_to_db,
)
import websockets
from websockets import ConnectionClosed

from agents.phone_call_agent import (
    get_completed_phone_call_and_transcript_segments,
    get_openai_voice_agent_config,
    get_phone_call_by_id,
    handle_tool_call,
    patch_phone_call_from_status_update,
    post_phone_call,
    enqueue_phone_call_transcript_segment,
    post_phone_call_instructions,
    get_phone_call_instructions_by_id,
    get_patient_by_phone_number,
)
from config import Config
from data_models.practice_info import PracticeInfo
from data_models.enums import CallDirection, DeploymentStage
from data_models.phone_call import (
    PhoneCall,
    PhoneCallInstructions,
    PhoneCallTranscriptSegment,
)
from utils.logger import get_logger
from utils.time_utils import get_current_utc_datetime, get_current_utc_datetime_str
from utils.auth_utils.twilio_request_utils import (
    verify_twilio_request,
    make_twilio_call,
)
from data_models.agent_models.agentic_os.ai_agent_log import (
    AIAgentExecutionLog,
    AIAgentLogType,
    ExecutionStatus,
)
from data_models.pt_engagement_demo.phone_call import PhoneCallFrontEnd, CallStatus
from data_models.pt_engagement_demo.message import Message
from utils.lambda_utils import invoke_lambda_with_event


# Constants _______________________________________________________________________________________

SERVER_NAME = "server-voice"
STAGE = Config.DEPLOYMENT_STAGE
VERSION = Config.VERSION
TELEDERM_PHONE_NUMBER = "+18883737350"

app = FastAPI(
    title=SERVER_NAME,
    debug=(STAGE != DeploymentStage.PRODUCTION),
    # docs_url="/docs" if STAGE == DeploymentStage.SANDBOX else None,
    version=VERSION,
)
logger = get_logger(name=SERVER_NAME)

OPENAI_API_KEY = Config.OPENAI_API_KEY

TWILIO_ACCOUNT_SID = Config.TWILIO_ACCOUNT_SID
TWILIO_AUTH_TOKEN = Config.TWILIO_AUTH_TOKEN
TWILIO_CLIENT = Client(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN)

OPENAI_EVENT_TYPES_TO_LOG = [
    "conversation.item.audio_transcription.completed",
    "response.done",
    "session.created",
    "session.updated",
]


# CORS ____________________________________________________________________________________________

app.add_middleware(
    middleware_class=CORSMiddleware,
    allow_origins=[  # TODO: configure allowed origins
        "*",
        "http://localhost:8080",
        "http://localhost:8081",
        "http://localhost:8082",
    ],
    allow_credentials=True,
    allow_methods=[
        "GET",
        "POST",
        "PATCH",
        "DELETE",
        "OPTIONS",
    ],  # NOTE: doesn't affect websockets
    allow_headers=["authorization", "content-type"],
)

# HTTP endpoints __________________________________________________________________________________


@app.get("/voice/")
async def root():
    return {"service": SERVER_NAME, "stage": STAGE, "version": VERSION}


@app.get("/voice/health", response_class=JSONResponse)
def ping_http() -> dict[str, str]:
    return {"status": "ok"}


# Websocket endpoints _____________________________________________________________________________


@app.websocket("/voice/ping")
async def ping_ws(ws: WebSocket):
    await ws.accept()
    await ws.send_text("pong")
    await ws.close()


# TODO: get incoming phone number from POST body parameters
# e.g.: From=<E.164-formatted number, e.g. "+16175551234">
@app.api_route(
    "/voice/twilio/twilio-call-instructions/by-id/{instruction_id}",
    methods=["GET", "POST"],
    response_class=HTMLResponse,
)
async def handle_twilio_call_instructions_request_with_instruction_id(
    request: Request, instruction_id: str
) -> HTMLResponse:
    """
    Handle incoming or outgoing call from/to Twilio and return TwiML response to connect to Media Stream.
    Args:
        request (Request): The incoming request from Twilio.
    Returns:
        HTMLResponse: The TwiML response to connect to Media Stream.
    """
    logger.info(
        f"Received incoming or outgoing call request on /voice/twilio/twilio-call-instructions/by-id/{instruction_id}"
    )

    return await handle_twilio_call_instructions_helper(
        request=request, instruction_id=instruction_id
    )


@app.api_route(
    "/voice/twilio/twilio-call-instructions",
    methods=["GET", "POST"],
    response_class=HTMLResponse,
)
async def handle_twilio_call_instructions_request(request: Request) -> HTMLResponse:
    """
    Handle incoming or outgoing call from/to Twilio and return TwiML response to connect to Media Stream.
    Args:
        request (Request): The incoming request from Twilio.
    Returns:
        HTMLResponse: The TwiML response to connect to Media Stream.
    """
    logger.info(
        f"Received incoming or outgoing call request on /voice/twilio/twilio-call-instructions"
    )
    return await handle_twilio_call_instructions_helper(
        request=request, instruction_id=None
    )


async def handle_twilio_call_instructions_helper(
    request: Request,
    instruction_id: str | None = None,
) -> HTMLResponse:
    """
    Handle incoming or outgoing call from/to Twilio and return TwiML response to connect to Media Stream.
    """
    # verify Twilio request
    twilio_call_webhook = await verify_twilio_request(request)
    logger.info(
        f"Twilio call webhook in instructions: {twilio_call_webhook.model_dump_json()}"
    )

    # if instruction_id is provided, get the instructions from the DB
    if instruction_id:
        phone_call_instructions = get_phone_call_instructions_by_id(instruction_id)
        instructions = phone_call_instructions.instructions
    else:
        instructions = None

    # create a phone call object
    phone_call = twilio_call_webhook.to_phone_call()
    phone_call.instructions = instructions
    logger.info(f"Created phone_call object: {phone_call}")

    # POST the phone call to the phone call microservice
    post_phone_call(phone_call)

    # Generate a TwiML response to connect to the voice stream
    response = VoiceResponse()

    # use request hostname if available, otherwise fall back to config
    host = request.url.hostname or Config.VECTORLY_API_URL

    # determine protocol based on deployment stage
    protocol = "ws" if Config.DEPLOYMENT_STAGE == DeploymentStage.LOCALHOST else "wss"
    wss_url = f"{protocol}://{host}/voice/voice"
    logger.info(f"Connecting to voice stream at {wss_url}")

    connect = Connect()

    if instructions:
        # adding instructions to the twilio stream in "custom_parameters"
        # this allows the voice agent to immediatly start talking while the context is still loading
        connect.stream(url=wss_url).parameter("instructions", instructions)
    else:
        connect.stream(url=wss_url)
    response.append(connect)
    logger.info(f"Returning TwiML response: {str(response)}")
    return HTMLResponse(content=str(response), media_type="application/xml")


@app.api_route(
    "/voice/twilio/twilio-call-fail",
    methods=["GET", "POST"],
    response_class=HTMLResponse,
)
async def handle_twilio_call_fail_request(request: Request) -> HTMLResponse:
    """
    Handle Twilio call failure and return TwiML response to notify user.
    Args:
        request (Request): The incoming request from Twilio.
    Returns:
        HTMLResponse: The TwiML response to notify user.
    """
    logger.info(
        "Received incoming or outgoing call request on /voice/twilio/twilio-call-fail"
    )

    # verify Twilio request
    twilio_call_webhook = await verify_twilio_request(request)
    logger.info(f"Twilio call webhook on fail: {twilio_call_webhook.model_dump_json()}")

    # TODO: update call in DynamoDB

    response = VoiceResponse()
    response.say(
        "Sorry, the call failed. We are working on resolving this issue. Please try again later."
    )
    logger.info(f"Returning TwiML fail response: {str(response)}")
    return HTMLResponse(content=str(response), media_type="application/xml")


@app.api_route(
    "/voice/twilio/twilio-call-status-update",
    methods=["GET", "POST"],
    response_class=HTMLResponse,
)
async def handle_twilio_call_status_update_request(request: Request) -> HTMLResponse:
    """
    Handle Twilio call success and return TwiML response to notify user.
    """
    logger.info(
        "Received Twilio call status update request on /voice/twilio/twilio-call-status-update"
    )

    # verify Twilio request
    twilio_call_webhook = await verify_twilio_request(request)

    logger.info(
        f"Twilio call webhook on status update: {twilio_call_webhook.model_dump_json()}"
    )

    # patch the phone call with the new status
    logger.info(
        f"Patching phone call with id: {twilio_call_webhook.call_sid} and status: {twilio_call_webhook.call_status}"
    )
    patch_phone_call_from_status_update(
        phone_call_id=twilio_call_webhook.call_sid,
        call_status=twilio_call_webhook.call_status,
    )
    logger.info("Patched phone call from status update")

    # check if the call is completed and last transcript segment needs to be sent
    if twilio_call_webhook.call_status == CallStatus.COMPLETED:
        try:
            # send last transcript segment signal end of phone call
            phone_call_transcript_segment = PhoneCallTranscriptSegment(
                call_id=twilio_call_webhook.call_sid,
                text=None,
                speaker_phone_number=None,
                segment_start_time=get_current_utc_datetime(),
                segment_end_time=get_current_utc_datetime(),
                is_call_done=True,
            )
            logger.info(
                f"Enqueuing last transcript segment: {phone_call_transcript_segment.model_dump_json()}"
            )
            enqueue_phone_call_transcript_segment(phone_call_transcript_segment)

        except Exception as exc:
            logger.error(
                f"Error enqueuing last transcript segment: {exc}", exc_info=True
            )

    # check if this is a completed demo call...
    if (
        twilio_call_webhook.call_status == CallStatus.COMPLETED
        and TELEDERM_PHONE_NUMBER in [twilio_call_webhook.from_, twilio_call_webhook.to]
    ):
        logger.info(
            f"This is a completed demo call: {twilio_call_webhook.model_dump_json()}"
        )

        # get the completed phone call and all transcript segments
        phone_call, transcript_segments = (
            get_completed_phone_call_and_transcript_segments(
                phone_call_id=twilio_call_webhook.call_sid
            )
        )

        # format and save the phone call
        await _format_and_save_demo_phone_call(
            phone_call=phone_call,
            transcript_segments=transcript_segments,
        )


@app.post("/voice/outgoing-call")
async def place_outgoing_call(
    caller_phone_number: str,
    callee_phone_number: str,
    request: Request,
    instructions: str | None = None,
) -> JSONResponse:
    """
    Handle outgoing call and return TwiML response to connect to Media Stream.
    Args:
        caller_phone_number (str): The phone number of the caller.
        callee_phone_number (str): The phone number of the callee.
    Returns:
        HTMLResponse: The TwiML response to connect to Media Stream.
    """
    logger.info(
        f"Received outgoing call request on /outgoing-call: {caller_phone_number} -> {callee_phone_number}"
    )

    # create phone call instructions and post to DB if provided
    phone_call_instructions = None
    if instructions:
        phone_call_instructions = PhoneCallInstructions(
            instructions=instructions,
        )
        post_phone_call_instructions(phone_call_instructions)

    # use request hostname if available, otherwise fall back to config
    host = request.url.hostname or Config.VECTORLY_API_URL

    # determine protocol based on deployment stage
    protocol = (
        "http" if Config.DEPLOYMENT_STAGE == DeploymentStage.LOCALHOST else "https"
    )
    twiml_url = (
        f"{protocol}://{host}/voice/twilio/twilio-call-instructions/by-id/{phone_call_instructions.instructions_id}"
        if phone_call_instructions
        else f"{protocol}://{host}/voice/twilio/twilio-call-instructions"
    )
    status_callback_url = f"{protocol}://{host}/voice/twilio/twilio-call-status-update"

    try:
        logger.info("Calling make_twilio_call")
        call_sid = make_twilio_call(
            callee_phone_number=callee_phone_number,
            caller_phone_number=caller_phone_number,
            twiml_url=twiml_url,
            status_callback_url=status_callback_url,
        )
        logger.info(f"Call created: {call_sid}")

        return JSONResponse(content={"status": "Call initiated", "call_sid": call_sid})
    except Exception as e:
        logger.error(
            f"Error placing call from {caller_phone_number} to {callee_phone_number}: {e}",
            exc_info=True,
        )
        return JSONResponse(
            content={
                "error": f"Failed to initiate call from {caller_phone_number} to {callee_phone_number}: {e}"
            },
            status_code=500,
        )


# ================== Low-level helpers (Twilio <-> OpenAI plumbing) =============


@dataclass
class VoiceSessionState:
    """Holds mutable state for a single /voice websocket call."""

    stream_sid: str | None = None
    call_sid: str | None = None
    last_assistant_item: str | None = None
    mark_queue: list[str] = field(default_factory=list)
    latest_media_timestamp: int = 0
    response_start_timestamp_twilio: int | None = None
    phone_call: PhoneCall | None = None
    patient: Patient | None = None
    practice_info: PracticeInfo | None = None
    is_greeting_done: bool = False
    is_call_done: bool = False
    last_sound_timestamp: float | None = None
    starting_instructions: str | None = None


async def _monitor_call_end(
    twilio_ws: WebSocket, openai_ws: WebSocket, state: VoiceSessionState
) -> None:
    """
    Monitor the call state every 1  seconds and end the call if conditions are met.

    This replaces the previous immediate call ending logic with a more graceful approach
    that waits for a pause in audio before actually terminating the connection.

    Conditions for ending the call:
    1. is_call_done is True (set by tool calls like end_call)
    2. More than 1  seconds have passed since the last sound (speech or audio)

    The last_sound_timestamp is updated whenever:
    - User audio is received from Twilio (in _receive_from_twilio)
    - Assistant audio is sent to Twilio (in _forward_openai_to_twilio)

    Args:
        twilio_ws (WebSocket): The Twilio websocket connection.
        openai_ws (WebSocket): The OpenAI websocket connection.
        state (VoiceSessionState): The state of the voice session.
    """

    try:
        while True:
            await asyncio.sleep(1)  # Sample every 1 second

            if state.last_sound_timestamp is None:
                logger.info("No sound detected yet")
                continue

            # Check if enough time has passed since last sound
            time_since_last_sound = time.time() - state.last_sound_timestamp

            # Check if call should end
            if (
                state.is_call_done and time_since_last_sound > 1
            ) or time_since_last_sound > 60:

                logger.info(
                    f"Call end conditions met: is_call_done={state.is_call_done}, "
                    f"time_since_last_sound={time_since_last_sound:.2f}s"
                )
                await _close_both_connections(twilio_ws, openai_ws, state)
                return  # Exit the monitoring loop

    except asyncio.CancelledError:
        logger.info("Call monitoring cancelled")
        raise
    except Exception as exc:
        logger.error(f"Error in call monitoring: {exc}", exc_info=True)
        # If monitoring fails, close connections as a safety measure
        await _close_both_connections(twilio_ws, openai_ws, state)


async def _close_both_connections(
    twilio_ws: WebSocket, openai_ws: WebSocket, state: VoiceSessionState
) -> None:
    """
    Close both Twilio and OpenAI websocket connections safely.
    Send last transcript segment signal end of phone call.
    Args:
        twilio_ws (WebSocket): The Twilio websocket connection.
        openai_ws (WebSocket): The OpenAI websocket connection.
    """
    # Close OpenAI connection
    try:
        if openai_ws.close_code is None:
            await openai_ws.close()
    except Exception as exc:
        logger.info(f"Error closing OpenAI websocket: {exc}")

    # Close Twilio connection
    try:
        await twilio_ws.close()
    except Exception as exc:
        logger.info(f"Error closing Twilio websocket: {exc}")

    try:
        # send last transcript segment signal end of phone call
        phone_call_transcript_segment = PhoneCallTranscriptSegment(
            call_id=state.call_sid,
            text=None,
            speaker_phone_number=None,
            segment_start_time=get_current_utc_datetime(),
            segment_end_time=get_current_utc_datetime(),
            is_call_done=True,
        )
        logger.info(
            f"Enqueuing last transcript segment: {phone_call_transcript_segment.model_dump_json()}"
        )
        enqueue_phone_call_transcript_segment(phone_call_transcript_segment)

    except Exception as exc:
        logger.error(f"Error enqueuing last transcript segment: {exc}", exc_info=True)


async def _send_mark_event(twilio_ws: WebSocket, state: VoiceSessionState) -> None:
    """Send <mark> to Twilio and remember it so we can truncate later.
    Args:
        twilio_ws (WebSocket): The Twilio websocket connection.
        state (VoiceSessionState): The state of the voice session.
    """

    if state.stream_sid:
        mark_event = {
            "event": "mark",
            "streamSid": state.stream_sid,
            "mark": {"name": "responsePart"},
        }
        await twilio_ws.send_json(mark_event)
        state.mark_queue.append("responsePart")


async def _handle_speech_started_event(
    twilio_ws: WebSocket, openai_ws: WebSocket, state: VoiceSessionState
) -> None:
    """Truncate assistant audio when the caller starts talking.
    Args:
        twilio_ws (WebSocket): The Twilio websocket connection.
        openai_ws (WebSocket): The OpenAI websocket connection.
        state (VoiceSessionState): The state of the voice session.
    """

    if not state.mark_queue or state.response_start_timestamp_twilio is None:
        return  # Nothing to truncate

    elapsed = state.latest_media_timestamp - state.response_start_timestamp_twilio

    # Instruct OpenAI to truncate the currently playing assistant audio
    if state.last_assistant_item:
        await openai_ws.send(
            json.dumps(
                {
                    "type": "conversation.item.truncate",
                    "item_id": state.last_assistant_item,
                    "content_index": 0,
                    "audio_end_ms": elapsed,
                }
            )
        )

    # Clear Twilio playback buffer and reset bookkeeping
    await twilio_ws.send_json({"event": "clear", "streamSid": state.stream_sid})
    state.mark_queue.clear()
    state.last_assistant_item = None
    state.response_start_timestamp_twilio = None


async def _setup_openai_session(
    openai_ws: WebSocket,
    practice_info: PracticeInfo | None,
    extra_instructions: str | None = None,
) -> None:
    """Send the session.update message to OpenAI Realtime with practice specific config.
    Args:
        openai_ws (WebSocket): The OpenAI websocket connection.
        practice_info (PracticeInfo | None): The practice info.
    """

    # Build a minimal default if practice_info is not yet available
    if practice_info is None:
        voice_agent_config = {
            "voice_name": "marin",
            "temperature": 0.75,
            "instructions": "You are a helpful, concise front-desk assistant. Greet the caller and be brief.",
            "tools": [],
            "tool_choice": "auto",
        }
    else:
        voice_agent_config = get_openai_voice_agent_config(
            practice_info=practice_info, extra_instructions=extra_instructions
        )

    session_update_message = {
        "type": "session.update",
        "session": {
            "turn_detection": {
                "type": "server_vad",
                "threshold": 0.6,
                "prefix_padding_ms": 300,
                "silence_duration_ms": 500,
            },
            "input_audio_format": "g711_ulaw",
            "input_audio_transcription": {"model": "whisper-1"},
            "input_audio_format": "g711_ulaw",
            "output_audio_format": "g711_ulaw",
            "modalities": ["text", "audio"],
            "voice": voice_agent_config["voice_name"],
            "temperature": voice_agent_config["temperature"],
            "instructions": voice_agent_config["instructions"],
            "tools": voice_agent_config["tools"],
            "tool_choice": voice_agent_config["tool_choice"],
        },
    }

    await openai_ws.send(json.dumps(session_update_message))


async def _hydrate_context_and_update_session(
    openai_ws: WebSocket, state: VoiceSessionState
) -> None:
    """Fetch phone call, patient, and practice info, then update OpenAI session.
    Args:
        openai_ws (WebSocket): The OpenAI websocket connection.
        state (VoiceSessionState): The state of the voice session.
    """
    try:
        # Fetch phone call first (needed to derive numbers and instructions)
        phone_call = await asyncio.to_thread(get_phone_call_by_id, state.call_sid)
        state.phone_call = phone_call

        # Determine related numbers
        practice_phone_number = (
            phone_call.callee_phone_number
            if phone_call.call_direction == CallDirection.INBOUND
            else phone_call.caller_phone_number
        )
        patient_phone_number = (
            phone_call.caller_phone_number
            if phone_call.call_direction == CallDirection.INBOUND
            else phone_call.callee_phone_number
        )
        logger.info(
            f"Hydrate: context for call {state.call_sid}: {practice_phone_number}, {patient_phone_number}"
        )

        # if this is a telederm call, we need to fetch the practice info and patient info in parallel
        if practice_phone_number == TELEDERM_PHONE_NUMBER:
            logger.info(
                f"Hydrate: context for call {state.call_sid}: is a telederm call"
            )
            patient_task = asyncio.to_thread(
                get_patient_by_phone_number, patient_phone_number
            )
            practice_task = asyncio.to_thread(
                get_practice_info, practice_phone_number=practice_phone_number
            )
            patient, practice_info = await asyncio.gather(patient_task, practice_task)
            state.patient = patient
            state.practice_info = practice_info
            logger.info(
                f"Hydrate: context for call {state.call_sid}: {state.patient}, {state.practice_info}"
            )

        # if not a telederm call, we only need to fetch the practice info
        else:
            practice_task = asyncio.to_thread(
                get_practice_info, practice_phone_number=practice_phone_number
            )
            practice_info = await practice_task
            state.practice_info = practice_info

        # Update OpenAI session with practice-specific config and extra instructions
        if not state.phone_call.instructions and state.patient:
            logger.info(
                f"Hydrate: Adding extra extra instructions for call since we have patient info for {state.call_sid}"
            )
            extra_instructions = (
                f"When the patient ask personal information"
                + "(e.g. appointment details, reschedule, cancel, schedule,etc.)"
                + f"you should ask for the patient's and and confirm it is {state.patient.first_name} {state.patient.last_name}."
            )
        else:
            logger.info(f"Hydrate: No extra instructions for call {state.call_sid}")
            extra_instructions = state.phone_call.instructions

        await _setup_openai_session(
            openai_ws=openai_ws,
            practice_info=state.practice_info,
            extra_instructions=extra_instructions,
        )

        # this means it is an incoming call, send a generic greeting from the practice
        if state.phone_call.call_direction == CallDirection.INBOUND:
            logger.info(
                f"Hydrate: Sending initial conversation item for call {state.call_sid}"
            )
            await _send_initial_conversation_item(
                openai_ws=openai_ws,
                greeting_text="Greet the user with self introduction. Ask how you can be helpful.",
            )

    except Exception as exc:
        logger.error(
            f"Error hydrating context or updating session: {exc}", exc_info=True
        )


async def _send_initial_conversation_item(
    openai_ws: WebSocket, greeting_text: str
) -> None:
    """Kick-off the conversation (AI speaks first).
    Args:
        openai_ws (WebSocket): The OpenAI websocket connection.
    """

    logger.info(f"Send initial conversation item: {greeting_text}")

    await openai_ws.send(
        json.dumps(
            {
                "type": "conversation.item.create",
                "item": {
                    "type": "message",
                    "role": "user",
                    "content": [
                        {
                            "type": "input_text",
                            "text": greeting_text,
                        }
                    ],
                },
            }
        )
    )
    await openai_ws.send(json.dumps({"type": "response.create"}))


async def _handle_return_tool_call_result(
    openai_ws: WebSocket, tool_call_id: str, tool_call_result: str
) -> None:
    """Send tool call result back to OpenAI.
    Args:
        openai_ws (WebSocket): The OpenAI websocket connection.
        tool_call_id (str): The ID of the tool call.
        tool_call_result (str): The result of the tool call.
    """

    await openai_ws.send(
        json.dumps(
            {
                "type": "conversation.item.create",
                "item": {
                    "type": "function_call_output",
                    "call_id": tool_call_id,
                    "output": json.dumps(tool_call_result),
                },
            }
        )
    )
    await openai_ws.send(json.dumps({"type": "response.create"}))


async def _receive_from_twilio(
    twilio_ws: WebSocket, openai_ws: WebSocket, state: VoiceSessionState
) -> None:
    """Forward μ-law audio payloads from Twilio to OpenAI.
    Args:
        twilio_ws (WebSocket): The Twilio websocket connection.
        openai_ws (WebSocket): The OpenAI websocket connection.
        state (VoiceSessionState): The state of the voice session.
    """

    try:
        async for raw in twilio_ws.iter_text():
            evt = json.loads(raw)
            etype = evt.get("event")

            if etype == "media" and openai_ws.close_code is None:
                state.latest_media_timestamp = int(evt["media"]["timestamp"])

                # Forward caller audio to OpenAI only AFTER the assistant greeting is done.
                if state.is_greeting_done:
                    await openai_ws.send(
                        json.dumps(
                            {
                                "type": "input_audio_buffer.append",
                                "audio": evt["media"]["payload"],
                            }
                        )
                    )
                else:
                    logger.info(
                        "Assistant greeting not done; not forwarding caller audio to OpenAI"
                    )

            elif etype == "mark" and state.mark_queue:
                # Twilio acknowledged last mark – pop from queue
                state.mark_queue.pop(0)

    except (WebSocketDisconnect, ConnectionClosed) as exc:
        logger.info(f"Twilio websocket disconnected: {exc}")
        # Ensure both connections are closed
        await _close_both_connections(twilio_ws, openai_ws, state)
        raise  # Re-raise to stop the other task
    except Exception as exc:
        logger.error(f"Error in _receive_from_twilio: {exc}", exc_info=True)
        # Ensure both connections are closed on any error
        await _close_both_connections(twilio_ws, openai_ws, state)
        raise  # Re-raise to stop the other task


async def _forward_openai_to_twilio(
    twilio_ws: WebSocket, openai_ws: WebSocket, state: VoiceSessionState
) -> None:
    """Forward OpenAI audio/data downstream to Twilio Media Stream.
    Args:
        twilio_ws (WebSocket): The Twilio websocket connection.
        openai_ws (WebSocket): The OpenAI websocket connection.
        state (VoiceSessionState): The state of the voice session.
    """

    try:
        async for raw in openai_ws:
            msg = json.loads(raw)
            mtype = msg.get("type")

            # Log interesting events for debugging
            if mtype in OPENAI_EVENT_TYPES_TO_LOG:
                logger.info(f"OpenAI event {mtype}: {msg}")

            # Assistant audio done – set greeting done flag (after 4 seconds)
            # and enable Twilio audio forwarding.
            # This ensures agent doesnt not interrupt itself in the begining of the call.
            # Note: Call ending is now handled by the parallel monitoring thread
            if mtype == "response.audio.done":
                logger.info("Assistant audio done")
                if not state.is_greeting_done:
                    logger.info("Assistant greeting not done; sleeping for 4 seconds")
                    if (
                        state.phone_call
                        and state.phone_call.call_direction == CallDirection.INBOUND
                    ):
                        await asyncio.sleep(4)
                    state.is_greeting_done = True
                    logger.info(
                        "Assistant greeting completed; enabling Twilio audio forwarding."
                    )

            # Assistant audio → Twilio
            if mtype == "response.audio.delta":
                payload = base64.b64encode(base64.b64decode(msg["delta"])).decode()
                await twilio_ws.send_json(
                    {
                        "event": "media",
                        "streamSid": state.stream_sid,
                        "media": {"payload": payload},
                    }
                )

                # Update last sound timestamp when sending assistant audio
                state.last_sound_timestamp = time.time()

                # Keep bookkeeping for potential truncation
                if state.response_start_timestamp_twilio is None:
                    state.response_start_timestamp_twilio = state.latest_media_timestamp
                if msg.get("item_id"):
                    state.last_assistant_item = msg["item_id"]

                await _send_mark_event(twilio_ws, state)

            elif mtype == "conversation.item.input_audio_transcription.delta":
                # Update last sound timestamp when receiving user audio
                state.last_sound_timestamp = time.time()

            # User transcript (Whisper) → persist to DB
            elif (
                mtype == "conversation.item.input_audio_transcription.completed"
                and msg.get("transcript")
                and state.phone_call
            ):
                user_transcript = msg["transcript"]

                phone_call_transcript_segment = PhoneCallTranscriptSegment(
                    call_id=state.call_sid,
                    text=user_transcript,
                    segment_start_time=get_current_utc_datetime_str(),
                    segment_end_time=get_current_utc_datetime_str(),
                    speaker_phone_number=(
                        state.phone_call.caller_phone_number
                        if state.phone_call.call_direction == CallDirection.INBOUND
                        else state.phone_call.callee_phone_number
                    ),
                )
                enqueue_phone_call_transcript_segment(phone_call_transcript_segment)

            # Assistant audio done – set greeting done flag (after 4 seconds)
            # and enable Twilio audio forwarding.
            # This ensures agent doesnt not interrupt itself in the begining of the call.
            elif mtype == "response.audio.done":
                logger.info("Assistant audio done")
                if not state.is_greeting_done:
                    logger.info("Assistant greeting not done; sleeping for 4 seconds")
                    if (
                        state.phone_call
                        and state.phone_call.call_direction == CallDirection.INBOUND
                    ):
                        await asyncio.sleep(4)
                    state.is_greeting_done = True
                    logger.info(
                        "Assistant greeting completed; enabling Twilio audio forwarding."
                    )

            # Assistant response done – capture transcript & tool calls
            elif mtype == "response.done":
                response = msg.get("response", {})

                # Extract and persist assistant transcript
                for item in response.get("output", []):
                    if (
                        item.get("type") == "message"
                        and item.get("role") == "assistant"
                    ):
                        for content in item.get("content", []):
                            if (
                                content.get("type") == "audio"
                                and "transcript" in content
                            ):
                                agent_transcript = content["transcript"]

                                phone_call_transcript_segment = PhoneCallTranscriptSegment(
                                    call_id=state.call_sid,
                                    text=agent_transcript,
                                    segment_start_time=get_current_utc_datetime_str(),
                                    segment_end_time=get_current_utc_datetime_str(),
                                    speaker_phone_number=(
                                        state.phone_call.callee_phone_number
                                        if state.phone_call.call_direction
                                        == CallDirection.INBOUND
                                        else state.phone_call.caller_phone_number
                                    ),
                                )
                                enqueue_phone_call_transcript_segment(
                                    phone_call_transcript_segment
                                )

                    # Handle potential tool calls
                    if item.get("type") == "function_call":
                        try:
                            logger.info(
                                f"Handling tool call: {item.get('name')}, {item.get('arguments')}"
                            )
                            tool_call_result = handle_tool_call(
                                tool_call_name=item.get("name"),
                                tool_call_args=json.loads(item.get("arguments")),
                                practice_info=state.practice_info,
                                patient=state.patient,
                            )

                            if tool_call_result == "___END_CALL___":
                                logger.info("Tool call requested call termination")
                                state.is_call_done = True

                            elif tool_call_result == "___VOICEMAIL_DETECTED___":
                                logger.info("Tool call requested voicemail detection")
                                await _close_both_connections(
                                    twilio_ws, openai_ws, state
                                )

                            elif tool_call_result:
                                await _handle_return_tool_call_result(
                                    openai_ws=openai_ws,
                                    tool_call_id=item.get("call_id"),
                                    tool_call_result=tool_call_result,
                                )
                        except Exception as exc:
                            logger.exception(f"Error handling tool call: {exc}")

            # Caller starts talking while assistant is speaking
            elif (
                mtype == "input_audio_buffer.speech_started"
                and state.last_assistant_item
            ):
                await _handle_speech_started_event(twilio_ws, openai_ws, state)

    except (WebSocketDisconnect, ConnectionClosed) as exc:
        logger.info(f"OpenAI or Twilio websocket disconnected: {exc}")
        # Ensure both connections are closed
        await _close_both_connections(twilio_ws, openai_ws, state)
        raise  # Re-raise to stop the other task
    except Exception as exc:
        logger.error(f"Error in _forward_openai_to_twilio: {exc}", exc_info=True)
        # Ensure both connections are closed on any error
        await _close_both_connections(twilio_ws, openai_ws, state)
        raise  # Re-raise to stop the other task


@app.websocket("/voice/voice")
async def voice_ws(ws: WebSocket):
    """High-level orchestrator for the /voice websocket.
    Args:
        ws (WebSocket): The websocket connection.
    """

    logger.info("/voice WebSocket connect request")
    logger.info(f"WebSocket request headers: {dict(ws.headers)}")
    logger.info(f"WebSocket request query params: {dict(ws.query_params)}")

    if not OPENAI_API_KEY:
        logger.error("OPENAI_API_KEY missing; refusing connection")
        return

    await ws.accept()

    # Step 1: Wait for Twilio "start" event to obtain call/stream identifiers
    state = VoiceSessionState()

    try:
        async for raw in ws.iter_text():
            evt = json.loads(raw)
            if evt.get("event") == "start":
                logger.info(f"Twilio start event received: {evt}")
                state.stream_sid = evt["start"]["streamSid"]
                state.call_sid = evt["start"].get("callSid")
                state.latest_media_timestamp = 0
                state.starting_instructions = (
                    evt["start"].get("customParameters", {}).get("instructions", None)
                )
                break
    except Exception as exc:
        logger.error(f"Error waiting for Twilio start event: {exc}", exc_info=True)
        await ws.close()
        return

    # Step 2: Connect to OpenAI Realtime API immediately, then hydrate context in parallel
    try:
        async with websockets.connect(
            "wss://api.openai.com/v1/realtime?model=gpt-realtime",
            additional_headers={
                "Authorization": f"Bearer {OPENAI_API_KEY}",
                "OpenAI-Beta": "realtime=v1",
            },
        ) as openai_ws:

            # Initialize session with minimal defaults to get ready fast
            await _setup_openai_session(
                openai_ws=openai_ws,
                practice_info=None,
                extra_instructions=None,
            )

            # if there are instructions, execute them immediately
            if state.starting_instructions:
                await _send_initial_conversation_item(
                    openai_ws=openai_ws,
                    greeting_text=state.starting_instructions,
                )

            # Hydrate context and update session concurrently
            hydrate_task = asyncio.create_task(
                _hydrate_context_and_update_session(openai_ws=openai_ws, state=state)
            )

            # Clear any Twilio audio frames that were buffered **before** the
            # OpenAI session became ready so they don't get forwarded.
            try:
                await ws.send_json({"event": "clear", "streamSid": state.stream_sid})
            except Exception as exc:
                logger.info(f"Unable to send initial clear event to Twilio: {exc}")

            # Start the call monitoring as a separate task
            monitor_task = asyncio.create_task(_monitor_call_end(ws, openai_ws, state))

            try:
                await asyncio.gather(
                    _receive_from_twilio(ws, openai_ws, state),
                    _forward_openai_to_twilio(ws, openai_ws, state),
                    hydrate_task,
                    return_exceptions=False,  # Let exceptions propagate to stop both tasks
                )
            except Exception as exc:
                # Connections will be cleaned up by the async context managers
                # and the individual task exception handlers
                logger.info(f"Proxy loop ended: {exc}")
            finally:
                # Clean up the monitoring task
                monitor_task.cancel()
                try:
                    await monitor_task
                except asyncio.CancelledError:
                    pass

    except Exception as exc:
        logger.error(
            f"Error connecting to OpenAI or running proxy: {exc}", exc_info=True
        )
    finally:

        try:
            # send last transcript segment signal end of phone call
            phone_call_transcript_segment = PhoneCallTranscriptSegment(
                call_id=state.call_sid,
                text=None,
                speaker_phone_number=None,
                segment_start_time=get_current_utc_datetime(),
                segment_end_time=get_current_utc_datetime(),
                is_call_done=True,
            )
            logger.info(
                f"Enqueuing last transcript segment: {phone_call_transcript_segment.model_dump_json()}"
            )
            enqueue_phone_call_transcript_segment(phone_call_transcript_segment)
        except Exception as exc:
            logger.error(
                f"Error enqueuing last transcript segment: {exc}", exc_info=True
            )

        # Ensure Twilio websocket is closed
        try:
            await ws.close()
        except Exception:
            pass
        logger.info("/voice WebSocket session ended")


@app.post("/voice/pt-engagement-demo-agent-execute")
async def pt_engagement_demo_agent_execute(
    patient_id: str,
    patient_name: str,
    patient_phone_number: str,
    patient_email: str,
) -> JSONResponse:
    """
    Initiates patient engagement demo execution and returns immediately.
    Processing happens in the background and results are saved to DynamoDB.

    Args:
        patient_id: The ID of the patient (this is the cookie of the user testing the demo)
        patient_name: The name of the patient.
        patient_phone_number: The phone number of the patient.
        patient_email: The email address of the patient.
    """

    # Return immediately with a task ID or confirmation
    task_id = str(uuid.uuid4())

    # Start background task
    asyncio.create_task(
        _process_pt_engagement_demo_background(
            task_id, patient_id, patient_name, patient_phone_number, patient_email
        )
    )

    # Return immediately with a task ID or confirmation
    return JSONResponse(
        content={
            "message": "Patient engagement demo initiated",
            "task_id": task_id,
            "status": "processing",
        }
    )


async def _process_pt_engagement_demo_background(
    task_id: str,
    patient_id: str,
    patient_name: str,
    patient_phone_number: str,
    patient_email: str,
):
    """
    Background task to process the patient engagement demo.
    Makes phone call, sends email if needed, and saves results to DynamoDB.

    Args:
        task_id: The ID of the task.
        patient_id: The ID of the patient (this is the cookie of the user testing the demo)
        patient_name: The name of the patient.
        patient_phone_number: The phone number of the patient.
        patient_email: The email address of the patient.
    """
    try:
        logger.info(f"Starting background processing for task {task_id}")

        # Make the phone call
        phone_call, transcript_segments = await run_in_threadpool(
            make_phone_call,
            TELEDERM_PHONE_NUMBER,
            patient_phone_number,
            f"""Introduce yourself as the front desk assistant for TeleDerm. Confirm you are speaking with the patient {patient_name}.
            After the callee confirms they are the patient...
            Mention that since the patient is on Acutane, they need to be seen monthly. Their last appointment was over a month ago, so they are due for their next appointment.
            Remind them that they are due for their next appointment. If you detect a voicemail, you need to call the tool call voicemail_detected RIGHT AWAY!!!.
            """,
        )

        logger.info(
            f"run_in_threadpool done running : {transcript_segments}, {phone_call.model_dump(mode='json')}"
        )

        # If call was not successful (less than 3 transcript segments), send email
        if len(transcript_segments) < 3:
            # Send email
            email = send_email(
                to_address=patient_email,
                from_name="Tele-Derm",
                subject="Your Next Appointment is Due",
                body=f"""Hi {patient_name},
This is a friendly reminder that you're due for your next appointment. Please visit your patient portal to schedule your appointment at your convenience.

We look forward to seeing you soon!

Best regards,
Tele-Derm""",
            )

            # Save email to DynamoDB
            message = Message.from_email(
                email=email, patient_id=patient_id, is_read=False
            )
            await _save_message_to_db(message)
            logger.info(f"Email message saved for task {task_id}")

        logger.info(f"Background processing completed for task {task_id}")

    except Exception as exc:
        logger.error(
            f"Error in background processing for task {task_id}: {exc}", exc_info=True
        )


async def _format_and_save_demo_phone_call(
    phone_call: PhoneCall,
    transcript_segments: list[PhoneCallTranscriptSegment],
) -> PhoneCallFrontEnd:
    """
    Takes a phone call and transcript segments, formats them into a PhoneCallFrontEnd object, and saves it to DynamoDB.
    Args:
        phone_call: The phone call object.
        transcript_segments: The list of transcript segments.
    Returns:
        PhoneCallFrontEnd: The formatted phone call object.
    """

    # format the phone call direction
    if phone_call.call_direction == CallDirection.OUTBOUND_API:
        phone_call.call_direction = CallDirection.OUTBOUND

    # get patient phone number
    patient_phone_number = (
        phone_call.caller_phone_number
        if phone_call.call_direction == CallDirection.INBOUND
        else phone_call.callee_phone_number
    )

    # get the patient by the phone number
    patient = get_patient_by_phone_number(patient_phone_number)

    # caller and callee names
    if phone_call.call_direction == CallDirection.INBOUND:
        caller_name = f"{patient.first_name} {patient.last_name}"
        callee_name = "TeleDerm Reception"
    else:
        caller_name = "TeleDerm Reception"
        callee_name = f"{patient.first_name} {patient.last_name}"

    # make frontend phone call object
    frontend_phone_call = PhoneCallFrontEnd.from_phone_call(
        phone_call=phone_call,
        transcript_segments=transcript_segments,
        caller_name=caller_name,
        callee_name=callee_name,
        patient_id=patient.patient_id,
        is_read=False,
    )

    logger.info(
        f"complete frontend_phone_call: {frontend_phone_call.model_dump(mode='json')}"
    )

    # if the call was not successful (less than 3 transcript segments), set the call status to missed
    if (
        phone_call.call_direction == CallDirection.OUTBOUND
        and len(transcript_segments) < 3
    ):
        frontend_phone_call.call_status = CallStatus.MISSED
        frontend_phone_call.transcript = []
        frontend_phone_call.call_end_time = None

    # save to DB
    await _save_phone_call_to_db(frontend_phone_call)

    # log execution of phone call agent
    _log_phone_call_agent_execution(
        phone_call=phone_call,
        transcript_segments=transcript_segments,
        patient=patient,
    )

    return frontend_phone_call


def _log_phone_call_agent_execution(
    phone_call: PhoneCall,
    transcript_segments: list[PhoneCallTranscriptSegment],
    patient: Patient | None = None,
) -> None:
    """
    Log the execution of a phone call agent when a call is completed.
    Args:
        phone_call: The completed phone call object.
        transcript_segments: The transcript segments from the call.
        patient: The patient involved in the call, if available.
    """
    # TODO HACK FIXME: hardcoded phone call agent ID for now
    PHONE_CALL_AGENT_ID = "c55e8d8c-bef9-4443-84b4-5cc9722339b8"
    try:
        # create execution log object
        ai_agent_execution_log = AIAgentExecutionLog(
            ai_agent_id=PHONE_CALL_AGENT_ID,
            user_id=patient.patient_id if patient else None,
            log_type=AIAgentLogType.EXECUTION,
            start_time=phone_call.call_start_time,
            end_time=phone_call.call_end_time,
            status=ExecutionStatus.COMPLETED,
            execution_logs={
                "call_sid": phone_call.call_id,
                "call_direction": phone_call.call_direction.value,
                "caller_phone_number": phone_call.caller_phone_number,
                "callee_phone_number": phone_call.callee_phone_number,
                "transcript_segments_count": len(transcript_segments),
                "completion_datetime": get_current_utc_datetime_str(),
                "practice_phone_number": (
                    phone_call.callee_phone_number
                    if phone_call.call_direction == CallDirection.INBOUND
                    else phone_call.caller_phone_number
                ),
                "patient_phone_number": (
                    phone_call.caller_phone_number
                    if phone_call.call_direction == CallDirection.INBOUND
                    else phone_call.callee_phone_number
                ),
                "has_instructions": bool(phone_call.instructions),
                "transcript_available": len(transcript_segments) > 0,
            },
            error=None,  # no error for successful completion
        )

        # POST to DynamoDB via Lambda
        response = invoke_lambda_with_event(
            function_name="ai_agent_log_POST_create",
            method="POST",
            body=ai_agent_execution_log.model_dump(mode="json"),
        )
        logger.info(f"ai_agent_log_POST_create POST response: {response}")

        logger.info(
            f"Phone call agent execution logged: {ai_agent_execution_log.ai_agent_log_id}"
        )

    except Exception as exc:
        logger.error(f"Error logging phone call agent execution: {exc}", exc_info=True)
