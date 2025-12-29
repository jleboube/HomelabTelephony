"""
src/utils/auth_utils/twilio_request_utils.py

Utilities for authenticating Twilio webhook requests and signing voice stream tokens.
"""

import base64
import hashlib
import hmac
import json
import time

from fastapi import Request, HTTPException
from twilio.request_validator import RequestValidator
from twilio.rest import Client

from config import Config
from data_models.phone_call import TwilioCallWebhook
from utils.logger import logger
from utils.phone_call_utils import format_us_phone_number
from data_models.enums import CallStatus


# Constants _______________________________________________________________________________________

STREAM_SECRET = Config.VOICE_STREAM_SECRET  # internal HMAC key for voice stream tokens
STREAM_TTL_SECONDS = Config.VOICE_STREAM_TTL  # token expiry (default 5 minutes)
TWILIO_AUTH_TOKEN = Config.TWILIO_AUTH_TOKEN
TWILIO_ACCOUNT_SID = Config.TWILIO_ACCOUNT_SID

if not TWILIO_AUTH_TOKEN:
    logger.error(
        "TWILIO_AUTH_TOKEN not set; cannot validate Twilio signatures or make calls."
    )
    raise RuntimeError(
        "TWILIO_AUTH_TOKEN not set; cannot validate Twilio signatures or make calls."
    )

if not TWILIO_ACCOUNT_SID:
    logger.error("TWILIO_ACCOUNT_SID not set; cannot make calls.")
    raise RuntimeError("TWILIO_ACCOUNT_SID not set; cannot make calls.")

TWILIO_CLIENT = Client(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN)

validator = RequestValidator(TWILIO_AUTH_TOKEN)


# Signing + verification logic for /voice WebSocket ________________________________________________


def sign_call_sid(call_sid: str) -> str:
    """
    Create a short-lived signed token from the given Twilio Call SID.
    Args:
        call_sid (str): Twilio Call SID (unique per call).
    Returns:
        str: A base64-encoded string with embedded HMAC signature.
    """
    token_data = {"sid": call_sid, "exp": time.time() + STREAM_TTL_SECONDS}

    # serialize JSON with no extra whitespace
    payload_bytes = json.dumps(token_data, separators=(",", ":")).encode("utf-8")

    # sign payload with HMAC using internal secret
    signature_bytes = hmac.new(
        STREAM_SECRET.encode("utf-8"), payload_bytes, hashlib.sha256
    ).digest()

    # combine and base64 encode the payload and signature
    signed_token_bytes = payload_bytes + b"." + signature_bytes
    signed_token = base64.urlsafe_b64encode(signed_token_bytes).decode("utf-8")

    return signed_token


def verify_token(token: str) -> str | None:
    """
    Validate the signed token passed to the /voice WebSocket.
    Args:
        token (str): Base64-encoded payload.signature string.
    Returns:
        str | None: Twilio Call SID if valid; None if invalid or expired.
    """
    try:
        decoded = base64.urlsafe_b64decode(token.encode("utf-8"))
        payload_bytes, sig_bytes = decoded.rsplit(b".", 1)

        expected_sig = hmac.new(
            STREAM_SECRET.encode("utf-8"), payload_bytes, hashlib.sha256
        ).digest()

        if not hmac.compare_digest(sig_bytes, expected_sig):
            return None

        payload = json.loads(payload_bytes)

        if payload.get("exp", 0) < time.time():
            return None

        return payload.get("sid")

    except Exception as e:
        logger.exception(f"Error verifying voice stream token: {e}")
        return None


# Twilio webhook verification ______________________________________________________________________


async def verify_twilio_request(request: Request) -> TwilioCallWebhook:
    """
    Raise 403 if the request is not signed by Twilio.
    Args:
        request (Request): The incoming FastAPI request.
    Returns:
        TwilioCallWebhook: The Twilio call webhook data.
    Raises:
        HTTPException: If the request signature is missing or invalid.
    """
    # get the full URL from the request
    scheme = request.headers.get("x-forwarded-proto", "https")
    host = request.headers.get("host")
    url = f"{scheme}://{host}{request.url.path}"

    # get the signature from the request headers
    signature = request.headers.get("X-Twilio-Signature", "")

    # get the parameters from the request
    if request.method == "POST":
        form_data = await request.form()
        params = dict(form_data)
    else:
        params = dict(request.query_params)

    logger.info(f"params: {params}")
    logger.info(f"signature: {signature}")
    logger.info(f"url: {url}")

    if not validator.validate(url, params, signature):
        logger.error(f"Invalid Twilio signature for request: {url}")
        raise HTTPException(status_code=403, detail="Invalid Twilio signature")

    return TwilioCallWebhook(**params)


def make_twilio_call(
    caller_phone_number: str,
    callee_phone_number: str,
    twiml_url: str,
    status_callback_url: str,
) -> str:
    """
    Make a Twilio call and return the Call object.
    Args:
        from_number (str): The phone number to call from.
        to_number (str): The phone number to call to.
        twiml_url (str): The URL to send TwiML to.
        status_callback_url (str): The URL to send status updates to.
    """
    # format/validate U.S. phone numbers
    caller_phone_number = format_us_phone_number(caller_phone_number)
    callee_phone_number = format_us_phone_number(callee_phone_number)

    # validate caller and callee phone numbers are different
    if caller_phone_number == callee_phone_number:
        raise ValueError("Caller and callee phone numbers cannot be the same")

    # Create call via Twilio REST API
    try:
        call = TWILIO_CLIENT.calls.create(
            url=twiml_url,
            to=callee_phone_number,
            from_=caller_phone_number,
            status_callback=status_callback_url,
            status_callback_method="POST",
            status_callback_event=list(CallStatus),
            # machine_detection="Enable",
            # async_amd=True,
        )
        logger.info(f"Call created: {call.sid}")
        return call.sid
    except Exception as e:
        logger.error(
            f"Error placing call from {caller_phone_number} to {callee_phone_number}: {e}"
        )
        raise e
