"""Log completed operations from the older admin interfaces."""
from uuid import uuid4

from loguru import logger

from bot.database import crud
from bot.database.models import AdminEvent


async def record_admin(actor: str | int, action: str, details: str):
    web = isinstance(actor, str)
    try:
        async with crud.async_session() as db, db.begin():
            db.add(AdminEvent(
                request_id=str(uuid4()), admin_id=0 if web else actor, action=action,
                details=f"Веб · {actor} · {details}" if web else f"Бот · {details}",
                result="Выполнено",
            ))
    except Exception:
        # The operation already succeeded. Never encourage a second grant.
        logger.exception("Could not save admin event {}", action)
