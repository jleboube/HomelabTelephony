"""
src/data_models/enums.py

Enums for the data models.
"""

from enum import StrEnum


# Stage-related enums ____________________________________________________________________________


class DeploymentStage(StrEnum):
    """
    Represents the stage of the application.
    """

    PRODUCTION = "production"
    BETA = "beta"
    SANDBOX = "sandbox"
    LOCALHOST = "localhost"


# Chat thread-related enums _______________________________________________________________________


class ChatThreadStatus(StrEnum):
    """
    Represents the status of a chat thread.
    """

    ACTIVE = "active"
    ARCHIVED = "archived"


# Chat-related enums ______________________________________________________________________________


class ChatRole(StrEnum):
    """
    Represents the role of a chat message sender.
    Attributes:
        USER (str): The user who is sending the chat message.
        AI (str): The AI assistant who is sending the chat message.
        SYSTEM (str): The system who is sending the chat message.
    """

    USER = "user"
    AI = "ai"
    SYSTEM = "system"


class ChatRequestType(StrEnum):
    """
    Represents the type of chat request.
    Attributes:
        GENERAL (str): The chat request is a general chat request.
        BUILD_AGENT (str): The chat request is a build agent request.
        EDIT_AGENT (str): The chat request is an edit agent request.
        EXECUTE_AGENT (str): The chat request is an execute agent request.
    """

    GENERAL = "general"
    BUILD_AGENT = "build_agent"
    EDIT_AGENT = "edit_agent"
    EXECUTE_AGENT = "execute_agent"


class ChatState(StrEnum):
    """
    Represents the state of a chat.
    Attributes:
        BUILD_AGENT_DEFINITION (str): The state of the chat when the AI is building an agent definition.
        EDIT_AGENT_DEFINITION (str): The state of the chat when the AI is editing an agent definition.
        OTHER (str): The state of the chat when the user is in an some other state.
    """

    MISSING_INFO_COLLECTION = "missing_info_collection"
    BUILD_AGENT_DEFINITION = "build_agent_definition"
    EDIT_AGENT_DEFINITION = "edit_agent_definition"
    OTHER = "other"


# Chat web agent-related enums ____________________________________________________________________


class AgentState(StrEnum):
    """
    Represents the state of the agent; what the agent is doing to accomplish the user's request.
    Attributes:
        SEARCHING_INTERNET: The agent is searching the internet for providers.
    """

    SEARCHING_INTERNET = "searching_internet"
    BUILDING_AGENT = "building_agent"
    EDITING_AGENT = "editing_agent"
    OTHER = "other"


# Email agent-related enums _______________________________________________________________________


class AgentActionReviewStatus(StrEnum):
    """
    Represents the status of an agent action review.
    """

    PENDING = "pending"
    MODIFIED_AND_PENDING = "modified_and_pending"
    APPROVED = "approved"
    AUTO_APPROVED = "auto_approved"
    APPROVED_WITH_MODIFICATIONS = "approved_with_modifications"
    REJECTED = "rejected"
    AUTO_REJECTED = "auto_rejected"

    def is_approved(self) -> bool:
        """
        Returns True if the review status is approved.
        """
        return self in {
            self.APPROVED,
            self.AUTO_APPROVED,
            self.APPROVED_WITH_MODIFICATIONS,
        }


# User-related enums ______________________________________________________________________________


class Gender(StrEnum):
    """
    Represents the gender of a person.
    """

    MALE = "MALE"
    FEMALE = "FEMALE"
    OTHER = "OTHER"


class UserStatus(StrEnum):
    """
    Represents the status of a user.
    """

    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
    DELETED = "DELETED"


class RelationshipToPatient(StrEnum):
    """
    Represents the relationship of a user to a patient.
    """

    # Direct self
    SELF = "SELF"

    # Nuclear family and direct dependents
    SPOUSE = "SPOUSE"
    LIFEPARTNER = "LIFEPARTNER"
    SIGNIFICANT_OTHER = "SIGNIFICANT_OTHER"
    CHILD = "CHILD"
    STEP_CHILD = "STEP_CHILD"
    FOSTER_CHILD = "FOSTER_CHILD"
    HANDICAPPED_DEPENDENT = "HANDICAPPED_DEPENDENT"
    CHILD_WHERE_INSURED_HAS_NO_FINANCIAL_RESPONSIBILITY = (
        "CHILD_WHERE_INSURED_HAS_NO_FINANCIAL_RESPONSIBILITY"
    )
    DEPENDENT_OF_MINOR_DEPENDENT = "DEPENDENT_OF_MINOR_DEPENDENT"
    MOTHER = "MOTHER"
    FATHER = "FATHER"

    # Extended family
    GRANDPARENT = "GRANDPARENT"
    GRANDCHILD = "GRANDCHILD"
    NEPHEW_OR_NIECE = "NEPHEW_OR_NIECE"

    # Legal/guardian roles
    WARD_OF_THE_COURT = "WARD_OF_THE_COURT"
    EMANCIPATED_MINOR = "EMANCIPATED_MINOR"
    SPONSORED_DEPENDENT = "SPONSORED_DEPENDENT"

    # Miscellaneous legal/medical roles
    ORGAN_DONOR = "ORGAN_DONOR"
    CADAVER_DONOR = "CADAVER_DONOR"
    INJURED_PLAINTIFF = "INJURED_PLAINTIFF"
    EMPLOYEE = "EMPLOYEE"

    # Fallbacks
    OTHER = "OTHER"
    UNKNOWN = "UNKNOWN"


