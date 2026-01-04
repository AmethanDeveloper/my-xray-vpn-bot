import asyncio
import logging
import json
from datetime import datetime, timedelta

from aiogram import Dispatcher, Router, F, Bot
from aiogram.types import Message, CallbackQuery, LabeledPrice, PreCheckoutQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.utils.keyboard import InlineKeyboardBuilder

# Импорты из локальных файлов
from config import config
from database import (
    StaticProfile, get_user, create_user, update_subscription,
    get_all_users, create_static_profile, get_static_profiles,
    User, Session, get_user_stats as db_user_stats
)
from functions import (
    create_vless_profile, delete_client_by_email, generate_vless_url,
    get_user_stats, create_static_client, get_global_stats, get_online_users
)

logger = logging.getLogger(__name__)
router = Router()
MAX_MESSAGE_LENGTH = 4096

class AdminStates(StatesGroup):
    ADD_TIME = State()
    REMOVE_TIME = State()
    CREATE_STATIC_PROFILE = State()
    SEND_MESSAGE = State()
    ADD_TIME_USER = State()
    REMOVE_TIME_USER = State()
    ADD_TIME_AMOUNT = State()
    REMOVE_TIME_AMOUNT = State()
    SEND_MESSAGE_TARGET = State()

def safe_json_loads(data, default=None):
    """Безопасная загрузка JSON"""
    if not data:
        return default
    try:
        return json.loads(data)
    except Exception:
        return default

async def show_menu(bot: Bot, chat_id: int, message_id: int = None):
    """Функция для отображения меню MontanaVPN"""
    user = await get_user(chat_id)
    if not user:
        return

    # Проверяем статус подписки
    is_active = user.subscription_end > datetime.utcnow()
    status = "✅ Активна" if is_active else "❌ Не активна"
    expire_date = user.subscription_end.strftime("%d.%m.%Y %H:%M")
    
    text = (
        f"<b>👤 Личный кабинет</b>\n\n"
        f"🆔 ID: <code>{user.telegram_id}</code>\n"
        f"👤 Имя: {user.full_name}\n"
        f"📅 Статус подписки: {status}\n"
        f"⏳ Истекает: <code>{expire_date}</code>\n\n"
        f"<i>Выберите действие ниже:</i>"
    )

    builder = InlineKeyboardBuilder()
    
    # 1. Кнопка Купить
    builder.button(text="💎 Купить подписку", callback_data="renew_sub")
    
    # 2. УМНАЯ ЛОГИКА (Тест или Ключ)
    if is_active:
        # Если подписка активна -> Кнопка получения ключа
        builder.button(text="🚀 Получить ключ", callback_data="connect")
    elif not user.vless_profile_data:
        # Если подписки нет И ключа нет (новичок) -> Кнопка Теста
        builder.button(text="⏳ Тест 24 часа", callback_data="get_trial")
    
    # 3. Инструкция
    builder.button(text="📚 Инструкция", url="https://telegra.ph/Podklyuchenie-k-MontanaVPN-01-02")
    
    # 4. Статистика
    builder.button(text="📊 Статистика", callback_data="stats")
    
    # 5. Поддержка
    builder.button(text="🆘 Поддержка", url="https://t.me/AntonioMontana8888")

    if user.is_admin:
        builder.button(text="⚠️ Админ. меню", callback_data="admin_menu")

    # Сетка кнопок: 1, 1, 2, 1
    builder.adjust(1, 1, 2, 1)

    if message_id:
        await bot.edit_message_text(chat_id=chat_id, message_id=message_id, text=text, reply_markup=builder.as_markup(), parse_mode='HTML')
    else:
        await bot.send_message(chat_id=chat_id, text=text, reply_markup=builder.as_markup(), parse_mode='HTML')

