"""Public API for cross-origin access.

A plugin whose browser client is served from another origin than Sparkth contributes the origins
it trusts with ``CORS_ORIGIN_SOURCES.add_item(self, source)``, where ``source`` is an async
function returning a set of origins such as ``https://apps.example.com``. A source that cannot
answer raises ``OriginSourceUnavailable``, and its plugin then trusts no origin until it can.
Call ``invalidate_allowed_origins`` after changing what the source returns.
"""

from sparkth.core.cors import CORS_ORIGIN_SOURCES, OriginSource, OriginSourceUnavailable, invalidate_allowed_origins

__all__ = ["CORS_ORIGIN_SOURCES", "OriginSource", "OriginSourceUnavailable", "invalidate_allowed_origins"]
