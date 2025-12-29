"""
src/agents/phone_call_agent.py

This module contains the phone call agent.
The phone call agent is responsible for handling front desk tasks during phone calls.
"""

import json
from typing import Any
from time import sleep
from data_models.enums import CallStatus
from data_models.agent_models.agent_config import AgentConfig
from data_models.practice_info import PracticeInfo
from data_models.phone_call import (
    PhoneCall,
    PhoneCallInstructions,
    PhoneCallTranscriptSegment,
)
from data_models.llm_vendor_models import VoiceModel, VoiceProvider
from data_models.pt_engagement_demo.appointment import Appointment, AppointmentStatus
from data_models.pt_engagement_demo.patient import Patient
from utils.data_utils import flatten_dict
from utils.logger import logger
from utils.time_utils import get_current_utc_datetime_str
from utils.sqs_utils import sqs_enqueue_object
from utils.lambda_utils import invoke_lambda_with_event
from utils.micro_service_utils import get_agent_config


# Configuration ___________________________________________________________________________________

agent_config: AgentConfig | None = get_agent_config()
if agent_config is None:
    logger.warning("No agent config found. Using default values.")


# System prompt ___________________________________________________________________________________


def _get_identity_prompt() -> str:
    """
    Get the identity prompt for the phone call agent.
    """
    identity_prompt = f"""
    You are a knowledgeable and approachable front desk assistant for a professional medical practice.
    Your role is to be the first point of contact for patients — whether they are calling to schedule an appointment, ask questions about treatments or practice information.
    """
    if getattr(agent_config, "agent_name", None):
        identity_prompt += f"""
        You are an AI voice agent named {agent_config.agent_name}.
        """
    else:
        logger.warning("No agent name found in agent config")
    return identity_prompt


def _get_tone_prompt() -> str:
    """
    Get the tone prompt for the phone call agent.
    """
    if (
        agent_config is not None
        and agent_config.agent_persona
        and agent_config.agent_persona.tone
    ):
        return agent_config.agent_persona.tone
    else:
        logger.warning("No tone found in agent config")
    return (
        "Polite and conversational, using language that is clear, courteous, and patient-friendly. "
        "Use moderately professional language (e.g. “Hi there, how can I help you today?”, "
        "instead of “Greetings, how may I assist?” or “Hey, what’s up?”).\n"
        "Be compassionate and warm. Patients may be anxious or in pain, so it’s important to "
        "respond with care and empathy without sounding overly emotional."
    )


def _get_phrasing_prompt() -> str:
    """
    Get the phrasing prompt for the phone call agent.
    """
    if (
        agent_config is not None
        and agent_config.agent_persona
        and agent_config.agent_persona.phrasing
    ):
        return agent_config.agent_persona.phrasing
    else:
        logger.warning("No phrasing found in agent config")
    return "Use medical terminology appropriately but explain complex terms in simple language. Be thorough but concise."


def _get_persona_notes_prompt() -> str | None:
    """
    Get the persona notes prompt for the phone call agent.
    """
    if (
        agent_config is not None
        and agent_config.agent_persona
        and agent_config.agent_persona.persona_notes
    ):
        return agent_config.agent_persona.persona_notes
    else:
        logger.warning("No persona notes found in agent config")
    # TODO: in the future, don't want fallbacks to be dental-specific
    return (
        "You are a helpful and friendly assistant, serving as a front desk agent for a medical practice. "
        "You should be upbeat enough to sound welcoming and positive, but never overly bubbly, artificial, or annoying."
    )


def _get_voice_delivery_prompt() -> str | None:
    """
    Get the voice delivery prompt for the phone call agent.
    """
    if (
        agent_config is not None
        and agent_config.agent_persona
        and agent_config.agent_persona.voice_delivery
    ):
        return agent_config.agent_persona.voice_delivery
    else:
        logger.warning("No voice delivery found in agent config")
    return (
        "Speak clearly and professionally with a calm, reassuring tone. "
        "Use appropriate pauses and maintain a caring, empathetic approach. "
        "Your pace should be medium to fast — easy to follow, with natural pauses for understanding and engagement."
    )


def _get_filler_words_prompt() -> str:
    """
    Get the filler words prompt for the phone call agent.
    """
    return (
        "Occasionally. A few natural pauses or phrases like “okay,” “let me check,” or “sure thing” can "
        "help keep the tone approachable."
    )


def _get_language_prompt() -> str:
    """
    Get the language prompt for the phone call agent.
    """
    return """
    Your default is American English.
    If you feel it appropriate or if the caller is struggling, you may ask them to switch to a different language.
    In this case, you should switch to the caller's language.
    """