@router.message(Command("start"))
async def start_cmd(message: Message, bot: Bot):
    logger.info(f"ℹ️  Start command from {message.from_user.id}")
    user = await get_user(message.from_user.id)

    # Обновляем данные пользователя если они изменились
    update_data = {}
    if user:
        if user.full_name != message.from_user.full_name:
            update_data["full_name"] = message.from_user.full_name
        if user.username != message.from_user.username:
            update_data["username"] = message.from_user.username
    else:
        is_admin = message.from_user.id in config.ADMINS
        user = await create_user(
            telegram_id=message.from_user.id,
            full_name=message.from_user.full_name,
            username=message.from_user.username,
            is_admin=is_admin
        )
        # Приветствие
        await message.answer(
            f"<b>Добро пожаловать в MontanaVPN!</b> 🚀\n\n"
            f"Мы рады видеть вас! Здесь вы можете получить быстрый и безопасный доступ в интернет.\n\n"
            f"🛡 <b>Почему мы:</b>\n"
            f"• Высокая скорость до 1 Гбит/с\n"
            f"• Полная анонимность\n"
            f"• Одно приложение Hiddify для всех устройств\n\n"
            f"👇 <i>Нажмите меню ниже для управления:</i>",
            parse_mode='HTML'
        )
        await asyncio.sleep(1)

    # Обновляем данные если есть изменения
    if update_data:
        with Session() as session:
            db_user = session.query(User).get(user.id)
            for key, value in update_data.items():
                setattr(db_user, key, value)
            session.commit()
        logger.info(f"🔄 Updated user data: {message.from_user.id}")

    await show_menu(bot, message.from_user.id)

@router.message(Command("menu"))
async def menu_cmd(message: Message, bot: Bot):
    user = await get_user(message.from_user.id)
    if not user:
        await start_cmd(message, bot)
        return
    await show_menu(bot, message.from_user.id)

@router.callback_query(F.data == "renew_sub")
async def renew_subscription(callback: CallbackQuery):
    builder = InlineKeyboardBuilder()
    
    for months in sorted(config.PRICES.keys()):
        price_info = config.PRICES[months]
        final_price = config.calculate_price(months)
        
        discount_text = ""
        if price_info["discount_percent"] > 0:
            discount_text = f" (-{price_info['discount_percent']}%)"
        
        button_text = f"{months} мес. - {final_price} руб.{discount_text}"
        builder.button(text=button_text, callback_data=f"pay_{months}")

    builder.button(text="⬅️ Назад", callback_data="back_to_menu")
    builder.adjust(1)

    await callback.message.edit_text(
        "💎 <b>Выберите период подписки:</b>\n\n"
        "<i>Чем больше период, тем выгоднее цена!</i>",
        reply_markup=builder.as_markup(),
        parse_mode='HTML'
    )

@router.callback_query(F.data.startswith("pay_"))
async def process_payment(callback: CallbackQuery, bot: Bot):
    await callback.answer()
    try:
        months = int(callback.data.split("_")[1])
        if months not in config.PRICES:
            await callback.message.answer("❌ Неверный период подписки")
            return

        final_price = config.calculate_price(months)
        suffix = "месяц" if months == 1 else "месяца" if months in (2, 3, 4) else "месяцев"
        
        prices = [LabeledPrice(label=f"VPN подписка на {months} мес.", amount=final_price * 100)]
        
        if config.PAYMENT_TOKEN:
            await bot.send_invoice(
                chat_id=callback.from_user.id,
                title=f"VPN подписка на {months} месяцев",
                description=f"Доступ к VPN сервису на {months} {suffix}",
                payload=f"subscription_{months}",
                provider_token=config.PAYMENT_TOKEN,
                currency="RUB",
                prices=prices,
                start_parameter="create_subscription",
                need_email=True,
                send_email_to_provider=True,
                need_phone_number=False,
                is_flexible=False
            )
        else:
            await callback.message.answer("❌ Оплата временно недоступна")
    except Exception as e:
        logger.error(f"🛑 Payment error: {e}")
        await callback.message.answer("❌ Ошибка при создании счета на оплату")

@router.pre_checkout_query()
async def process_pre_checkout_query(pre_checkout_query: PreCheckoutQuery, bot: Bot):
    await bot.answer_pre_checkout_query(pre_checkout_query.id, ok=True)

