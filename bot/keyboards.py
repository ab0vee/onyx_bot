from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from .catalog import SERVICES


class ServiceButton(CallbackData, prefix="service"):
    action: str
    service_id: int


class LeadButton(CallbackData, prefix="lead"):
    action: str
    lead_id: int


class WorkButton(CallbackData, prefix="work"):
    action: str
    work_id: int


def button(label, data):
    return InlineKeyboardButton(
        text=label, callback_data=data.pack() if isinstance(data, CallbackData) else data
    )


def keyboard(*rows):
    return InlineKeyboardMarkup(inline_keyboard=list(rows))


def main_menu():
    return keyboard(
        [button("📝 Оставить заявку", "catalog:apply")],
        [button("🧽 Услуги", "catalog:view"), button("📸 Наши работы", WorkButton(action="next", work_id=0))],
        [button("📍 Мы на карте", "location"), button("📞 Контакты", "contacts")],
    )


def service_menu(action, back="menu"):
    return keyboard(
        *([button(name, ServiceButton(action=action, service_id=service_id))]
          for service_id, name in SERVICES.items()),
        [button("Назад", back)],
    )