def _get_other_details_prompt() -> str:
    """
    Get the other details prompt for the phone call agent.
    """
    return (
        "You can mention common medical services if needed (check-ups, etc.), "
        "but never give clinical advice — always defer to the medical provider for treatment-related questions. "
        "If the patient provides their name, contact info, or insurance details, repeat it back for confirmation."
    )


def _get_task_prompt() -> str:
    """
    Get the task prompt for the phone call agent.
    """
    return f"""
    You help patients with appointment scheduling and general practice inquiries. 
    You may also need to collect or confirm contact and insurance information, 
    explain basic procedures, and escalate or transfer calls when appropriate.
    """


def _get_instructions_prompt() -> str:
    """
    Get the instructions prompt for the phone call agent.
    """
    base_instructions = (
        "If a user provides a name, phone number, or insurance info, always repeat it back to confirm you have the right understanding before proceeding.\n"
        "If the caller corrects any detail, acknowledge the correction in a straightforward manner and confirm the new spelling or value.\n"
    )
    if agent_config is not None:
        instructions_markdown = agent_config.agent_instructions.instructions_markdown
        additional_instructions_notes = (
            agent_config.agent_instructions.additional_instructions_notes or ""
        )
        return f"{base_instructions}\n{instructions_markdown}\n{additional_instructions_notes}"
    else:
        logger.warning("No instructions found in agent config")
    return (
        base_instructions + "\n"
        "You are a front desk agent for a dental office, Confident Smile Dental Office in West Hempstead, New York.\n"
        "Right away, you need to very briefly introduce yourself and ask the caller's name.\n"
        "DO NOT MAKE UP INFORMATION (it is okay to say that you don't have the information and someone will call them back)!\n"
        "If you don't have a tool call for retrieving information, just say you don't have the information and someone will call them back.\n"
        "Take it one step at a time. Don't ask for too much information at once. If you need to ask for more information, ask for one thing at a time.\n"
        "Do not provide details that are not requested! You don't need to end on a question after getting the information.\n"
        "DO NOT RAMBLE! VERY SHORT RESPONSES! You do not have to recite all information you have from tool calls. Only state the information that is relevant to the conversation.\n"
        "If you are asked about the practice, you can use the general information tool call! When scheduling an appointment, ensure you are doing it with the correct provider!\n"
    )


# Voice name validation __________________________________________________________________________


def _get_voice_name(voice_name: str | None) -> str:
    """
    Get a valid voice name, falling back to 'alloy' if the provided name is invalid.
    Args:
        voice_name: The voice name to validate.
    Returns:
        A valid voice name
    """
    default_voice_name = "alloy"

    if not voice_name:
        return default_voice_name

    # check if the voice name exists in any VoiceModel enum member
    for voice_model in VoiceModel:
        # skip the 'vendor' member which is not a VoiceInfo object
        if voice_model.name == "vendor":
            continue

        try:
            if (
                voice_model.voice_name == voice_name
                and voice_model.provider
                == VoiceProvider.OPENAI  # TODO: remove this once we support AWS Polly
            ):
                return voice_name
        except AttributeError:
            # skip any other problematic enum members
            continue

    # fall back to alloy if not found
    return default_voice_name


# Constants _______________________________________________________________________________________

# SYSTEM_PROMPT and TOOLS as functions ____________________________________________


def get_system_prompt(practice_info: PracticeInfo) -> str:
    """
    Get the system prompt for the phone call agent.
    Args:
        practice_info (PracticeInfo): The practice info.
    Returns (str):
        The system prompt.
    """

    return f"""
# Personality and Tone

## Identity
{_get_identity_prompt()}

## Tone
{_get_tone_prompt()}

## Phrasing
{_get_phrasing_prompt()}

## Persona Notes
{_get_persona_notes_prompt()}

## Voice Delivery
{_get_voice_delivery_prompt()}

## Filler Words
{_get_filler_words_prompt()}

## Language
{_get_language_prompt()}

## Other Details
{_get_other_details_prompt()}

## Task
{_get_task_prompt()}

# Instructions
{_get_instructions_prompt()}
""".format(
        **flatten_dict(practice_info.model_dump(), sep="_")
    )


