from uuid import uuid4

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InputMediaPhoto

from ..catalog import SERVICES
from ..db import Database
from ..keyboards import ServiceButton, WorkButton, button, keyboard, service_menu
from .admin import IsAdmin, admin_menu

router = Router()
router.message.filter(F.chat.type == "private")
router.callback_query.filter(F.message.chat.type == "private")


class WorkForm(StatesGroup):
    description = State()
    before_photo = State()
    after_photo = State()
    confirm = State()


async def show_photos(message, before_photo, after_photo):
    await message.answer_media_group([
        InputMediaPhoto(media=before_photo, caption="До"),
        InputMediaPhoto(media=after_photo, caption="✨ После"),
    ])


@router.callback_query(WorkButton.filter(F.action == "next"))
async def show_work(callback, callback_data: WorkButton, db: Database, state: FSMContext):
    await callback.answer()
    await state.clear()
    await send_work(callback.message, db, before=callback_data.work_id or None)


async def send_work(message, db: Database, before: int | None = None):
    works = db.works(before, limit=2)
    if not works:
        await message.answer(
            "В портфолио пока нет работ." if before is None else "Вы посмотрели все работы.",
            reply_markup=keyboard([button("В меню", "menu")]),
        )
        return
    work = works[0]
    service_id = work["service_id"]
    await show_photos(message, work["before_photo"], work["after_photo"])
    rows = [[button("📝 Оставить заявку", ServiceButton(action="apply", service_id=service_id))]]
    if len(works) > 1:
        rows.append([button("Следующая работа", WorkButton(action="next", work_id=work["id"]))])
    rows.append([button("В меню", "menu")])
    await message.answer(
        f"{SERVICES[service_id]}\n\n{work['description']}", reply_markup=keyboard(*rows)
    )


@router.callback_query(F.data == "work-admin:add", IsAdmin())
async def add_work(callback, state: FSMContext):
    await callback.answer()
    await state.clear()
    await callback.message.answer(
        "Выберите услугу для новой работы.", reply_markup=service_menu("publish", "admin:menu")
    )


@router.callback_query(ServiceButton.filter(F.action == "publish"), IsAdmin())
async def choose_work_service(callback, callback_data: ServiceButton, state: FSMContext):
    if callback_data.service_id not in SERVICES:
        await callback.answer("Услуга недоступна.", show_alert=True)
        return
    await callback.answer()
    await state.set_data({"service_id": callback_data.service_id})
    await state.set_state(WorkForm.description)
    await callback.message.answer("Введите описание работы. Можно указать автомобиль и что сделали.")


@router.message(WorkForm.description, IsAdmin())
async def collect_description(message, state: FSMContext):
    description = (message.text or "").strip()
    if not 1 <= len(description) <= 1000:
        await message.answer("Введите описание текстом, до 1000 символов.")
        return
    await state.update_data(description=description)
    await state.set_state(WorkForm.before_photo)
    await message.answer("Пришлите одно фото «до» отдельным сообщением.")


@router.message(WorkForm.before_photo, IsAdmin())
async def collect_before(message, state: FSMContext):
    if not message.photo or message.media_group_id:
        await message.answer("Пришлите одно фото «до» отдельным сообщением.")
        return
    await state.update_data(before_photo=message.photo[-1].file_id)
    await state.set_state(WorkForm.after_photo)
    await message.answer("Теперь пришлите одно фото «после».")


@router.message(WorkForm.after_photo, IsAdmin())
async def collect_after(message, state: FSMContext):
    if not message.photo or message.media_group_id:
        await message.answer("Пришлите одно фото «после» отдельным сообщением.")
        return
    key = uuid4().hex
    data = await state.update_data(after_photo=message.photo[-1].file_id, key=key)
    await state.set_state(WorkForm.confirm)
    await show_photos(message, data["before_photo"], data["after_photo"])
    await message.answer(
        f"{SERVICES[data['service_id']]}\n\n{data['description']}",
        reply_markup=keyboard(
            [button("Опубликовать", f"work-admin:publish:{key}")],
            [button("Отменить", "admin:menu")],
        ),
    )


