"""Fail-closed errors raised by the model service."""

from __future__ import annotations


class ModelServiceError(Exception):
    """Base error; messages are generic and never carry user data."""


class ConfigError(ModelServiceError):
    """Invalid or missing model-service configuration."""


class UnsafeRequestError(ConfigError):
    """A local model request would leak identifiers or raw personal data."""


class RequestError(ModelServiceError):
    """Malformed or unsupported wire request."""


class OutputError(ModelServiceError):
    """Model output is not valid JSON or violates the exact contract."""


class UpstreamFailure(ModelServiceError):
    """Ollama failed, returned an error, or produced invalid transport output."""


class UpstreamTimeout(ModelServiceError):
    """The Ollama request exceeded its configured timeout."""