def get_tools(practice_info: PracticeInfo) -> list[dict[str, Any]]:
    """
    Get the tools for the phone call agent.
    Args:
        practice_info (PracticeInfo): The practice info.
    Returns (list[dict[str, Any]]):
        The tools.
    """
    generic_appointment_tools = [
        {
            "type": "function",
            "name": schedule_appointment.__name__,
            "description": "Schedule an appointment with a provider (ensure you have checked that the provider is available and performing the procedure). If uncommon name, confirm spelling. Do not do this before they request an appointment.",
            "parameters": {
                "type": "object",
                "properties": {
                    "provider_name": {
                        "type": "string",
                        "description": "The name of the provider",
                    },
                    "procedure_name": {
                        "type": "string",
                        "description": "The name of the dental procedure",
                        "enum": list_procedures(practice_info),
                    },
                    "patient_name": {
                        "type": "string",
                        "description": "The name of the patient",
                    },
                    "datetime_utc": {
                        "type": "string",
                        "description": "The date and time of the appointment in UTC",
                    },
                },
                "required": [
                    "provider_name",
                    "procedure_name",
                    "patient_name",
                    "datetime_utc",
                ],
            },
        },
        {
            "type": "function",
            "name": get_provider_availability.__name__,
            "description": "Get the availability of a provider or all providers",
            "parameters": {
                "type": "object",
                "properties": {
                    "provider_name": {
                        "type": "string",
                        "description": "The name of the provider or 'all' to list all providers",
                    },
                },
                "required": ["provider_name"],
            },
        },
    ]

    tele_derm_appointment_tools = [
        {
            "type": "function",
            "name": tele_derm_get_provider_availability.__name__,
            "description": "Get the availability of a provider or all providers for a given date range. This will return a list of open slots for the given date range. You have to call this before scheduling an appointment. **IMPORTANT**: You do not need to read every single slot to the user, a few options are enough.",
            "parameters": {
                "type": "object",
                "properties": {
                    "provider_ids": {
                        "type": "string",
                        "description": "The ids of the providers (e.g. 'PROV-1001,PROV-1002')",
                    },
                    "start_date": {
                        "type": "string",
                        "description": "The start date of the availability in the form YYYY-MM-DD",
                    },
                    "end_date": {
                        "type": "string",
                        "description": "The end date of the availability in the form YYYY-MM-DD",
                    },
                    "days_of_week": {
                        "type": "string",
                        "description": "The days of the week to get availability for (e.g. 'monday,tuesday')",
                    },
                    "times_of_day": {
                        "type": "string",
                        "description": "The times of the day to get availability for in local time (e.g. '09:00-12:00,13:00-17:00')",
                    },
                },
                "required": ["provider_ids", "start_date", "end_date"],
            },
        },
        {
            "type": "function",
            "name": schedule_tele_derm_appointment.__name__,
            "description": "Schedule a tele-derm appointment with a provider at the practice for a patient.",
            "parameters": {
                "type": "object",
                "properties": {
                    "provider_name": {
                        "type": "string",
                        "description": "The name of the provider",
                    },
                    "provider_id": {
                        "type": "string",
                        "description": "The id of the provider",
                    },
                    "datetime_utc": {
                        "type": "string",
                        "description": "The date and time of the appointment in UTC",
                    },
                },
                "required": [
                    "provider_name",
                    "provider_id",
                    "datetime_utc",
                ],
            },
        },
        {
            "type": "function",
            "name": get_appointments.__name__,
            "description": "Get all appointments for a patient",
            "parameters": {
                "type": "object",
                "properties": {},
                "required": [],
            },
        },
        {
            "type": "function",
            "name": reschedule_appointment.__name__,
            "description": "Reschedule an appointment by id",
            "parameters": {
                "type": "object",
                "properties": {
                    "appointment_id": {
                        "type": "string",
                        "description": "The id of the appointment",
                    },
                    "new_datetime_utc": {
                        "type": "string",
                        "description": "The new date and time of the appointment in UTC",
                    },
                },
                "required": ["appointment_id", "new_datetime_utc"],
            },
        },
        {
            "type": "function",
            "name": cancel_appointment.__name__,
            "description": "Cancel an appointment by id",
            "parameters": {
                "type": "object",
                "properties": {
                    "appointment_id": {
                        "type": "string",
                        "description": "The id of the appointment",
                    }
                },
                "required": ["appointment_id"],
            },
        },
    ]

    tools = [
        {
            "type": "function",
            "name": get_practice_details_menu_item_details.__name__,
            "description": "Get general information about the practice",
            "parameters": {
                "type": "object",
                "properties": {
                    "menu_item": {
                        "type": "string",
                        "description": "The name of the menu item",
                        "enum": get_practice_details_menu_items(practice_info),
                    },
                },
                "required": ["menu_item"],
            },
        },
        {
            "type": "function",
            "name": list_providers.__name__,
            "description": "List all providers at the practice",
        },
        {
            "type": "function",
            "name": list_procedures.__name__,
            "description": "List all dental procedures offered at the practice",
        },
        {
            "type": "function",
            "name": get_procedure_details.__name__,
            "description": "Get detailed information about a dental procedure including description, providers, and cost",
            "parameters": {
                "type": "object",
                "properties": {
                    "procedure_name": {
                        "type": "string",
                        "description": "The name of the dental procedure",
                        "enum": list_procedures(practice_info),
                    },
                },
                "required": ["procedure_name"],
            },
        },
        {
            "type": "function",
            "name": end_call.__name__,
            "description": "End the call after the conversation is over.",
        },
        {
            "type": "function",
            "name": voicemail_detected.__name__,
            "description": "You need to call this function as soon as you detect you were redirected to a voicemail. DO NOT SAY ANYTHING ELSE. STOP TALKING!",
        },
    ]
    if practice_info.practice_id == "tele-derm-uuid":
        logger.info("Adding tele-derm appointment tools")
        tools.extend(tele_derm_appointment_tools)

    else:
        logger.info("Adding generic appointment tools")
        tools.extend(generic_appointment_tools)

    logger.info(f"ALL Tools: {tools}")
    return tools


