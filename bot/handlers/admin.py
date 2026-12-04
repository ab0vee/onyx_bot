from aiogram import F, Router
from aiogram.filters import Command, Filter
from aiogram.fsm.context import FSMContext
from aiogram.types import ReplyKeyboardRemove

from ..config import Config
from ..db import Database
from ..keyboards import LeadButton, WorkButton, button, keyboard

router = Router()
router.message.filter(F.chat.type == "private")
router.callback_query.filter(F.message.chat.type == "private")

STATUS = {
    "new": "Новая",
    "working": "В работе",
    "agreed": "Визит согласован",
    "unreachable": "Не дозвонились",
}

ADMIN_INTRO = (
    "Краткая инструкция\n\n"
    "1. Откройте «Заявки» или уведомление о новой заявке и нажмите «Взять в работу».\n"
    "2. Позвоните клиенту по номеру из заявки. Отметьте «Визит согласован» "
    "или «Не дозвонились».\n"
    "3. После визита откройте согласованную заявку и нажмите «Завершить заявку». "
    "Любой администратор может удалить заявку в любом статусе. Для этого нажмите "
    "«Удалить заявку» и подтвердите.\n"
    "4. В «Добавить работу» выберите услугу, добавьте описание и фото «до» и «после», "
    "затем нажмите «Опубликовать». В разделе «Работы портфолио» можно скрыть работу "
    "или удалить её с подтверждением."
)


class IsAdmin(Filter):
    async def __call__(self, event, config: Config) -> bool:
        return event.from_user.id in config.admin_ids


def admin_menu():
    return keyboard(
        [button("📋 Заявки", LeadButton(action="list", lead_id=0))],
        [button("📸 Добавить работу", "work-admin:add")],
        [button("🖼️ Работы портфолио", WorkButton(action="manage", work_id=0))],
        [button("❔ Краткая справка", "admin:help")],
    )


@router.message(Command("admin"))
async def open_admin(message, state: FSMContext, config: Config, db: Database):
    admin_id = message.from_user.id
    if admin_id not in config.admin_ids:
        await message.answer("У вас нет доступа к админке.")
        return
    was_filling_form = await state.get_state() is not None
    await state.clear()
    if was_filling_form:
        await message.answer("Форма закрыта.", reply_markup=ReplyKeyboardRemove())
    if db.admin_has_seen_intro(admin_id):
        await message.answer("🛠 Панель Onyx Detail", reply_markup=admin_menu())
        return
    await message.answer(ADMIN_INTRO, reply_markup=admin_menu())
    db.mark_admin_intro_seen(admin_id)


@router.callback_query(F.data == "admin:menu", IsAdmin())
async def back_to_admin(callback, state: FSMContext):
    await callback.answer()
    await state.clear()
    await callback.message.answer("🛠 Панель Onyx Detail", reply_markup=admin_menu())


@router.callback_query(F.data == "admin:help", IsAdmin())
async def admin_help(callback):
    await callback.answer()
    await callback.message.answer(ADMIN_INTRO, reply_markup=admin_menu())


def status_label(lead):
    return "Завершена" if lead["completed_at"] else STATUS[lead["status"]]


def lead_text(lead):
    username = lead["client_username"]
    telegram = f"@{username}" if username else "юзернейм не указан"
    text = (
        f"Заявка №{lead['id']}\n"
        f"Статус — {status_label(lead)}\n"
        f"Клиент — {lead['client_name']}\nTelegram — {telegram}\nТелефон — {lead['phone']}\n"
        f"Автомобиль — {lead['car']}\nУслуга — {lead['service']}"
    )
    if lead["assignee_name"]:
        text += f"\nОтветственный — {lead['assignee_name']}"
    return text


