from .base import Provider, ProviderError, RouteResult


def get_provider(name: str, **kwargs) -> Provider:
    if name == "tomtom":
        from .tomtom import TomTomProvider
        return TomTomProvider()
    if name == "google":
        from .google import GoogleProvider
        return GoogleProvider()
    if name == "mock":
        from .mock import MockProvider
        return MockProvider(**kwargs)
    raise ProviderError(f"unknown provider {name!r} (use tomtom, google or mock)")


__all__ = ["Provider", "ProviderError", "RouteResult", "get_provider"]
