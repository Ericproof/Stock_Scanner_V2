"""Top-level backend package for the US Stock Scanner application.

Exposes the core `UptrendConfig` domain configuration model at package level.
"""

from .domain.models import UptrendConfig

__all__ = ["UptrendConfig"]