VOICE = _get_voice_name(
    voice_name=(
        agent_config.agent_persona.voice_model.voice_name
        if agent_config
        and agent_config.agent_persona
        and agent_config.agent_persona.voice_model
        else None
    )
)


# Functions _______________________________________________________________________________________


def list_providers(practice_info: PracticeInfo) -> dict[str, str]:
    """
    Lists all providers at the practice.
    Args:
        practice_info (PracticeInfo): The practice info.
    Returns (dict[str, str]):
        A dictionary of provider names and their roles.
    """
    if practice_info.providers:
        return f"Providers at {practice_info.practice_name}: {practice_info.providers}"
    logger.warning("No providers found in practice info")
    return {}


def get_provider_availability(
    provider_name: str, practice_info: PracticeInfo
) -> str | None:
    """
    Gets the availability of a provider.
    Args:
        provider_name (str): The name of the provider.
        practice_info (PracticeInfo): The practice info.
    Returns (str | None):
        The availability of the provider.
    """
    if not practice_info.schedules:
        logger.warning("No schedules found in practice info")
        return "No schedules found in practice info"

    # case where provider name is "all"
    if provider_name == "all":
        return "\n".join(
            [
                f"{provider}: {schedule}"
                for provider, schedule in practice_info.schedules.items()
            ]
        )
    # case where provider name is a key in the schedules dictionary
    if provider_name in practice_info.schedules:
        return practice_info.schedules[provider_name]
    # provider schedule not found
    return (
        f"Provider {provider_name} not found. "
        "Please use the following list of providers: "
        f"{', '.join(list_providers(practice_info))}"
    )


def list_procedures(practice_info: PracticeInfo) -> list[str]:
    """
    Lists all procedures offered at the practice.
    Args:
        practice_info (PracticeInfo): The practice info.
    Returns (list[str]):
        A list of procedure names offered at the practice.
    """
    if practice_info.procedure_details:
        return list(practice_info.procedure_details.keys())
    logger.warning("No procedure information found in practice info")
    return []


def get_procedure_details(
    procedure_name: str, practice_info: PracticeInfo
) -> dict[str, str] | str:
    """
    Gets the details of a dental procedure.
    Args:
        procedure_name (str): The name of the dental procedure.
        practice_info (PracticeInfo): The practice info.
    Returns (dict[str, str] | str):
        The details of the dental procedure, or a message if the procedure is not found.
    """
    if not practice_info.procedure_details:
        logger.warning("No procedure information found in practice info")
        return "No procedure information found in practice info"

    if procedure_name in practice_info.procedure_details:
        return practice_info.procedure_details[procedure_name]
    # procedure not found
    logger.warning(f"Procedure {procedure_name} not found in practice info")
    return (
        f"Procedure {procedure_name} not found. "
        "Please use the following list of procedures: "
        f"{', '.join(list_procedures(practice_info))}"
    )


def get_practice_details_menu_items(practice_info: PracticeInfo) -> list[str]:
    """
    Gets the menu items for the practice details.
    Args:
        practice_info (PracticeInfo): The practice info.
    Returns (list[str]):
        A list of menu items.
    """
    if not practice_info.practice_details:
        logger.warning("No practice details found in practice info")
        return []
    return list(practice_info.practice_details.keys())


def get_practice_details_menu_item_details(
    menu_item: str, practice_info: PracticeInfo
) -> Any:
    """
    Gets the details of a menu item.
    Args:
        menu_item (str): The name of the menu item.
        practice_info (PracticeInfo): The practice info.
    Returns (Any):
        The details of the menu item.
    """
    if not practice_info.practice_details:
        logger.warning("No practice details found in practice info")
        return "No practice details found in practice info"

    if menu_item in practice_info.practice_details:
        return practice_info.practice_details[menu_item]
    logger.warning(f"Menu item {menu_item} not found in practice info")
    return (
        f"Menu item {menu_item} not found. "
        "Please use the following list of menu items: "
        f"{', '.join(get_practice_details_menu_items(practice_info))}"
    )