def lead_buttons(lead, admin_id):
    lead_id = lead["id"]
    rows = []
    if not lead["completed_at"] and lead["status"] == "agreed" and lead["assignee_id"] == admin_id:
        rows.append([button("Завершить заявку", LeadButton(action="complete", lead_id=lead_id))])
    if lead["status"] in {"new", "unreachable"}:
        rows.append([button("Взять в работу", LeadButton(action="claim", lead_id=lead_id))])
    if lead["status"] == "working" and lead["assignee_id"] == admin_id:
        rows.extend([
            [button("Визит согласован", LeadButton(action="agreed", lead_id=lead_id))],
            [button("Не дозвонились", LeadButton(action="unreachable", lead_id=lead_id))],
        ])
    rows.append([button("Удалить заявку", LeadButton(action="delete", lead_id=lead_id))])
    rows.append([button("📋 Заявки", LeadButton(action="list", lead_id=0))])
    return keyboard(*rows)


@router.callback_query(LeadButton.filter(F.action == "list"), IsAdmin())
async def list_leads(callback, callback_data: LeadButton, state: FSMContext, db: Database):
    await callback.answer()
    await state.clear()
    leads = db.leads(callback_data.lead_id or None)
    rows = [
        [button(
            f"№{lead['id']} · {status_label(lead)} · {lead['car'][:28]}",
            LeadButton(action="open", lead_id=lead["id"]),
        )]
        for lead in leads[:8]
    ]
    if len(leads) > 8:
        rows.append([button("Ещё заявки", LeadButton(action="list", lead_id=leads[7]["id"]))])
    if callback_data.lead_id:
        rows.append([button("К новым заявкам", LeadButton(action="list", lead_id=0))])
    rows.append([button("В админку", "admin:menu")])
    await callback.message.answer(
        "Заявки" if leads else "Заявок пока нет.", reply_markup=keyboard(*rows)
    )


@router.callback_query(LeadButton.filter(F.action.in_({"delete", "confirm_delete"})), IsAdmin())
async def delete_lead(callback, callback_data: LeadButton, db: Database):
    lead_id = callback_data.lead_id
    if callback_data.action == "delete":
        if db.lead(lead_id) is None:
            await callback.answer("Заявка уже удалена.", show_alert=True)
            return
        await callback.answer()
        await callback.message.edit_text(
            f"Удалить заявку №{lead_id} из базы? Восстановить её через бота нельзя.",
            reply_markup=keyboard(
                [button("Да, удалить", LeadButton(action="confirm_delete", lead_id=lead_id))],
                [button("Отмена", LeadButton(action="cancel_delete", lead_id=lead_id))],
            ),
        )
        return
    deleted = db.delete_lead(lead_id)
    await callback.answer()
    await callback.message.edit_text(
        f"Заявка №{lead_id} удалена." if deleted else "Заявка уже удалена.",
        reply_markup=keyboard([button("📋 Заявки", LeadButton(action="list", lead_id=0))]),
    )


@router.callback_query(LeadButton.filter(F.action.in_({"open", "claim", "agreed", "unreachable", "complete", "cancel_delete"})), IsAdmin())
async def manage_lead(callback, callback_data: LeadButton, db: Database):
    action = callback_data.action
    lead_id = callback_data.lead_id
    admin = callback.from_user
    answer = None
    if action == "complete" and not db.complete_lead(lead_id, admin.id):
        answer = "Завершить согласованную заявку может её ответственный."
    if action == "claim":
        if not db.claim(lead_id, admin.id, admin.full_name):
            answer = "Заявка уже обработана или у неё есть ответственный."
    elif action in {"agreed", "unreachable"}:
        if not db.resolve(lead_id, admin.id, action):
            answer = "Статус может изменить ответственный по заявке в работе."
    lead = db.lead(lead_id)
    if lead is None:
        await callback.answer("Заявка не найдена.", show_alert=True)
        return
    await callback.answer(answer, show_alert=bool(answer))
    markup = lead_buttons(lead, admin.id)
    if action == "open":
        await callback.message.answer(lead_text(lead), reply_markup=markup)
    elif callback.message.text != lead_text(lead) or callback.message.reply_markup != markup:
        await callback.message.edit_text(lead_text(lead), reply_markup=markup)
