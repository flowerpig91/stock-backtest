"""Expected AI Coach failures; provider details never leave this boundary."""


class AICoachError(Exception):
    code = "AI_COACH_UNAVAILABLE"
    status_code = 503


class AICoachDisabledError(AICoachError):
    code = "AI_COACH_DISABLED"


class AICoachConfigurationError(AICoachError):
    code = "AI_COACH_UNAVAILABLE"


class AICoachTimeoutError(AICoachError):
    code = "AI_COACH_TIMEOUT"
    status_code = 504


class AICoachProviderError(AICoachError):
    code = "AI_COACH_UNAVAILABLE"


class AICoachInvalidResponseError(AICoachError):
    code = "AI_COACH_INVALID_RESPONSE"
    status_code = 502


class AICoachContextError(AICoachError):
    code = "AI_COACH_CONTEXT_UNAVAILABLE"
