import aiohttp
import uuid
import json
import logging
import random
from config import config
from urllib.parse import urljoin

logger = logging.getLogger(__name__)

class XUIAPI:
    def __init__(self):
        self.session = None
        self.cookie_jar = aiohttp.CookieJar(unsafe=True)
        self.auth_cookies = None

    async def login(self):
        """Аутентификация в 3x-UI API"""
        try:
            # Создаем новую сессию с ОТКЛЮЧЕННОЙ проверкой SSL
            self.session = aiohttp.ClientSession(
                cookie_jar=self.cookie_jar,
                trust_env=True,
                connector=aiohttp.TCPConnector(ssl=False)
            )
            
            auth_data = {
                "username": config.XUI_USERNAME,
                "password": config.XUI_PASSWORD
            }

            # Строим URL для логина
            base_url = config.XUI_API_URL.rstrip('/')
            login_url = f"{base_url}/login"

            logger.info(f"Trying login to {login_url}")

            async with self.session.post(login_url, data=auth_data, ssl=False) as resp:
                if resp.status != 200:
                    logger.error(f"Login failed with status: {resp.status}")
                    return False

                # Проверяем ответ
                try:
                    response = await resp.json()
                    if response.get("success"):
                        self.auth_cookies = self.cookie_jar
                        return True
                    else:
                        logger.error(f"Login failed msg: {response.get('msg')}")
                        return False
                except:
                    text = await resp.text()
                    if "success" in text.lower():
                        return True
                    return False

        except Exception as e:
            logger.exception(f"Login error: {e}")
            return False

    async def get_inbound(self, inbound_id: int):
        """Получение данных инбаунда"""
        try:
            base_url = config.XUI_API_URL.rstrip('/')
            # Добавлено /panel
            url = f"{base_url}/panel/api/inbounds/get/{inbound_id}"

            async with self.session.get(url, ssl=False) as resp:
                if resp.status != 200:
                    logger.error(f"Get inbound failed: {resp.status}")
                    return None
                
                try:
                    data = await resp.json()
                    if data.get("success"):
                        return data.get("obj")
                    return None
                except:
                    return None
        except Exception as e:
            logger.exception(f"Get inbound error: {e}")
            return None

    async def update_inbound(self, inbound_id: int, data: dict):
        """Обновление инбаунда"""
        try:
            base_url = config.XUI_API_URL.rstrip('/')
            url = f"{base_url}/panel/api/inbounds/update/{inbound_id}"

            async with self.session.post(url, json=data, ssl=False) as resp:
                if resp.status != 200:
                    logger.error(f"Update inbound failed: {resp.status}")
                    return False
                
                try:
                    response = await resp.json()
                    return response.get("success", False)
                except:
                    return False
        except Exception as e:
            logger.exception(f"Update inbound error: {e}")
            return False

    async def create_vless_profile(self, telegram_id: int):
        """Создание нового клиента"""
        if not await self.login():
            return None

        inbound = await self.get_inbound(config.INBOUND_ID)
        if not inbound:
            logger.error(f"Inbound {config.INBOUND_ID} not found")
            return None

        try:
            settings = json.loads(inbound["settings"])
            clients = settings.get("clients", [])

            client_id = str(uuid.uuid4())
            email = f"user_{telegram_id}_{random.randint(1000,9999)}"

            new_client = {
                "id": client_id,
                "flow": "",
                "email": email,
                "limitIp": 0,
                "totalGB": 0,
                "expiryTime": 0,
                "enable": True,
                "tgId": "",
                "subId": "",
                "reset": 0,
            }

            clients.append(new_client)
            settings["clients"] = clients

            update_data = {
                "up": inbound["up"],
                "down": inbound["down"],
                "total": inbound["total"],
                "remark": inbound["remark"],
                "enable": inbound["enable"],
                "expiryTime": inbound["expiryTime"],
                "listen": inbound["listen"],
                "port": inbound["port"],
                "protocol": inbound["protocol"],
                "settings": json.dumps(settings, indent=2),
                "streamSettings": inbound["streamSettings"],
                "sniffing": inbound["sniffing"]
                # Убрали allocate чтобы не было ошибок
            }

            if await self.update_inbound(config.INBOUND_ID, update_data):
                return {
                    "client_id": client_id,
                    "email": email,
                    "port": inbound["port"],
                    "security": "reality",
                    "remark": inbound["remark"],
                    "sni": config.REALITY_SNI,
                    "pbk": config.REALITY_PUBLIC_KEY,
                    "fp": config.REALITY_FINGERPRINT,
                    "sid": config.REALITY_SHORT_ID,
                    "spx": config.REALITY_SPIDER_X
                }
            return None
        except Exception as e:
            logger.exception(f"Create profile error: {e}")
            return None

    async def delete_client(self, email: str):
        """Удаление клиента по email"""
        if not await self.login():
            return False

        try:
            inbound = await self.get_inbound(config.INBOUND_ID)
            if not inbound:
                return False

            settings = json.loads(inbound["settings"])
            clients = settings.get("clients", [])

            new_clients = [c for c in clients if c["email"] != email]

            if len(new_clients) == len(clients):
                return False

            settings["clients"] = new_clients

            update_data = {
                "up": inbound["up"],
                "down": inbound["down"],
                "total": inbound["total"],
                "remark": inbound["remark"],
                "enable": inbound["enable"],
                "expiryTime": inbound["expiryTime"],
                "listen": inbound["listen"],
                "port": inbound["port"],
                "protocol": inbound["protocol"],
                "settings": json.dumps(settings, indent=2),
                "streamSettings": inbound["streamSettings"],
                "sniffing": inbound["sniffing"]
                # Убрали allocate
            }

            return await self.update_inbound(config.INBOUND_ID, update_data)

        except Exception as e:
            logger.exception(f"Delete client error: {e}")
            return False

    async def get_user_stats(self, email: str):
        """Получение статистики"""
        if not await self.login():
            return {"upload": 0, "download": 0}

        try:
            base_url = config.XUI_API_URL.rstrip('/')
            url = f"{base_url}/panel/api/inbounds/getClientTraffics/{email}"

            async with self.session.get(url, ssl=False) as resp:
                if resp.status == 200:
                    try:
                        res = await resp.json()
                        if res.get("success"):
                            data = res.get("obj")
                            return {
                                "upload": data.get("up", 0), 
                                "download": data.get("down", 0)
                            }
                    except: pass
            return {"upload": 0, "download": 0}
        except Exception as e:
            logger.error(f"Stats error: {e}")
            return {"upload": 0, "download": 0}

    async def get_global_stats(self, inbound_id: int):
        return {"upload": 0, "download": 0} 

    async def get_online_users(self):
        return 0 

    async def create_static_client(self, name):
        return None 

    async def close(self):
        if self.session:
            await self.session.close()

# --- Внешние функции ---

async def create_vless_profile(telegram_id: int):
    api = XUIAPI()
    try:
        return await api.create_vless_profile(telegram_id)
    finally:
        await api.close()

async def delete_client_by_email(email: str):
    api = XUIAPI()
    try:
        return await api.delete_client(email)
    finally:
        await api.close()

async def get_user_stats(email: str):
    api = XUIAPI()
    try:
        return await api.get_user_stats(email)
    finally:
        await api.close()

# Убрали async, теперь это обычная функция
def generate_vless_url(data: dict) -> str:
    """Генерация ссылки VLESS Reality"""
    return (
        f"vless://{data['client_id']}@{config.XUI_HOST}:{data['port']}?"
        f"type=tcp&security=reality&pbk={data['pbk']}&fp={data['fp']}"
        f"&sni={data['sni']}&sid={data['sid']}&spx={data['spx']}"
        f"#{data['email']}"
    )

async def create_static_client(name): return None
async def get_global_stats(): return {"upload":0, "download":0}
async def get_online_users(): return 0