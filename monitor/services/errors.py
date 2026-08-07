class ServiceError(Exception):
    """Base error for an expected business failure."""


class NotFoundError(ServiceError):
    pass


class ConflictError(ServiceError):
    pass


class ValidationError(ServiceError):
    pass

