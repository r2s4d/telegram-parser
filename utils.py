"""
Вспомогательные функции для Telegram Parser
"""

import re
import logging
from pathlib import Path
from typing import Optional

import pandas as pd


def setup_logging(level: int = logging.INFO) -> logging.Logger:
    """
    Настройка логирования с безопасным форматом

    Args:
        level: Уровень логирования

    Returns:
        Настроенный логгер
    """
    logger = logging.getLogger('telegram_parser')
    logger.setLevel(level)

    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setLevel(level)

        formatter = logging.Formatter(
            '%(asctime)s - %(levelname)s - %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)

    return logger


def normalize_phone(phone: str) -> Optional[str]:
    """
    Приведение номера телефона к формату +7XXXXXXXXXX

    Поддерживаемые форматы:
    - +7XXXXXXXXXX
    - 8XXXXXXXXXX
    - 7XXXXXXXXXX
    - +7 (XXX) XXX-XX-XX
    - и другие вариации

    Args:
        phone: Номер телефона в любом формате

    Returns:
        Нормализованный номер в формате +7XXXXXXXXXX или None если невалидный
    """
    if phone is None:
        return None

    # Преобразуем в строку если не строка
    phone = str(phone)

    # Удаляем все нецифровые символы кроме +
    cleaned = re.sub(r'[^\d+]', '', phone)

    # Удаляем + в начале для обработки
    if cleaned.startswith('+'):
        cleaned = cleaned[1:]

    # Обработка российских номеров
    if cleaned.startswith('8') and len(cleaned) == 11:
        cleaned = '7' + cleaned[1:]
    elif cleaned.startswith('7') and len(cleaned) == 11:
        pass  # Уже в правильном формате
    elif len(cleaned) == 10:
        # Номер без кода страны
        cleaned = '7' + cleaned
    else:
        # Проверка на международный формат
        if not (10 <= len(cleaned) <= 15):
            return None

    # Возвращаем с + в начале
    return '+' + cleaned


def mask_phone(phone: str) -> str:
    """
    Маскирование номера телефона для логирования

    Args:
        phone: Номер телефона

    Returns:
        Маскированный номер (например: +7***1234)
    """
    if phone is None or len(phone) < 4:
        return '***'

    # Оставляем код страны и последние 4 цифры
    if phone.startswith('+'):
        return phone[:2] + '***' + phone[-4:]
    return '***' + phone[-4:]


def safe_log(logger: logging.Logger, level: int, message: str, phone: str = None):
    """
    Безопасное логирование с маскированием номеров

    Args:
        logger: Логгер
        level: Уровень логирования
        message: Сообщение
        phone: Номер телефона для маскирования (опционально)
    """
    if phone:
        masked = mask_phone(phone)
        message = message.replace(phone, masked)

    logger.log(level, message)


def validate_excel(filepath: Path) -> tuple[bool, str, Optional[pd.DataFrame]]:
    """
    Проверка структуры Excel файла

    Args:
        filepath: Путь к файлу

    Returns:
        Кортеж (успех, сообщение, DataFrame или None)
    """
    if not filepath.exists():
        return False, f"Файл не найден: {filepath}", None

    if not filepath.suffix.lower() in ['.xlsx', '.xls']:
        return False, "Файл должен быть в формате Excel (.xlsx или .xls)", None

    try:
        df = pd.read_excel(filepath)
    except Exception as e:
        return False, f"Ошибка чтения файла: {str(e)}", None

    if df.empty:
        return False, "Файл пустой", None

    # Поиск колонки с номерами телефонов
    phone_column = None
    possible_names = ['phone', 'телефон', 'номер', 'number', 'phone_number', 'tel']

    for col in df.columns:
        if str(col).lower().strip() in possible_names:
            phone_column = col
            break

    if phone_column is None:
        # Пробуем найти колонку с данными похожими на телефоны
        for col in df.columns:
            sample = df[col].dropna().head(5).astype(str)
            if any(re.search(r'[\d\+]{10,}', str(val)) for val in sample):
                phone_column = col
                break

    if phone_column is None:
        return False, "Не найдена колонка с номерами телефонов. Ожидается колонка 'phone'", None

    # Переименовываем колонку в 'phone' если нужно
    if phone_column != 'phone':
        df = df.rename(columns={phone_column: 'phone'})

    return True, f"Файл валиден. Найдено {len(df)} записей", df


def get_progress_stats(df: pd.DataFrame) -> dict:
    """
    Получение статистики обработки

    Args:
        df: DataFrame с результатами

    Returns:
        Словарь со статистикой
    """
    stats = {
        'total': len(df),
        'success': 0,
        'not_found': 0,
        'privacy_restricted': 0,
        'invalid_phone': 0,
        'flood_wait': 0,
        'unknown_error': 0,
        'pending': 0
    }

    if 'status' not in df.columns:
        stats['pending'] = len(df)
        return stats

    status_counts = df['status'].value_counts()

    for status, count in status_counts.items():
        if pd.isna(status) or status == '':
            stats['pending'] += count
        elif status == 'success':
            stats['success'] += count
        elif status == 'not_found':
            stats['not_found'] += count
        elif status == 'privacy_restricted':
            stats['privacy_restricted'] += count
        elif status == 'invalid_phone':
            stats['invalid_phone'] += count
        elif status == 'flood_wait':
            stats['flood_wait'] += count
        elif str(status).startswith('unknown_error'):
            stats['unknown_error'] += count
        else:
            stats['unknown_error'] += count

    return stats


def print_stats(stats: dict):
    """
    Вывод статистики в консоль

    Args:
        stats: Словарь со статистикой
    """
    print("\n" + "=" * 50)
    print("СТАТИСТИКА ОБРАБОТКИ")
    print("=" * 50)
    print(f"Всего записей:        {stats['total']}")
    print(f"Успешно найдено:      {stats['success']}")
    print(f"Не найдено:           {stats['not_found']}")
    print(f"Приватность:          {stats['privacy_restricted']}")
    print(f"Неверный формат:      {stats['invalid_phone']}")
    print(f"Flood wait:           {stats['flood_wait']}")
    print(f"Другие ошибки:        {stats['unknown_error']}")
    print(f"Ожидают обработки:    {stats['pending']}")
    print("=" * 50)

    if stats['total'] > 0:
        success_rate = (stats['success'] / stats['total']) * 100
        print(f"Успешность:           {success_rate:.1f}%")
        print("=" * 50)