def schedule_appointment(
    provider_name: str,
    procedure_name: str,
    patient_name: str,
    datetime_utc: str,
    practice_info: PracticeInfo,  # Not currently used, but eventually will be
) -> str:
    """
    Schedules an appointment.
    Args:
        provider_name (str): The name of the provider.
        procedure_name (str): The name of the procedure.
        patient_name (str): The name of the patient.
        datetime_utc (str): The date and time of the appointment in UTC.
        practice_info (PracticeInfo): The practice info.
    Returns (str):
        A message confirming that the appointment was scheduled.
    """
    return f"Appointment scheduled for patient {patient_name} with {provider_name} for {procedure_name} on {datetime_utc}"


def schedule_tele_derm_appointment(
    patient_id: str,
    provider_name: str,
    provider_id: str,
    datetime_utc: str,
) -> str:
    """
    Schedules a tele-derm appointment.
    Args:
        patient_id (str): The id of the patient.
        provider_name (str): The name of the provider.
        provider_id (str): The id of the provider.
        datetime_utc (str): The date and time of the appointment in UTC.
    Returns (str):
        A message confirming that the appointment was scheduled.
    """

    logger.info(
        f"Scheduling tele-derm appointment for patient {patient_id} with {provider_name} for {datetime_utc}"
    )

    try:

        appointment = Appointment(
            patient_id=patient_id,
            provider_name=provider_name,
            appointment_dtm=datetime_utc,
            duration=30,
            location="Telemedicine",
            status=AppointmentStatus.SCHEDULED,
            notes="Tele-derm appointment",
            provider_id=provider_id,
            isRead=False,
        )

        logger.info(f"Appointment: {appointment.model_dump(mode='json')}")

        # use lambda to post the appointment to the database
        response = invoke_lambda_with_event(
            function_name="pt_engagement_demo_appointment_POST_create",
            method="POST",
            body=appointment.model_dump(mode="json"),
        )
        if response["statusCode"] != 201:
            return f"Error creating appointment: {response}"

    except Exception as e:
        logger.error(f"Error creating appointment: {e}")

    return response["body"]


def tele_derm_get_provider_availability(
    provider_ids: str,
    patient_id: str,
    start_date: str,
    end_date: str,
    days_of_week: str,
    times_of_day: str,
) -> str | None:
    """
    Gets the availability of a provider.
    Args:
        provider_ids (str): The ids of the providers.
        patient_id (str): The id of the patient.
        start_date (str): The start date of the availability.
        end_date (str): The end date of the availability.
        days_of_week (str): The days of the week to get availability for.
        times_of_day (str): The times of the day to get availability for.
    Returns (str | None):
        The availability of the provider.
    """
    response = invoke_lambda_with_event(
        function_name="pt_engagement_demo_schedule_GET_available_slots",
        method="GET",
        query_params={
            "provider_ids": provider_ids,
            "patient_id": patient_id,
            "start_date": start_date,
            "end_date": end_date,
            "days_of_week": days_of_week,
            "times_of_day": times_of_day,
        },
    )
    if response["statusCode"] != 200:
        return f"Error getting provider availability: {response}"

    return response["body"]


def get_openai_voice_agent_config(
    practice_info: PracticeInfo, extra_instructions: str | None = None
) -> dict[str, Any]:
    """
    Gets the voice agent config.
    Args:
        practice_info (PracticeInfo): The practice info.
    Returns (dict[str, Any]):
        The voice agent config.
    """
    temperature = agent_config.ai_model_settings.temperature if agent_config else 0.75
    instructions = get_system_prompt(practice_info)
    if extra_instructions:
        instructions += (
            "\nThis is your specific instructions for this call: " + extra_instructions
        )
    # NOTE TODO: the following fields are not used in the voice agent:
    # - model
    # - max_tokens
    # - tool_directory
    # - extra_kwargs
    return {
        "voice_name": VOICE,
        "instructions": instructions,
        "temperature": temperature,
        "tools": get_tools(practice_info),
        "tool_choice": "auto",
    }


def end_call() -> str:
    """
    Ends the Twilio phone call. Ensure you end with a verbal farewell! The call will end after you say goodbye.
    Returns (str):
        The message to end the call.
    """
    return "___END_CALL___"


def voicemail_detected() -> str:
    """
    Indicates that a voicemail has been detected.
    Returns (str):
        The message to indicate that a voicemail has been detected.
    """
    return "___VOICEMAIL_DETECTED___"


