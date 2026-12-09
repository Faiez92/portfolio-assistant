"""Input moderation via Mistral's moderation API.

Only categories listed in ``MODERATION_BLOCKED_CATEGORIES`` block a question;
others (e.g. ``pii``, ``financial``) commonly fire on legitimate recruiter
questions and are ignored. If the moderation call fails for any reason the
question is allowed through (fail open) and a warning is logged.
"""

from __future__ import annotations

import logging
from typing import Any, Literal

from app.config import Settings, get_settings
from app.llm.client import build_sdk_client, describe_error

logger = logging.getLogger(__name__)

ModerationOutcome = Literal["ok", "flagged", "error"]


class Moderator:
    def __init__(self, settings: Settings | None = None, sdk_client: Any | None = None) -> None:
        self._settings = settings or get_settings()
        self._sdk = sdk_client
        self._blocked = set(self._settings.moderation_blocked_categories)

    @property
    def sdk(self) -> Any:
        if self._sdk is None:
            self._sdk = build_sdk_client(self._settings, self._settings.moderation_timeout_s)
        return self._sdk

    def check(self, text: str) -> ModerationOutcome:
        try:
            response = self.sdk.classifiers.moderate(
                model=self._settings.moderation_model, inputs=[text]
            )
            categories: dict[str, bool] = response.results[0].categories or {}
        except Exception as exc:
            logger.warning(
                "Moderation failed; failing open", extra={"error": describe_error(exc)}
            )
            return "error"
        hits = sorted(c for c, flagged in categories.items() if flagged and c in self._blocked)
        if hits:
            logger.info("Question blocked by moderation", extra={"categories": hits})
            return "flagged"
        return "ok"
