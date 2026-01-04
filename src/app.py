import asyncio
import logging
import json
import coloredlogs
from datetime import datetime, timedelta

from aiogram import Bot, Dispatcher
from config import config
from handlers import setup_handlers
from database import Session, User, init_db, get_all_users, delete_user_profile
from functions import delete_client_by_email

# Настройка логирования
coloredlogs.install(level='info')
logger = logging.getLogger(__name__)

async def update_admins_status():
    """Обновляет статус администраторов в базе данных при запуске"""
    with Session() as session:
        # Сбрасываем статус администратора у всех пользователей
        session.query(User).update({User.is_admin: False})
        
        # Устанавливаем статус администратора для пользователей из config.ADMINS
        for admin_id in config.ADMINS:
            user = session.query(User).filter_by(telegram_id=admin_id).first()
            if user:
                user.is_admin = True
            else:
                # Если администратора нет в базе, создаем заглушку
                new_admin = User(
                    telegram_id=admin_id,
                    full_name=f"Admin {admin_id}",
                    is_admin=True
                )
                session.add(new_admin)
        
        session.commit()
    logger.info("✅ Admin status updated in database")

async def check_subscriptions(bot: Bot):
    """Фоновая проверка подписок (каждые 60 секунд)"""
    logger.info("⏳ Starting subscription watchdog...")
    while True:
        try:
            # Проверяем каждую минуту
            await asyncio.sleep(60)
            
            now = datetime.utcnow()
            
            with Session() as session:
                # Ищем всех пользователей, у которых есть созданный VPN-профиль
                users = session.query(User).filter(User.vless_profile_data.isnot(None)).all()
                
                for user in users:
                    # 1. Проверка истечения подписки
                    if user.subscription_end and user.subscription_end <= now:
                        try:
                            profile = json.loads(user.vless_profile_data)
                            email = profile.get("email")
                            
                            if email:
                                # Удаляем из панели 3X-UI
                                success = await delete_client_by_email(email)
                                
                                if success:
                                    logger.info(f"🚫 User {user.telegram_id} expired. Key deleted.")
                                    # Очищаем профиль в БД
                                    user.vless_profile_data = None
                                    user.notified = False
                                    session.commit()
                                    
                                    # Уведомляем пользователя
                                    try:
                                        await bot.send_message(
                                            user.telegram_id,
                                            "❌ <b>Ваша подписка истекла.</b>\nДоступ к VPN отключен. Продлите подписку, чтобы получить новый ключ.",
                                            parse_mode="HTML"
                                        )
                                    except: pass
                                else:
                                    logger.warning(f"⚠️ Failed to delete key for {user.telegram_id} from panel")
                            else:
                                # Если email нет, просто чистим базу
                                user.vless_profile_data = None
                                session.commit()

                        except Exception as e:
                            logger.error(f"Error disconnecting user {user.telegram_id}: {e}")

                    # 2. Предупреждение за 24 часа
                    elif user.subscription_end:
                        time_left = user.subscription_end - now
                        # Если осталось меньше 1 дня и еще не уведомляли
                        if timedelta(seconds=0) < time_left < timedelta(days=1) and not user.notified:
                            try:
                                await bot.send_message(
                                    user.telegram_id,
                                    "⚠️ <b>Напоминание:</b>\nВаша подписка истекает менее чем через 24 часа!",
                                    parse_mode="HTML"
                                )
                                user.notified = True
                                session.commit()
                            except: pass

        except Exception as e:
            logger.error(f"🔥 Critical error in watchdog: {e}")
            await asyncio.sleep(60)

async def main():
    bot = Bot(token=config.BOT_TOKEN)
    dp = Dispatcher()
    
    # 1. Инициализация БД
    try:
        await init_db()
        await update_admins_status()
        logger.info("✅ Database initialized")
    except Exception as e:
        logger.error(f"❌ Database initialization error: {e}")
        return
    
    # 2. Регистрация хендлеров
    try:
        setup_handlers(dp)
        logger.info("✅ Handlers registered")
    except Exception as e:
        logger.error(f"❌ Handler registration error: {e}")
        return
    
    # 3. Запуск фоновой задачи (Сторож)
    asyncio.create_task(check_subscriptions(bot))
    
    # 4. Запуск бота
    logger.info("ℹ️  Starting bot...")
    try:
        await bot.delete_webhook(drop_pending_updates=True)
        await dp.start_polling(bot)
    except Exception as e:
        logger.error(f"❌ Bot start error: {e}")
        return

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("👋 Stopping bot...")
        exit(0)
    except Exception as e:
        logger.error(f"❌ Main loop error: {e}")
        exit(1)