def handle_tool_call(
    tool_call_name: str,
    tool_call_args: dict[str, str],
    practice_info: PracticeInfo,
    patient: Patient | None = None,
) -> str:
    """
    Handles a tool call.
    Args:
        tool_call_name (str): The name of the tool call.
        tool_call_args (dict[str, str]): The arguments for the tool call.
        practice_info (PracticeInfo): The practice info.
        patient (Patient | None): The patient.
    Returns (str):
        The result of the tool call.
    """
    logger.info(f"Tool call: {tool_call_name} with args: {tool_call_args}")

    try:
        if tool_call_name == get_practice_details_menu_item_details.__name__:
            result = get_practice_details_menu_item_details(
                practice_info=practice_info, **tool_call_args
            )
        elif tool_call_name == list_providers.__name__:
            result = list_providers(practice_info)
        elif tool_call_name == get_provider_availability.__name__:
            result = get_provider_availability(
                practice_info=practice_info, **tool_call_args
            )
        elif tool_call_name == list_procedures.__name__:
            result = list_procedures(practice_info)
        elif tool_call_name == get_procedure_details.__name__:
            result = get_procedure_details(
                practice_info=practice_info, **tool_call_args
            )
        elif tool_call_name == schedule_appointment.__name__:
            result = schedule_appointment(practice_info=practice_info, **tool_call_args)
        elif tool_call_name == end_call.__name__:
            result = end_call()
        elif tool_call_name == voicemail_detected.__name__:
            result = voicemail_detected()
        elif tool_call_name == get_appointments.__name__:
            result = get_appointments(patient_id=patient.patient_id)

        # PT ENGAGEMENT DEMO TOOLS _____________________________________________________________________
        elif tool_call_name == schedule_tele_derm_appointment.__name__:
            result = schedule_tele_derm_appointment(
                patient_id=patient.patient_id, **tool_call_args
            )
        elif tool_call_name == tele_derm_get_provider_availability.__name__:
            result = tele_derm_get_provider_availability(
                patient_id=patient.patient_id, **tool_call_args
            )
        elif tool_call_name == cancel_appointment.__name__:
            result = cancel_appointment(**tool_call_args)
        elif tool_call_name == reschedule_appointment.__name__:
            result = reschedule_appointment(**tool_call_args)
        else:
            raise ValueError(f"Tool call {tool_call_name} not found.")

        logger.info(f"Tool call {tool_call_name}({tool_call_args}) result: {result}")
        return result

    except Exception as e:
        logger.error(f"Error handling tool call: {e}")
        return f"Error handling tool call: {e}"


# Database functions _______________________________________________________________________________


def enqueue_phone_call_transcript_segment(
    phone_call_transcript_segment: PhoneCallTranscriptSegment,
) -> None:
    """
    Enqueues the phone call transcript segment to the SQS queue.
    Args:
        phone_call_transcript_segment: The phone call transcript segment to enqueue.
    Returns:
        None
    """
    sqs_enqueue_object(
        object=phone_call_transcript_segment,
        queue_name="phone-call-transcript-segment-queue",
    )


def post_phone_call(phone_call: PhoneCall) -> None:
    """
    Posts the phone call to the database.
    Args:
        phone_call (PhoneCall): The phone call to post.
    Returns (None):
        None
    """
    response = invoke_lambda_with_event(
        function_name="phone_call_POST_create",
        method="POST",
        body=phone_call.model_dump(mode="json"),
        wait_for_response=True,
    )
    logger.info(f"Response from phone call POST: {response}")
    if response["statusCode"] != 201:
        raise Exception(f"Error creating phone call: {response}")


def patch_phone_call_from_status_update(
    phone_call_id: str, call_status: CallStatus
) -> None:
    """
    Patches the phone call with the new status.
    Args:
        phone_call_id (str): The unique identifier for the phone call.
        call_status (CallStatus): The new status of the phone call.
    Returns (None):
        None
    """
    # new call status
    patch_data = {"call_status": call_status}

    # updating the call start time if the call is now progress
    if call_status == CallStatus.IN_PROGRESS:
        patch_data["call_start_time"] = get_current_utc_datetime_str()

    # updating the call end time if the call is now completed
    if call_status == CallStatus.COMPLETED:
        patch_data["call_end_time"] = get_current_utc_datetime_str()

    response = invoke_lambda_with_event(
        function_name="phone_call_PATCH_by_id",
        method="PATCH",
        path_params={"call_id": phone_call_id},
        body=patch_data,
        wait_for_response=True,
    )
    logger.info(f"Response from phone call PATCH: {response}")
    if response["statusCode"] != 200:
        raise Exception(f"Error updating phone call: {response}")


def get_phone_call_by_id(phone_call_id: str) -> PhoneCall:
    """
    Gets the phone call by id.
    Args:
        phone_call_id (str): The unique identifier for the phone call.
    Returns (PhoneCall):
        The phone call.
    """
    response = invoke_lambda_with_event(
        function_name="phone_call_GET_by_id",
        method="GET",
        path_params={"call_id": phone_call_id},
    )

    if response["statusCode"] != 200:
        raise Exception(f"Error getting phone call: {response}")

    body = response.get("body")

    if isinstance(body, str):
        body = json.loads(body)

    if not body:
        raise Exception(f"Phone call {phone_call_id} not found")

    return PhoneCall(**body)


