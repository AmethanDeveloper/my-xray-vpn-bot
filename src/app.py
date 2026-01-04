import asyncio
import logging
import json
import coloredlogs
from datetime import datetime, timedelta

from aiogram import Bot, Dispatcher
from config import config
from handlers import setup_handlers
from database import Session, User, init_db
from functions import delete_client_by_email

# Настройка логирования
coloredlogs.install(level='info')
logger = logging.getLogger(__name__)

async def update_admins_status():
    with Session() as session:
        session.query(User).update({User.is_admin: False})
        for admin_id in config.ADMINS:
            user = session.query(User).filter_by(telegram_id=admin_id).first()
            if user:
                user.is_admin = True
            else:
                new_admin = User(telegram_id=admin_id, full_name=f"Admin {admin_id}", is_admin=True)
                session.add(new_admin)
        session.commit()
    logger.info("✅ Admin status updated")

async def check_subscriptions(bot: Bot):
    """Фоновая проверка подписок"""
    logger.info("⏳ Starting subscription checker loop...")
    while True:
        try:
            await asyncio.sleep(60) # Проверка раз в минуту
            
            now = datetime.utcnow()
            # logger.info(f"Checking subs at {now} UTC...") # Раскомментируй для отладки

            with Session() as session:
                # Берем всех, у кого есть активный профиль
                users = session.query(User).filter(User.vless_profile_data.isnot(None)).all()
                
                for user in users:
                    # 1. Если время вышло
                    if user.subscription_end and user.subscription_end <= now:
                        logger.info(f"🔍 User {user.telegram_id} expired! End: {user.subscription_end}, Now: {now}")
                        
                        try:
                            profile = json.loads(user.vless_profile_data)
                            email = profile.get("email")
                            
                            if email:
                                # Пытаемся удалить из панели
                                logger.info(f"🗑️ Attempting to delete client {email}...")
                                success = await delete_client_by_email(email)
                                
                                if success:
                                    logger.info(f"✅ Client {email} deleted successfully.")
                                    # Чистим базу
                                    user.vless_profile_data = None
                                    user.notified = False
                                    session.commit()
                                    
                                    try:
                                        await bot.send_message(
                                            user.telegram_id,
                                            "❌ <b>Ваша подписка истекла.</b>\nVPN отключен. Продлите подписку в меню.",
                                            parse_mode="HTML"
                                        )
                                    except: pass
                                else:
                                    logger.error(f"⚠️ Failed to delete client {email} from panel (Check Inbound ID!)")
                                    # Если не смогли удалить из панели - НЕ удаляем из базы, чтобы попробовать снова
                            else:
                                # Если имейла нет, просто чистим базу
                                user.vless_profile_data = None
                                session.commit()

                        except Exception as e:
                            logger.error(f"Error processing expired user {user.telegram_id}: {e}")

                    # 2. Уведомление за 24 часа
                    elif user.subscription_end:
                        time_left = user.subscription_end - now
                        if timedelta(seconds=0) < time_left < timedelta(days=1) and not user.notified:
                            try:
                                await bot.send_message(user.telegram_id, "⚠️ Подписка истекает через 24 часа!")
                                user.notified = True
                                session.commit()
                            except: pass

        except Exception as e:
            logger.error(f"🔥 CRITICAL ERROR in checker: {e}")
            await asyncio.sleep(60)

async def main():
    bot = Bot(token=config.BOT_TOKEN)
    dp = Dispatcher()

    try:
        await init_db()
        await update_admins_status()
    except Exception as e:
        logger.error(f"DB Error: {e}")
        return

    setup_handlers(dp)

    # Запускаем проверку
    asyncio.create_task(check_subscriptions(bot))
    
    logger.info("🚀 Bot started!")
    try:
        await bot.delete_webhook(drop_pending_updates=True)
        await dp.start_polling(bot)
    except Exception as e:
        logger.error(f"Polling error: {e}")

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Bye!")