@router.callback_query(F.data.startswith("work-admin:publish:"), IsAdmin())
async def publish_work(callback, state: FSMContext, db: Database):
    data = await state.get_data()
    if await state.get_state() != WorkForm.confirm.state or callback.data != f"work-admin:publish:{data.get('key')}":
        await callback.answer("Этот черновик уже закрыт.", show_alert=True)
        return
    work_id = db.publish_work(
        data["service_id"], data["description"], data["before_photo"], data["after_photo"]
    )
    await state.clear()
    await callback.answer()
    await callback.message.edit_reply_markup()
    await callback.message.answer(f"Работа №{work_id} опубликована.", reply_markup=admin_menu())


@router.callback_query(WorkButton.filter(F.action == "manage"), IsAdmin())
async def manage_works(callback, callback_data: WorkButton, db: Database, state: FSMContext):
    await callback.answer()
    await state.clear()
    works = db.works(callback_data.work_id or None, include_hidden=True)
    if not works:
        await callback.message.answer("Работ на этой странице нет.", reply_markup=admin_menu())
        return
    rows = []
    for work in works[:8]:
        work_id = work["id"]
        row = []
        if work["published"]:
            row.append(button(f"Скрыть №{work_id}", WorkButton(action="hide", work_id=work_id)))
        row.append(button(f"Удалить №{work_id}", WorkButton(action="delete", work_id=work_id)))
        rows.append(row)
    if len(works) > 8:
        rows.append([button("Ещё работы", WorkButton(action="manage", work_id=works[7]["id"]))])
    rows.append([button("В админку", "admin:menu")])
    lines = [
        f"№{work['id']} · {SERVICES[work['service_id']]} · {work['description'][:80]}"
        + ("" if work["published"] else " (скрыта)")
        for work in works[:8]
    ]
    await callback.message.answer("\n".join(lines), reply_markup=keyboard(*rows))


@router.callback_query(WorkButton.filter(F.action.in_({"delete", "confirm_delete", "cancel_delete"})), IsAdmin())
async def delete_work(callback, callback_data: WorkButton, db: Database):
    work_id = callback_data.work_id
    await callback.answer()
    back = keyboard([button("К списку работ", WorkButton(action="manage", work_id=0))])
    if callback_data.action == "cancel_delete":
        await callback.message.edit_text("Удаление отменено.", reply_markup=back)
        return
    if callback_data.action == "confirm_delete":
        deleted = db.delete_work(work_id)
        await callback.message.edit_text(
            f"Работа №{work_id} удалена." if deleted else "Работа уже удалена.", reply_markup=back
        )
        return
    work = db.work(work_id)
    if not work:
        await callback.message.answer("Работа уже удалена.", reply_markup=back)
        return
    await callback.message.answer(
        f"Удалить работу №{work_id} из портфолио?\n{SERVICES[work['service_id']]}\n"
        f"{work['description']}\n\nВосстановить карточку через бота нельзя.",
        reply_markup=keyboard(
            [button("Да, удалить", WorkButton(action="confirm_delete", work_id=work_id))],
            [button("Отмена", WorkButton(action="cancel_delete", work_id=work_id))],
        ),
    )


@router.callback_query(WorkButton.filter(F.action == "hide"), IsAdmin())
async def hide_work(callback, callback_data: WorkButton, db: Database):
    if not db.hide_work(callback_data.work_id):
        await callback.answer("Работа уже скрыта.", show_alert=True)
        return
    await callback.answer()
    await callback.message.edit_reply_markup()
    await callback.message.answer(
        f"Работа №{callback_data.work_id} скрыта.",
        reply_markup=keyboard([button("К списку работ", WorkButton(action="manage", work_id=0))]),
    )