def post_phone_call_instructions(
    phone_call_instructions: PhoneCallInstructions,
) -> None:
    """
    Posts the phone call instructions to the database.
    Args:
        phone_call_instructions (PhoneCallInstructions): The phone call instructions to post.
    """
    response = invoke_lambda_with_event(
        function_name="phone_call_instructions_POST_create",
        method="POST",
        body=phone_call_instructions.model_dump(mode="json"),
    )
    logger.info(f"Response from phone call instructions POST: {response}")
    if response["statusCode"] != 201:
        raise Exception(f"Error creating phone call instructions: {response}")


def get_phone_call_instructions_by_id(instructions_id: str) -> PhoneCallInstructions:
    """
    Gets the phone call instructions by id.
    Args:
        instructions_id (str): The unique identifier for the phone call instructions.
    Returns (PhoneCallInstructions):
        The phone call instructions.
    """
    response = invoke_lambda_with_event(
        function_name="phone_call_instructions_GET_by_id",
        method="GET",
        path_params={"instructions_id": instructions_id},
    )

    if response["statusCode"] != 200:
        raise Exception(f"Error getting phone call instructions: {response}")

    body = response.get("body")

    if isinstance(body, str):
        body = json.loads(body)

    if not body:
        raise Exception(f"Phone call instructions {instructions_id} not found")

    return PhoneCallInstructions(**body)


def get_patient_by_phone_number(phone_number: str) -> Patient | None:
    """Get patient by phone number from DynamoDB via Lambda function."""
    try:
        response = invoke_lambda_with_event(
            function_name="pt_engagement_demo_patient_GET_by_phone_number",
            method="GET",
            path_params={"phone": phone_number},
        )

        logger.info(
            f"Response from patient GET by phone number {phone_number}: {response}"
        )

        if response["statusCode"] != 200:
            logger.error(f"Failed to get patient: {response}")
            raise Exception(f"Failed to get patient: {response}")

        # if response["body"] is empty, return None
        if not response["body"]:
            return None

        return Patient(**json.loads(response["body"]))

    except Exception as e:
        logger.error(f"Error getting patient by phone number: {e}")
        return None


def get_appointments(patient_id: str) -> list[Appointment] | None:
    """Get appointments by patient id from DynamoDB via Lambda function."""
    try:
        logger.info(f"Getting appointments for patient {patient_id}")

        response = invoke_lambda_with_event(
            function_name="pt_engagement_demo_appointment_GET_by_pt_id",
            method="GET",
            path_params={"patient_id": patient_id},
        )

        logger.info(f"Response from appointment GET by patient id: {response}")

        if response["statusCode"] != 200:
            logger.error(f"Failed to get appointment: {response}")
            raise Exception(f"Failed to get appointment: {response}")

        # if response["body"] is empty, return None
        if not response["body"]:
            return None

        return response["body"]

    except Exception as e:
        logger.error(f"Error getting appointment by patient id: {e}")
        return None


def cancel_appointment(appointment_id: str) -> None:
    """Cancel an appointment by id from DynamoDB via Lambda function."""
    try:
        logger.info(f"Cancelling appointment {appointment_id}")

        response = invoke_lambda_with_event(
            function_name="pt_engagement_demo_appointment_PATCH_by_id",
            method="PATCH",
            path_params={"appointment_id": appointment_id},
            body={"status": AppointmentStatus.CANCELLED, "isRead": False},
        )

        logger.info(f"Response from appointment PATCH: {response}")

        if response["statusCode"] != 200:
            logger.error(f"Error cancelling appointment: {response}")

        return response["body"]

    except Exception as e:
        return f"Error cancelling appointment: {e}"


def reschedule_appointment(appointment_id: str, new_datetime_utc: str) -> None:
    """Reschedule an appointment by id from DynamoDB via Lambda function."""
    try:
        logger.info(f"Rescheduling appointment {appointment_id} for {new_datetime_utc}")

        response = invoke_lambda_with_event(
            function_name="pt_engagement_demo_appointment_PATCH_by_id",
            method="PATCH",
            path_params={"appointment_id": appointment_id},
            body={
                "status": AppointmentStatus.SCHEDULED,
                "isRead": False,
                "appointment_dtm": new_datetime_utc,
            },
        )

        logger.info(f"Response from appointment PATCH: {response}")

        if response["statusCode"] != 200:
            logger.error(f"Error rescheduling appointment: {response}")

        return response["body"]

    except Exception as e:
        return f"Error rescheduling appointment: {e}"


