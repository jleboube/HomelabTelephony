import uuid
from datetime import datetime
from pydantic import BaseModel, Field, field_validator
from data_models.enums import CallDirection, CallStatus
from data_models.validators import VectorlyBaseModel
from utils.phone_call_utils import format_us_phone_number
from utils.time_utils import get_current_utc_datetime_str


class PhoneCallInstructions(VectorlyBaseModel):
    """
    Represents the instructions for a phone call.
    """

    instructions_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    instructions: str | None = None


class PhoneCall(VectorlyBaseModel):
    """
    Represents a phone call.

    Attributes:
        call_id: The unique identifier for the call.
        caller_phone_number: The phone number of the caller.
        callee_phone_number: The phone number of the callee.
        call_status: The status of the call.
        call_start_time: The time the call started.
        call_end_time: The time the call ended.
        recording_id: The unique identifier for the recording. # TODO: add recording model after enabling Twilio recording
    """

    call_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    caller_phone_number: str
    callee_phone_number: str
    call_status: CallStatus
    call_start_time: datetime | None = None
    call_end_time: datetime | None = None
    recording_id: str | None = None
    call_direction: CallDirection
    instructions: str | None = None

    @field_validator("caller_phone_number", "callee_phone_number")
    def validate_numbers(cls, v: str) -> str:
        """
        Validates and formats a US phone number.
        """
        return format_us_phone_number(v)

    def is_done(self) -> bool:
        """
        Returns True if the call is completed.
        """
        return self.call_status in [
            CallStatus.COMPLETED,
            CallStatus.FAILED,
            CallStatus.CANCELED,
            CallStatus.NO_ANSWER,
            CallStatus.BUSY,
        ]


class PhoneCallTranscriptSegment(VectorlyBaseModel):
    """
    Represents a segment of a call transcript.

    Attributes:
        segment_id: The unique identifier for the segment.
        call_id: The unique identifier for the call.
        segment_start_time: The time the segment started.
        segment_end_time: The time the segment ended.
        speaker_phone_number: The phone number of the speaker.
        text: The text of the segment.
        is_call_done: Whether the transcription is done.
    """

    segment_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    call_id: str
    segment_start_time: datetime
    segment_end_time: datetime
    speaker_phone_number: str | None = None
    text: str | None = None
    is_call_done: bool = False

    @field_validator("speaker_phone_number")
    def validate_speaker_phone_number(cls, v: str) -> str:
        """
        Validates and formats a US phone number.
        """
        if v is not None:
            return format_us_phone_number(v)
        else:
            return None


class TwilioCallWebhook(BaseModel):
    """
    Represents a Twilio call webhook.

    Attributes:
        called: The phone number of the called party.
        to_state: The state of the called party.
        caller_country: The country of the caller.
        direction: The direction of the call.
        caller_state: The state of the caller.
        to_zip: The zip code of the called party.
        stir_status: The status of the call.
        call_sid: The unique identifier for the call.
        to: The phone number of the called party.
        caller_zip: The zip code of the caller.
        to_country: The country of the called party.
        stir_verstat: The verification status of the call.
        called_zip: The zip code of the called party.
        api_version: The version of the API.
        called_city: The city of the called party.
        call_status: The status of the call.
        from_: The phone number of the caller.
        account_sid: The unique identifier for the account.
        called_country: The country of the called party.
        caller_city: The city of the caller.
        to_city: The city of the called party.
        from_country: The country of the caller.
        caller: The phone number of the caller.
        from_city: The city of the caller.
        called_state: The state of the called party.
        from_zip: The zip code of the caller.
        from_state: The state of the caller.
    """

    called: str = Field(..., alias="Called")
    to_state: str = Field(..., alias="ToState")
    caller_country: str = Field(..., alias="CallerCountry")
    direction: str = Field(..., alias="Direction")
    caller_state: str | None = Field(None, alias="CallerState")
    to_zip: str | None = Field(None, alias="ToZip")
    stir_status: str | None = Field(None, alias="StirStatus")
    call_sid: str = Field(..., alias="CallSid")
    to: str = Field(..., alias="To")
    caller_zip: str | None = Field(None, alias="CallerZip")
    to_country: str = Field(..., alias="ToCountry")
    stir_verstat: str | None = Field(None, alias="StirVerstat")
    called_zip: str | None = Field(None, alias="CalledZip")
    api_version: str = Field(..., alias="ApiVersion")
    called_city: str | None = Field(None, alias="CalledCity")
    call_status: str = Field(..., alias="CallStatus")
    from_: str = Field(..., alias="From")
    account_sid: str = Field(..., alias="AccountSid")
    called_country: str = Field(..., alias="CalledCountry")
    caller_city: str | None = Field(None, alias="CallerCity")
    to_city: str | None = Field(None, alias="ToCity")
    from_country: str = Field(..., alias="FromCountry")
    caller: str = Field(..., alias="Caller")
    from_city: str | None = Field(None, alias="FromCity")
    called_state: str | None = Field(None, alias="CalledState")
    from_zip: str | None = Field(None, alias="FromZip")
    from_state: str | None = Field(None, alias="FromState")

    class Config:
        populate_by_name = True

    def to_phone_call(self) -> PhoneCall:
        """
        Convert the Twilio call webhook to a PhoneCall object.
        If the call is in progress (or ringing), set the call start time.
        If the call is completed, set the call end time.

        Returns:
            PhoneCall: The PhoneCall object.
        """

        phone_call = PhoneCall(
            call_id=self.call_sid,
            caller_phone_number=self.from_,
            callee_phone_number=self.to,
            call_status=CallStatus(self.call_status),
            call_direction=CallDirection(self.direction),
            call_start_time=(
                get_current_utc_datetime_str()
                if self.call_status
                in [
                    CallStatus.IN_PROGRESS,
                    CallStatus.RINGING,
                ]  # TODO: FIGURE OUT HOW TO GET in-progress status from twilio
                else None
            ),  # if the call is in progress, set the call start time
        )

        return phone_call
