import asyncio
import logging
import sys
from pathlib import Path

from aiogram import Bot, Dispatcher, Router
from aiogram.fsm.storage.memory import SimpleEventIsolation
from aiogram.types import BotCommand, BotCommandScopeAllPrivateChats, MenuButtonCommands
from aiogram.utils.token import TokenValidationError

if __name__ == "__main__" and not __package__:
    # Give relative imports their package context when an editor runs this file directly.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = "bot"

from .config import Config
from .db import Database
from .handlers import admin, client, portfolio
from .notifications import run_notifications

logger = logging.getLogger(__name__)

PRIVATE_COMMANDS = [
    BotCommand(command="start", description="🏠 Главное меню"),
    BotCommand(command="apply", description="📝 Оставить заявку"),
    BotCommand(command="services", description="🧽 Услуги"),
    BotCommand(command="works", description="📸 Наши работы"),
    BotCommand(command="map", description="📍 Мы на карте"),
    BotCommand(command="contacts", description="📞 Контакты"),
]


async def configure_menu(bot: Bot):
    await bot.set_my_commands(PRIVATE_COMMANDS, scope=BotCommandScopeAllPrivateChats())
    await bot.set_chat_menu_button(menu_button=MenuButtonCommands())


def create_dispatcher():
    dispatcher = Dispatcher(events_isolation=SimpleEventIsolation())
    dispatcher.startup.register(configure_menu)
    fallback = Router()

    @fallback.callback_query()
    async def unavailable(callback):
        await callback.answer("Действие недоступно.", show_alert=True)

    dispatcher.include_routers(admin.router, client.router, portfolio.router, fallback)
    return dispatcher


async def main():
    try:
        config = Config.load()
        bot = Bot(config.token)
    except TokenValidationError:
        raise SystemExit("Проверьте BOT_TOKEN в .env.") from None
    except ValueError as error:
        raise SystemExit(str(error)) from None
    if not config.admin_ids:
        logger.warning("ADMIN_IDS пуст. Настройте получателей, чтобы открыть приём заявок.")
    db = Database(config.db_path)
    db.initialize()
    dispatcher = create_dispatcher()
    async with bot:
        async with asyncio.TaskGroup() as tasks:
            worker = tasks.create_task(run_notifications(bot, db, config.admin_ids))
            try:
                await dispatcher.start_polling(
                    bot, config=config, db=db, close_bot_session=False, handle_as_tasks=False
                )
            finally:
                worker.cancel()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    asyncio.run(main())