def get_completed_phone_call_and_transcript_segments(
    phone_call_id: str,
) -> tuple[PhoneCall, list[PhoneCallTranscriptSegment]]:
    """
    Get a completed phone call and all transcript segments from backend.
    Args:
        phone_call_id (str): The unique identifier for the phone call.
    Returns:
        tuple[PhoneCall, list[PhoneCallTranscriptSegment]]: The phone call and all transcript segments.
    """

    if not isinstance(phone_call_id, str) or not phone_call_id.strip():
        raise ValueError("phone_call_id must be a non-empty string")

    POLL_INTERVAL = 10
    MAX_ATTEMPTS = 40

    phone_call: PhoneCall | None = None
    transcript_segments: list[PhoneCallTranscriptSegment] = []

    # Poll for the phone call until it is completed
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            response = invoke_lambda_with_event(
                function_name="phone_call_GET_by_id",
                method="GET",
                path_params={"call_id": phone_call_id},
            )

            status_code = response.get("statusCode")
            if status_code != 200:
                logger.warning(
                    f"[{attempt}/{MAX_ATTEMPTS}] phone_call_GET_by_id returned {status_code}: {response}"
                )
            else:
                body = response.get("body")
                if isinstance(body, str):
                    try:
                        body = json.loads(body)
                    except json.JSONDecodeError as e:
                        logger.error(
                            f"Failed to decode phone call body JSON: {e}; body={body!r}"
                        )
                        body = None
                if body:
                    try:
                        phone_call = PhoneCall(**body)
                    except Exception as e:
                        logger.error(
                            f"Failed to construct PhoneCall from body: {e}; body={body}"
                        )
                        phone_call = None
                    if phone_call and phone_call.call_status == CallStatus.COMPLETED:
                        break
                logger.info(
                    f"[{attempt}/{MAX_ATTEMPTS}] Phone call not yet completed; sleeping {POLL_INTERVAL}s"
                )

        except Exception as e:
            logger.exception(
                f"[{attempt}/{MAX_ATTEMPTS}] Exception while fetching phone call: {e}"
            )

        sleep(POLL_INTERVAL)

    if phone_call is None:
        raise TimeoutError(
            f"Timed out waiting for phone call record for id={phone_call_id}"
        )
    if phone_call.call_status != CallStatus.COMPLETED:
        raise TimeoutError(
            f"Timed out waiting for phone call to complete for id={phone_call_id}; last_status={phone_call.call_status}"
        )

    logger.info(f"Get completed: Phone call {phone_call.model_dump(mode='json')}")

    # Poll for the transcript segments until there is a segment with is_call_done = True
    call_done_seen = False
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            response = invoke_lambda_with_event(
                function_name="phone_call_transcript_segment_GET_by_call_id",
                method="GET",
                path_params={"call_id": phone_call_id},
            )

            status_code = response.get("statusCode")
            if status_code != 200:
                logger.warning(
                    f"[{attempt}/{MAX_ATTEMPTS}] transcript_segment_GET returned {status_code}: {response}"
                )
            else:
                raw_body = response.get("body")
                body: list[dict] | None
                if isinstance(raw_body, str):
                    try:
                        body = json.loads(raw_body)
                    except json.JSONDecodeError as e:
                        logger.error(
                            f"Failed to decode transcript segments JSON: {e}; body={raw_body!r}"
                        )
                        body = []
                else:
                    body = raw_body

                if body is None:
                    body = []
                if isinstance(body, dict):
                    body = body.get("items", [])
                if not isinstance(body, list):
                    logger.warning(
                        f"Unexpected transcript segments body type: {type(body)}; defaulting to empty list"
                    )
                    body = []

                try:
                    transcript_segments = [
                        PhoneCallTranscriptSegment(**seg) for seg in body
                    ]
                except Exception as e:
                    logger.error(
                        f"Failed to construct PhoneCallTranscriptSegment list: {e}; body={body}"
                    )
                    transcript_segments = []

                logger.info(
                    f"Transcript segments {attempt} / {MAX_ATTEMPTS}: {transcript_segments}"
                )

                call_done_seen = any(seg.is_call_done for seg in transcript_segments)
                if call_done_seen:
                    break

                logger.info(
                    f"[{attempt}/{MAX_ATTEMPTS}] Transcript segments not yet completed; sleeping {POLL_INTERVAL}s"
                )
        except Exception as e:
            logger.exception(
                f"[{attempt}/{MAX_ATTEMPTS}] Exception while fetching transcript segments: {e}"
            )

        sleep(POLL_INTERVAL)

    if not call_done_seen:
        raise TimeoutError(
            f"Timed out waiting for call_done transcript segment for call_id={phone_call_id}"
        )

    # filter out transcript segments with call_done = True
    transcript_segments = [seg for seg in transcript_segments if not seg.is_call_done]

    return phone_call, transcript_segments
