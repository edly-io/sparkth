import base64
import hashlib
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy.exc import IntegrityError
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.audit import record_event
from sparkth.lib.audit.events import AuditChange, AuditOutcome, AuditTarget
from sparkth.lib.log import get_logger
from sparkth.lib.settings import get_settings
from sparkth.plugins.slack.audit import SLACK_WORKSPACE_TARGET, SlackConnectedAuditEvent, SlackDisconnectedAuditEvent
from sparkth.plugins.slack.exceptions import WorkspaceAlreadyConnectedError
from sparkth.plugins.slack.models import SlackWorkspace

logger = get_logger(__name__)


@lru_cache
def _get_fernet() -> Fernet:
    key = hashlib.sha256(get_settings().SECRET_KEY.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt_token(token: str) -> str:
    return _get_fernet().encrypt(token.encode()).decode()


def decrypt_token(encrypted: str) -> str:
    try:
        return _get_fernet().decrypt(encrypted.encode()).decode()
    except InvalidToken as exc:
        raise ValueError("Failed to decrypt Slack bot token") from exc


def _create_audit_snapshot(workspace: SlackWorkspace) -> dict[str, str]:
    return {"team_id": workspace.team_id, "bot_user_id": workspace.bot_user_id}


def get_workspace_service() -> "WorkspaceService":
    """FastAPI dependency that returns a WorkspaceService."""
    return WorkspaceService()


class WorkspaceService:
    """Handles persistence of Slack workspace connections in the database."""

    async def save(
        self,
        session: AsyncSession,
        user_id: int,
        team_id: str,
        team_name: str,
        bot_token: str,
        bot_user_id: str,
    ) -> SlackWorkspace:
        """Connect a workspace to the instance and record ``slack.connected``.

        The audit row commits atomically with the workspace (fail-closed).

        Raises:
            WorkspaceAlreadyConnectedError: A workspace is already connected.
        """
        # ponytail: check-then-insert, so two different teams connected at the same instant both pass;
        # add a one-active-row constraint if that ever happens.
        if await self.get_connected_or_none(session):
            logger.warning(
                "User %d tried to connect Slack workspace %s while one is already connected", user_id, team_id
            )
            raise WorkspaceAlreadyConnectedError()
        workspace = SlackWorkspace(
            user_id=user_id,
            team_id=team_id,
            team_name=team_name,
            bot_token_encrypted=encrypt_token(bot_token),
            bot_user_id=bot_user_id,
        )
        try:
            async with session.begin_nested():
                session.add(workspace)
                await session.flush()
                await record_event(
                    session,
                    SlackConnectedAuditEvent(
                        outcome=AuditOutcome.SUCCESS,
                        target=AuditTarget(type=SLACK_WORKSPACE_TARGET, id=str(workspace.id)),
                        change=AuditChange(new=_create_audit_snapshot(workspace)),
                    ),
                )
        except IntegrityError:
            existing_for_team = (
                await session.exec(
                    select(SlackWorkspace).where(
                        SlackWorkspace.team_id == team_id,
                        col(SlackWorkspace.is_deleted).is_(False),
                    )
                )
            ).first()
            if existing_for_team:
                logger.warning(
                    "User %d tried to connect Slack workspace %s, which is already connected", user_id, team_id
                )
                raise WorkspaceAlreadyConnectedError()

            logger.error(
                "Unexpected IntegrityError saving workspace for user=%d team=%s",
                user_id,
                team_id,
                exc_info=True,
            )
            raise

        await session.commit()
        await session.refresh(workspace)
        return workspace

    async def get_connected_or_none(self, session: AsyncSession) -> SlackWorkspace | None:
        """Return the workspace connected to the instance, whoever connected it."""
        return (
            await session.exec(
                select(SlackWorkspace)
                .where(
                    col(SlackWorkspace.is_active).is_(True),
                    col(SlackWorkspace.is_deleted).is_(False),
                )
                .order_by(col(SlackWorkspace.id))
            )
        ).first()

    async def get(self, session: AsyncSession, user_id: int) -> SlackWorkspace | None:
        return (
            await session.exec(
                select(SlackWorkspace).where(
                    SlackWorkspace.user_id == user_id,
                    col(SlackWorkspace.is_active).is_(True),
                    col(SlackWorkspace.is_deleted).is_(False),
                )
            )
        ).first()

    async def get_by_team(self, session: AsyncSession, team_id: str) -> SlackWorkspace | None:
        return (
            await session.exec(
                select(SlackWorkspace).where(
                    SlackWorkspace.team_id == team_id,
                    col(SlackWorkspace.is_active).is_(True),
                    col(SlackWorkspace.is_deleted).is_(False),
                )
            )
        ).first()

    async def delete(self, session: AsyncSession, workspace: SlackWorkspace) -> None:
        """Soft-delete the workspace and record ``slack.disconnected``.

        The audit row commits atomically with the deletion (fail-closed).
        """
        workspace.soft_delete()
        workspace.is_active = False
        session.add(workspace)
        await record_event(
            session,
            SlackDisconnectedAuditEvent(
                outcome=AuditOutcome.SUCCESS,
                target=AuditTarget(type=SLACK_WORKSPACE_TARGET, id=str(workspace.id)),
                change=AuditChange(old=_create_audit_snapshot(workspace)),
            ),
        )
        await session.commit()
