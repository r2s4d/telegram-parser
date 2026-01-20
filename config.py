"""
Модуль конфигурации - загрузка настроек из .env файла
"""

import os
import sys
from pathlib import Path
from dotenv import load_dotenv

# Загрузка переменных окружения из .env
env_path = Path(__file__).parent / '.env'
load_dotenv(env_path)


class Config:
    """Класс конфигурации приложения"""

    # Telegram API credentials
    API_ID: int = None
    API_HASH: str = None
    PHONE: str = None

    # Пути к файлам и папкам
    BASE_DIR: Path = Path(__file__).parent
    DATA_DIR: Path = BASE_DIR / 'data'
    SESSIONS_DIR: Path = BASE_DIR / 'sessions'

    # Настройки безопасности и rate limiting
    MIN_DELAY: int = 3  # Минимальная задержка между запросами (секунды)
    MAX_DELAY: int = 5  # Максимальная задержка между запросами (секунды)
    MAX_REQUESTS_PER_MINUTE: int = 30  # Максимум запросов в минуту

    # Файлы по умолчанию
    DEFAULT_INPUT_FILE: str = 'input.xlsx'
    DEFAULT_OUTPUT_FILE: str = 'output.xlsx'

    @classmethod
    def load(cls) -> 'Config':
        """Загрузка и валидация конфигурации"""

        # Обязательные параметры
        api_id = os.getenv('API_ID')
        api_hash = os.getenv('API_HASH')
        phone = os.getenv('PHONE')

        # Проверка наличия обязательных параметров
        missing = []
        if not api_id:
            missing.append('API_ID')
        if not api_hash:
            missing.append('API_HASH')
        if not phone:
            missing.append('PHONE')

        if missing:
            print(f"ОШИБКА: Отсутствуют обязательные переменные в .env: {', '.join(missing)}")
            print(f"Путь к .env: {env_path}")
            print("\nСоздайте .env файл со следующим содержимым:")
            print("API_ID=ваш_api_id")
            print("API_HASH=ваш_api_hash")
            print("PHONE=+7XXXXXXXXXX")
            print("\nПолучить API_ID и API_HASH можно на https://my.telegram.org")
            sys.exit(1)

        # Установка значений
        try:
            cls.API_ID = int(api_id)
        except ValueError:
            print("ОШИБКА: API_ID должен быть числом")
            sys.exit(1)

        cls.API_HASH = api_hash
        cls.PHONE = phone

        # Опциональные параметры
        cls.MIN_DELAY = int(os.getenv('MIN_DELAY', 3))
        cls.MAX_DELAY = int(os.getenv('MAX_DELAY', 5))
        cls.MAX_REQUESTS_PER_MINUTE = int(os.getenv('MAX_REQUESTS_PER_MINUTE', 30))

        # Создание необходимых директорий
        cls.DATA_DIR.mkdir(exist_ok=True)
        cls.SESSIONS_DIR.mkdir(exist_ok=True)

        return cls

    @classmethod
    def get_session_path(cls) -> str:
        """Получение пути к файлу сессии"""
        return str(cls.SESSIONS_DIR / 'user')

    @classmethod
    def get_input_path(cls, filename: str = None) -> Path:
        """Получение пути к входному файлу"""
        return cls.DATA_DIR / (filename or cls.DEFAULT_INPUT_FILE)

    @classmethod
    def get_output_path(cls, filename: str = None) -> Path:
        """Получение пути к выходному файлу"""
        return cls.DATA_DIR / (filename or cls.DEFAULT_OUTPUT_FILE)


# Экспорт для удобного импорта
config = Config