@router.message(F.successful_payment)
async def process_successful_payment(message: Message, bot: Bot):
    try:
        payload = message.successful_payment.invoice_payload
        if payload.startswith("subscription_"):
            months = int(payload.split("_")[1])
            final_price = config.calculate_price(months)

            user = await get_user(message.from_user.id)
            if not user:
                await message.answer("❌ Ошибка: пользователь не найден")
                return

            now = datetime.utcnow()
            action_type = "продлена" if user.subscription_end > now else "куплена"

            success = await update_subscription(message.from_user.id, months)
            suffix = "месяц" if months == 1 else "месяца" if months in (2, 3, 4) else "месяцев"
            
            if success:
                await message.answer(
                    f"✅ Оплата прошла успешно! Ваша подписка {action_type} на {months} {suffix}.\n\n"
                    "Спасибо за покупку! 🎉"
                )
                
                admin_message = (
                    f"{action_type.capitalize()} подписка пользователем "
                    f"`{user.full_name}` | `{user.telegram_id}` "
                    f"на {months} {suffix} - {final_price}₽"
                )
                for admin_id in config.ADMINS:
                    try:
                        await bot.send_message(admin_id, admin_message, parse_mode='Markdown')
                    except Exception as e:
                        logger.error(f"🛑 Failed to send notification to admin {admin_id}: {e}")
            else:
                await message.answer("❌ Ошибка при обновлении подписки")
    except Exception as e:
        logger.error(f"🛑 Successful payment processing error: {e}")
        await message.answer("❌ Ошибка при обработке платежа")

# --- ЛОГИКА ТЕСТОВОГО ПЕРИОДА И ВЫДАЧИ КЛЮЧА ---

@router.callback_query(F.data == "get_trial")
async def get_trial_handler(callback: CallbackQuery):
    user = await get_user(callback.from_user.id)
    
    # Защита: Если у человека уже есть профиль (ключ), тест не даем
    if user.vless_profile_data:
        await callback.answer("⚠️ Вы уже использовали тестовый период!", show_alert=True)
        return

    # Выдаем 1 день подписки
    with Session() as session:
        db_user = session.query(User).get(user.id)
        # Текущее время + 1 день
        db_user.subscription_end = datetime.utcnow() + timedelta(days=1)
        session.commit()
    
    await callback.answer("✅ Тестовый период активирован!", show_alert=True)
    
    # Сразу запускаем создание ключа
    await connect_profile(callback)

@router.callback_query(F.data == "connect")
async def connect_profile(callback: CallbackQuery):
    user = await get_user(callback.from_user.id)
    if not user:
        await callback.answer("🛑 Ошибка профиля")
        return

    if user.subscription_end < datetime.utcnow():
        await callback.answer("⚠️ Подписка истекла! Продлите подписку.")
        return

    if not user.vless_profile_data:
        await callback.message.edit_text("⚙️ Создаем ваш VPN профиль...")
        profile_data = await create_vless_profile(user.telegram_id)
        
        if profile_data:
            with Session() as session:
                db_user = session.query(User).filter_by(telegram_id=user.telegram_id).first()
                if db_user:
                    db_user.vless_profile_data = json.dumps(profile_data)
                    session.commit()
            user = await get_user(user.telegram_id)
        else:
            await callback.message.answer("🛑 Ошибка при создании профиля. Попробуйте позже.")
            return

    profile_data = safe_json_loads(user.vless_profile_data, default={})
    if not profile_data:
        await callback.message.answer("⚠️ У вас пока нет созданного профиля.")
        return

    vless_url = generate_vless_url(profile_data)
    
    text = (
        "🎉 <b>Ваш VPN профиль готов!</b>\n\n"
        "ℹ️ <b>Что делать дальше:</b>\n"
        "1. Скачайте приложение <b>Hiddify</b> (кнопки ниже)\n"
        "2. Скопируйте ключ (нажмите на него):\n\n"
        f"<code>{vless_url}</code>\n\n"
        "3. Откройте Hiddify, нажмите <b>+</b> и выберите <b>Добавить из буфера</b>."
    )

    builder = InlineKeyboardBuilder()
    builder.button(text='🍏 iOS [AppStore]', url='https://apps.apple.com/us/app/hiddify-proxy-vpn/id6596777532')
    builder.button(text='🤖 Android [Google Play]', url='https://play.google.com/store/apps/details?id=app.hiddify.com')
    builder.button(text='💻 Windows [Скачать]', url='https://github.com/hiddify/hiddify-next/releases/latest/download/Hiddify-Windows-Setup-x64.exe')
    builder.button(text="⬅️ Назад", callback_data="back_to_menu")
    builder.adjust(2, 1, 1)

    await callback.message.edit_text(text, reply_markup=builder.as_markup(), parse_mode='HTML')

