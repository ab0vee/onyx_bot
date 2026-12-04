import asyncio
import logging

from aiogram.exceptions import TelegramAPIError, TelegramRetryAfter

from .handlers.admin import lead_buttons, lead_text

log = logging.getLogger(__name__)


async def deliver_pending(bot, db, admin_ids):
    for lead in db.due_notifications(admin_ids):
        lead_id = lead["id"]
        admin_id = lead["admin_id"]
        try:
            await bot.send_message(
                admin_id, "🔔 Новая заявка на детейлинг\n\n" + lead_text(lead),
                reply_markup=lead_buttons(lead, admin_id), disable_notification=False,
            )
        except TelegramRetryAfter as error:
            db.notification_retry(lead_id, admin_id, error.retry_after)
            break
        except TelegramAPIError as error:
            delay = min(3600, 30 * 2 ** min(lead["attempts"], 7))
            log.warning("Не отправлено уведомление о заявке №%s (%s)", lead_id, type(error).__name__)
            db.notification_retry(lead_id, admin_id, delay)
        else:
            db.notification_sent(lead_id, admin_id)


async def run_notifications(bot, db, admin_ids):
    while True:
        await deliver_pending(bot, db, admin_ids)
        await asyncio.sleep(2)