# Coverage-related enums __________________________________________________________________________


class CoverageStatus(StrEnum):
    """
    Represents the status of a Coverage resource.
    """

    ACTIVE = "active"
    CANCELLED = "cancelled"
    DRAFT = "draft"
    ENTERED_IN_ERROR = "entered-in-error"


# Appointment-related enums _______________________________________________________________________


class AppointmentStatus(StrEnum):
    """
    Represents the status of an appointment.
    Attributes:
        SCHEDULED (str): The appointment is scheduled.
        CANCELLED (str): The appointment is cancelled.
        COMPLETED (str): The appointment is completed.
        NO_SHOW (str): The appointment was missed.
    """

    SCHEDULED = "scheduled"
    CANCELLED = "cancelled"
    COMPLETED = "completed"
    NO_SHOW = "no_show"
    # TODO: consider adding "REQUESTED" status (TBD based on email agent module)


class AppointmentBookingRequestStatus(StrEnum):
    """
    Represents the status of an appointment booking request.
    (e.g. a user asks to help with findng a provider and getting an appointment)
    """

    PENDING = "pending"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class AppointmentBookingAttemptStatus(StrEnum):
    """
    Represents the status of an appointment booking attempt.
    (e.g. status of a specific attempt to book an appointment)
    """

    REQUIRES_ACTION = "requires_action"
    NOT_ATTEMPTED = "not_attempted"
    REQUESTED = "requested"
    CONFIRMED = "confirmed"
    DECLINED = "declined"
    CANCELED = "canceled"

    def is_closed(self) -> bool:
        """
        Returns True if the status represents a final/closed state.
        Closed states are: CONFIRMED, DECLINED, and CANCELED.
        """
        return self in {self.CONFIRMED, self.DECLINED, self.CANCELED}


class AppointmentBookingAttemptType(StrEnum):
    """
    Represents the type of appointment booking attempt.
    """

    EMAIL = "email"


# Email-related enums _____________________________________________________________________________


class EmailProcessingRoute(StrEnum):
    """
    Represents the route of an email processing attempt.
    """

    IGNORE = "ignore"
    APPOINTMENT_BOOKING = "appointment_booking"


class EmailProcessingAttemptStatus(StrEnum):
    """
    Represents the status of an email processing attempt.
    """

    PENDING = "pending"
    COMPLETED = "completed"
    FAILED = "failed"


class AgentActionType(StrEnum):
    """
    Represents the type of agent action.
    """

    SEND_EMAIL = "send_email"
    CONFIRM_APPOINTMENT = "confirm_appointment"
    DECLINE_APPOINTMENT = "decline_appointment"


class AgentActionReviewStatus(StrEnum):
    """
    Represents the status of an agent action review.
    """

    PENDING = "pending"
    MODIFIED_AND_PENDING = "modified_and_pending"
    APPROVED = "approved"
    AUTO_APPROVED = "auto_approved"
    APPROVED_WITH_MODIFICATIONS = "approved_with_modifications"
    REJECTED = "rejected"
    AUTO_REJECTED = "auto_rejected"

    def is_approved(self) -> bool:
        """
        Returns True if the review status is approved.
        """
        return self in {
            self.APPROVED,
            self.AUTO_APPROVED,
            self.APPROVED_WITH_MODIFICATIONS,
        }


class AgentActionExecutionStatus(StrEnum):
    """
    Represents the status of an agent action execution.
    """

    NOT_STARTED = "not_started"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"


class CallStatus(StrEnum):
    """
    Represents the status of a call, mirroring Twilio's call status values:
    https://www.twilio.com/docs/voice/api/call-resource#call-status-values
    """

    QUEUED = "queued"
    RINGING = "ringing"
    IN_PROGRESS = "in-progress"
    COMPLETED = "completed"
    BUSY = "busy"
    FAILED = "failed"
    NO_ANSWER = "no-answer"
    CANCELED = "canceled"
    MISSED = "missed"  # NOTE: NOT A TWILIO STATUS (USED FOR DEMO PURPOSES)


class CallDirection(StrEnum):
    """
    Represents the direction of a call, mirroring Twilio's call direction values:
    https://www.twilio.com/docs/voice/api/call-resource
    """

    INBOUND = "inbound"
    OUTBOUND_API = "outbound-api"
    OUTBOUND = "outbound"  # NOTE: NOT A TWILIO STATUS (USED FOR DEMO PURPOSES)