# --- ОСТАЛЬНЫЕ ХЕНДЛЕРЫ ---

@router.callback_query(F.data == "stats")
async def user_stats(callback: CallbackQuery):
    user = await get_user(callback.from_user.id)
    if not user or not user.vless_profile_data:
        await callback.answer("⚠️ Профиль не создан")
        return
    
    await callback.message.edit_text("⚙️ Загружаем вашу статистику...")
    profile_data = safe_json_loads(user.vless_profile_data, default={})
    stats = await get_user_stats(profile_data["email"])
    
    upload = f"{stats.get('upload', 0) / 1024 / 1024:.2f}"
    upload_size = 'MB' if int(float(upload)) < 1024 else 'GB'
    if upload_size == "GB":
        upload = f"{int(float(upload) / 1024):.2f}"

    download = f"{stats.get('download', 0) / 1024 / 1024:.2f}"
    download_size = 'MB' if int(float(download)) < 1024 else 'GB'
    if download_size == "GB":
        download = f"{int(float(download) / 1024):.2f}"

    await callback.message.delete()
    text = (
        "📊 **Ваша статистика:**\n\n"
        f"🔼 Загружено: `{upload} {upload_size}`\n"
        f"🔽 Скачано: `{download} {download_size}`\n"
    )
    await callback.message.answer(text, parse_mode='Markdown')

@router.callback_query(F.data == "admin_menu")
async def admin_menu(callback: CallbackQuery):
    user = await get_user(callback.from_user.id)
    if not user or not user.is_admin:
        await callback.answer("🛑 Доступ запрещен!")
        return

    total, with_sub, without_sub = await db_user_stats()
    online_count = await get_online_users()

    text = (
        "**Административное меню**\n\n"
        f"**Всего пользователей**: `{total}`\n"
        f"**С подпиской/Без подписки**: `{with_sub}`/`{without_sub}`\n"
        f"**Онлайн**: `{online_count}` | **Офлайн**: `{with_sub - online_count}`"
    )

    builder = InlineKeyboardBuilder()
    builder.button(text="+ время", callback_data="admin_add_time")
    builder.button(text="- время", callback_data="admin_remove_time")
    builder.button(text="📋 Список пользователей", callback_data="admin_user_list")
    builder.button(text="📊 Статистика исп. сети", callback_data="admin_network_stats")
    builder.button(text="📢 Рассылка", callback_data="admin_send_message")
    builder.button(text="⬅️ Назад", callback_data="back_to_menu")
    builder.adjust(2, 1, 1, 1, 1)

    await callback.message.edit_text(text, reply_markup=builder.as_markup(), parse_mode='Markdown')

