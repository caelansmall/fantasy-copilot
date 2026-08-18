class FantasyCopilotError(Exception):
    """Base application error."""


class NotFoundError(FantasyCopilotError):
    pass


class ForbiddenError(FantasyCopilotError):
    pass


class ConflictError(FantasyCopilotError):
    pass


class AuthError(FantasyCopilotError):
    pass
