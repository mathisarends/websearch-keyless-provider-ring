class ProviderError(Exception):
    pass


class ProviderUnavailableError(ProviderError):
    def __init__(self, reason: str, *, retry_after: float | None = None) -> None:
        super().__init__(reason)
        self.retry_after = retry_after


class RequestRejectedError(ProviderError):
    pass


class CircuitOpenError(ProviderError):
    pass


class AllProvidersUnavailableError(ProviderError):
    pass