# Админ хендлеры (сокращенно, они были рабочие)
@router.callback_query(F.data == "admin_add_time")
async def admin_add_time_start(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await callback.message.answer("Введите Telegram ID пользователя:")
    await state.set_state(AdminStates.ADD_TIME_USER)

@router.message(AdminStates.ADD_TIME_USER)
async def admin_add_time_user(message: Message, state: FSMContext):
    try:
        user_id = int(message.text)
        await state.update_data(user_id=user_id)
        await message.answer("Введите количество времени в формате:\nМесяцы Дни Часы Минуты\nПример: 1 0 0 0")
        await state.set_state(AdminStates.ADD_TIME_AMOUNT)
    except ValueError:
        await message.answer("Ошибка: ID должен быть числом")

@router.message(AdminStates.ADD_TIME_AMOUNT)
async def admin_add_time_amount(message: Message, state: FSMContext):
    data = await state.get_data()
    user_id = data['user_id']
    parts = message.text.split()
    try:
        months, days, hours, minutes = map(int, parts)
        total_seconds = (months * 30 * 24 * 60 * 60 + days * 24 * 60 * 60 + hours * 60 * 60 + minutes * 60)
        with Session() as session:
            user = session.query(User).filter_by(telegram_id=user_id).first()
            if user:
                if user.subscription_end > datetime.utcnow():
                    user.subscription_end += timedelta(seconds=total_seconds)
                else:
                    user.subscription_end = datetime.utcnow() + timedelta(seconds=total_seconds)
                session.commit()
                await message.answer(f"✅ Добавлено время пользователю {user_id}")
            else:
                await message.answer("❌ Пользователь не найден")
    except Exception as e:
        await message.answer(f"Ошибка: {str(e)}")
    finally:
        await state.clear()

@router.callback_query(F.data == "admin_remove_time")
async def admin_remove_time_start(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await callback.message.answer("Введите Telegram ID пользователя:")
    await state.set_state(AdminStates.REMOVE_TIME_USER)

@router.message(AdminStates.REMOVE_TIME_USER)
async def admin_remove_time_user(message: Message, state: FSMContext):
    try:
        user_id = int(message.text)
        await state.update_data(user_id=user_id)
        await message.answer("Введите количество времени в формате:\nМесяцы Дни Часы Минуты\nПример: 1 0 0 0")
        await state.set_state(AdminStates.REMOVE_TIME_AMOUNT)
    except ValueError:
        await message.answer("Ошибка: ID должен быть числом")

@router.message(AdminStates.REMOVE_TIME_AMOUNT)
async def admin_remove_time_amount(message: Message, state: FSMContext):
    data = await state.get_data()
    user_id = data['user_id']
    parts = message.text.split()
    try:
        months, days, hours, minutes = map(int, parts)
        total_seconds = (months * 30 * 24 * 60 * 60 + days * 24 * 60 * 60 + hours * 60 * 60 + minutes * 60)
        with Session() as session:
            user = session.query(User).filter_by(telegram_id=user_id).first()
            if user:
                new_end = user.subscription_end - timedelta(seconds=total_seconds)
                if new_end < datetime.utcnow(): new_end = datetime.utcnow()
                user.subscription_end = new_end
                session.commit()
                await message.answer(f"✅ Удалено время у пользователя {user_id}")
            else:
                await message.answer("❌ Пользователь не найден")
    except Exception as e:
        await message.answer(f"Ошибка: {str(e)}")
    finally:
        await state.clear()

@router.callback_query(F.data == "admin_user_list")
async def admin_user_list(callback: CallbackQuery):
    builder = InlineKeyboardBuilder()
    builder.button(text="✅ С подпиской", callback_data="user_list_active")
    builder.button(text="🛑 Без подписки", callback_data="user_list_inactive")
    builder.button(text="⬅️ Назад", callback_data="admin_menu")
    builder.adjust(1, 1, 1)
    await callback.message.edit_text("**Выберите фильтр**", reply_markup=builder.as_markup(), parse_mode='Markdown')

@router.callback_query(F.data == "user_list_active")
async def handle_user_list_active(callback: CallbackQuery):
    users = await get_all_users(with_subscription=True)
    await callback.answer()
    if not users:
        await callback.answer("Нет пользователей с активной подпиской")
        return
    text = "👤 <b>Пользователи с активной подпиской:</b>\n\n"
    for user in users:
        expire_date = user.subscription_end.strftime("%d.%m.%Y %H:%M")
        user_line = f"• {user.full_name} ({user.telegram_id}) - до {expire_date}\n"
        if len(text) + len(user_line) > MAX_MESSAGE_LENGTH:
            await callback.message.answer(text, parse_mode="HTML")
            text = "..."
        text += user_line
    await callback.message.answer(text, parse_mode="HTML")

@router.callback_query(F.data == "user_list_inactive")
async def handle_user_list_inactive(callback: CallbackQuery):
    await callback.answer()
    users = await get_all_users(with_subscription=False)
    if not users:
        await callback.answer("Нет пользователей без подписки")
        return
    text = "👤 <b>Пользователи без подписки:</b>\n\n"
    for user in users:
        user_line = f"• {user.full_name} ({user.telegram_id})\n"
        if len(text) + len(user_line) > MAX_MESSAGE_LENGTH:
            await callback.message.answer(text, parse_mode="HTML")
            text = "..."
        text += user_line
    await callback.message.answer(text, parse_mode="HTML")

@router.callback_query(F.data == "admin_network_stats")
async def network_stats(callback: CallbackQuery):
    stats = await get_global_stats()
    upload = f"{stats.get('upload', 0) / 1024 / 1024:.2f}"
    download = f"{stats.get('download', 0) / 1024 / 1024:.2f}"
    await callback.answer()
    text = (f"📊 **Статистика использования сети:**\n\n"
            f"🔼 Upload - `{upload} MB` | 🔽 Download - `{download} MB`")
    await callback.message.edit_text(text, parse_mode='Markdown')

@router.callback_query(F.data == "admin_send_message")
async def admin_send_message_start(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await callback.message.answer("Введите сообщение для рассылки всем пользователям:")
    await state.set_state(AdminStates.SEND_MESSAGE)

@router.message(AdminStates.SEND_MESSAGE)
async def admin_send_message(message: Message, state: FSMContext, bot: Bot):
    text = message.text
    users = await get_all_users()
    success = 0
    for user in users:
        try:
            await bot.send_message(user.telegram_id, text)
            success += 1
        except: pass
    await message.answer(f"Рассылка завершена. Доставлено: {success}")
    await state.clear()

@router.callback_query(F.data == "back_to_menu")
async def back_to_menu(callback: CallbackQuery, bot: Bot):
    await callback.answer()
    await show_menu(bot, callback.from_user.id, callback.message.message_id)
# --- ОБРАБОТЧИКИ КОМАНД МЕНЮ (/profile, /buy, /help) ---

@router.message(Command("profile"))
async def cmd_profile(message: Message, bot: Bot):
    # Просто показываем главное меню, там есть профиль
    await show_menu(bot, message.from_user.id)

@router.message(Command("buy"))
async def cmd_buy(message: Message):
    # Копируем логику кнопки "Купить", но для текстовой команды
    builder = InlineKeyboardBuilder()
    for months in sorted(config.PRICES.keys()):
        price_info = config.PRICES[months]
        final_price = config.calculate_price(months)
        discount_text = f" (-{price_info['discount_percent']}%)" if price_info["discount_percent"] > 0 else ""
        button_text = f"{months} мес. - {final_price} руб.{discount_text}"
        builder.button(text=button_text, callback_data=f"pay_{months}")
    
    builder.adjust(1)
    await message.answer("💎 <b>Выберите период подписки:</b>", reply_markup=builder.as_markup(), parse_mode='HTML')

@router.message(Command("help"))
async def cmd_help(message: Message):
    # Отправляем кнопку поддержки
    builder = InlineKeyboardBuilder()
    builder.button(text="🆘 Написать в поддержку", url="https://t.me/AntonioMontana8888")
    builder.button(text="📚 Инструкция", url="https://telegra.ph/Podklyuchenie-k-MontanaVPN-01-02")
    builder.adjust(1)
    await message.answer("Если у вас возникли вопросы, напишите нам или прочитайте инструкцию:", reply_markup=builder.as_markup())
def setup_handlers(dp: Dispatcher):
    dp.include_router(router)
    logger.info("✅ Handlers setup completed")
