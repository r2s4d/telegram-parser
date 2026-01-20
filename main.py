"""
Telegram Phone to ID Parser
Получение Telegram ID пользователей по номерам телефонов
"""

import asyncio
import argparse
import logging
import random
import signal
import sys
from pathlib import Path
from typing import Optional

import pandas as pd
from tqdm import tqdm
from telethon import TelegramClient
from telethon.errors import (
    FloodWaitError,
    PhoneNumberInvalidError,
    UserPrivacyRestrictedError,
)
from telethon.tl.types import InputPhoneContact
from telethon.tl.functions.contacts import ImportContactsRequest, DeleteContactsRequest

from config import config
from utils import (
    setup_logging,
    normalize_phone,
    mask_phone,
    safe_log,
    validate_excel,
    get_progress_stats,
    print_stats,
)


class TelegramParser:
    """Класс для парсинга Telegram ID по номерам телефонов"""

    def __init__(self):
        """Инициализация парсера"""
        # Загрузка конфигурации
        config.load()

        # Настройка логирования
        self.logger = setup_logging(logging.INFO)

        # Инициализация клиента Telegram
        self.client = TelegramClient(
            config.get_session_path(),
            config.API_ID,
            config.API_HASH
        )

        # Флаг для graceful shutdown
        self.should_stop = False

        # Счётчик запросов для rate limiting
        self.request_count = 0
        self.request_timestamps = []

    async def authenticate(self) -> bool:
        """
        Авторизация в Telegram

        Returns:
            True если авторизация успешна
        """
        self.logger.info("Подключение к Telegram...")

        await self.client.connect()

        if not await self.client.is_user_authorized():
            self.logger.info("Требуется авторизация")
            self.logger.info(f"Отправка кода на номер {mask_phone(config.PHONE)}")

            await self.client.send_code_request(config.PHONE)

            code = input("Введите код из Telegram: ")

            try:
                await self.client.sign_in(config.PHONE, code)
            except Exception as e:
                if "Two-step verification" in str(e) or "password" in str(e).lower():
                    password = input("Введите пароль двухфакторной аутентификации: ")
                    await self.client.sign_in(password=password)
                else:
                    raise

        me = await self.client.get_me()
        self.logger.info(f"Авторизован как: {me.first_name} (ID: {me.id})")

        return True

    async def _check_rate_limit(self):
        """Проверка и соблюдение rate limit"""
        import time

        current_time = time.time()

        # Удаляем старые записи (старше минуты)
        self.request_timestamps = [
            ts for ts in self.request_timestamps
            if current_time - ts < 60
        ]

        # Если достигли лимита - ждём
        if len(self.request_timestamps) >= config.MAX_REQUESTS_PER_MINUTE:
            wait_time = 60 - (current_time - self.request_timestamps[0])
            if wait_time > 0:
                self.logger.warning(f"Rate limit: ожидание {wait_time:.1f} сек")
                await asyncio.sleep(wait_time)

        # Добавляем текущий запрос
        self.request_timestamps.append(time.time())

    async def _random_delay(self):
        """Случайная задержка между запросами"""
        delay = random.uniform(config.MIN_DELAY, config.MAX_DELAY)
        await asyncio.sleep(delay)

    async def get_user_by_phone(self, phone: str) -> tuple[Optional[int], Optional[str], str]:
        """
        Получение Telegram ID и username по номеру телефона

        Args:
            phone: Номер телефона в формате +7XXXXXXXXXX

        Returns:
            Кортеж (telegram_id или None, username или None, статус)
        """
        # Нормализация номера
        normalized = normalize_phone(phone)
        if not normalized:
            return None, None, "invalid_phone"

        # Проверка rate limit
        await self._check_rate_limit()

        try:
            # Создаём временный контакт
            contact = InputPhoneContact(
                client_id=random.randint(0, 2**31 - 1),
                phone=normalized,
                first_name="TempContact",
                last_name=""
            )

            # Импортируем контакт
            result = await self.client(ImportContactsRequest([contact]))

            if result.users:
                user = result.users[0]
                telegram_id = user.id
                username = user.username  # Может быть None если нет username

                # Удаляем контакт из списка
                try:
                    await self.client(DeleteContactsRequest([user.id]))
                except Exception:
                    pass  # Игнорируем ошибки удаления

                safe_log(
                    self.logger,
                    logging.INFO,
                    f"Найден: {phone} -> ID: {telegram_id}, username: @{username if username else 'нет'}",
                    phone
                )

                return telegram_id, username, "success"
            else:
                safe_log(
                    self.logger,
                    logging.WARNING,
                    f"Не найден: {phone}",
                    phone
                )
                return None, None, "not_found"

        except FloodWaitError as e:
            wait_seconds = e.seconds
            self.logger.warning(f"FloodWait: ожидание {wait_seconds} секунд")

            # Автоматическое ожидание
            if wait_seconds <= 300:  # Ждём не более 5 минут
                await asyncio.sleep(wait_seconds)
                return await self.get_user_by_phone(phone)  # Повторная попытка
            else:
                return None, None, "flood_wait"

        except PhoneNumberInvalidError:
            safe_log(
                self.logger,
                logging.WARNING,
                f"Неверный формат: {phone}",
                phone
            )
            return None, None, "invalid_phone"

        except UserPrivacyRestrictedError:
            safe_log(
                self.logger,
                logging.WARNING,
                f"Приватность ограничена: {phone}",
                phone
            )
            return None, None, "privacy_restricted"

        except Exception as e:
            error_msg = str(e)[:100]  # Ограничиваем длину ошибки
            safe_log(
                self.logger,
                logging.ERROR,
                f"Ошибка для {phone}: {error_msg}",
                phone
            )
            return None, None, f"unknown_error: {error_msg}"

    async def process_excel(
        self,
        input_file: Path,
        output_file: Path,
        dry_run: bool = False,
        resume: bool = True
    ) -> bool:
        """
        Обработка Excel файла

        Args:
            input_file: Путь к входному файлу
            output_file: Путь к выходному файлу
            dry_run: Режим проверки без выполнения
            resume: Продолжить с места остановки

        Returns:
            True если обработка успешна
        """
        # Валидация входного файла
        valid, message, df = validate_excel(input_file)
        if not valid:
            self.logger.error(message)
            return False

        self.logger.info(message)

        # Режим dry-run
        if dry_run:
            print("\n[DRY-RUN] Проверка без выполнения:")
            print(f"Входной файл: {input_file}")
            print(f"Записей для обработки: {len(df)}")

            # Проверяем форматы номеров
            invalid_count = 0
            for phone in df['phone']:
                if not normalize_phone(str(phone)):
                    invalid_count += 1

            print(f"Невалидных номеров: {invalid_count}")
            print(f"Выходной файл будет сохранён в: {output_file}")
            return True

        # Проверка на возможность продолжения
        if resume and output_file.exists():
            self.logger.info("Найден файл с результатами, продолжаем обработку...")
            existing_df = pd.read_excel(output_file)

            # Объединяем данные
            if 'telegram_id' in existing_df.columns and 'status' in existing_df.columns:
                merge_cols = ['phone', 'telegram_id', 'status']
                if 'username' in existing_df.columns:
                    merge_cols.append('username')
                if 'telegram_link' in existing_df.columns:
                    merge_cols.append('telegram_link')
                df = df.merge(
                    existing_df[merge_cols],
                    on='phone',
                    how='left',
                    suffixes=('', '_existing')
                )
                # Используем существующие данные где есть
                if 'telegram_id_existing' in df.columns:
                    df['telegram_id'] = df['telegram_id'].combine_first(df['telegram_id_existing'])
                    df['status'] = df['status'].combine_first(df['status_existing'])
                    if 'username_existing' in df.columns:
                        df['username'] = df['username'].combine_first(df['username_existing'])
                    if 'telegram_link_existing' in df.columns:
                        df['telegram_link'] = df['telegram_link'].combine_first(df['telegram_link_existing'])
                    df = df.drop(columns=[c for c in df.columns if c.endswith('_existing')])

        # Инициализация колонок если нужно
        if 'telegram_id' not in df.columns:
            df['telegram_id'] = None
        if 'username' not in df.columns:
            df['username'] = None
        if 'telegram_link' not in df.columns:
            df['telegram_link'] = None
        if 'status' not in df.columns:
            df['status'] = None

        # Фильтруем только необработанные записи
        pending_mask = df['status'].isna() | (df['status'] == '')
        pending_indices = df[pending_mask].index.tolist()

        if not pending_indices:
            self.logger.info("Все записи уже обработаны")
            print_stats(get_progress_stats(df))
            return True

        self.logger.info(f"К обработке: {len(pending_indices)} из {len(df)} записей")

        # Прогресс-бар
        pbar = tqdm(
            pending_indices,
            desc="Обработка",
            unit="номер",
            ncols=80
        )

        try:
            for idx in pbar:
                if self.should_stop:
                    self.logger.info("Остановка по запросу пользователя")
                    break

                phone = str(df.at[idx, 'phone'])
                pbar.set_postfix_str(mask_phone(phone))

                # Получаем ID и username
                telegram_id, username, status = await self.get_user_by_phone(phone)

                # Формируем ссылку: если есть username - https://t.me/username, иначе tg://user?id=
                if username:
                    telegram_link = f"https://t.me/{username}"
                elif telegram_id:
                    telegram_link = f"tg://user?id={telegram_id}"
                else:
                    telegram_link = None

                # Сохраняем результат
                df.at[idx, 'telegram_id'] = telegram_id
                df.at[idx, 'username'] = username
                df.at[idx, 'telegram_link'] = telegram_link
                df.at[idx, 'status'] = status

                # Сохраняем промежуточные результаты каждые 10 записей
                if (pbar.n + 1) % 10 == 0:
                    df.to_excel(output_file, index=False)

                # Случайная задержка
                await self._random_delay()

        except KeyboardInterrupt:
            self.logger.info("Прервано пользователем (Ctrl+C)")

        finally:
            # Сохраняем финальные результаты
            df.to_excel(output_file, index=False)
            self.logger.info(f"Результаты сохранены в: {output_file}")

            # Выводим статистику
            print_stats(get_progress_stats(df))

        return True

    async def cleanup(self):
        """Завершение работы и отключение"""
        if self.client.is_connected():
            await self.client.disconnect()
            self.logger.info("Отключено от Telegram")

    def setup_signal_handlers(self):
        """Настройка обработчиков сигналов для graceful shutdown"""
        def handler(signum, frame):
            self.logger.info("Получен сигнал остановки...")
            self.should_stop = True

        signal.signal(signal.SIGINT, handler)
        signal.signal(signal.SIGTERM, handler)


async def main():
    """Главная функция"""
    # Парсинг аргументов командной строки
    parser = argparse.ArgumentParser(
        description='Telegram Phone to ID Parser',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Примеры:
  python main.py                        # Использовать файлы по умолчанию
  python main.py -i phones.xlsx         # Указать входной файл
  python main.py -i in.xlsx -o out.xlsx # Указать оба файла
  python main.py --dry-run              # Проверка без выполнения
  python main.py --no-resume            # Начать заново (без продолжения)
        """
    )

    parser.add_argument(
        '-i', '--input',
        type=str,
        help='Входной Excel файл (по умолчанию: data/input.xlsx)'
    )
    parser.add_argument(
        '-o', '--output',
        type=str,
        help='Выходной Excel файл (по умолчанию: data/output.xlsx)'
    )
    parser.add_argument(
        '--dry-run',
        action='store_true',
        help='Проверка без выполнения запросов'
    )
    parser.add_argument(
        '--no-resume',
        action='store_true',
        help='Начать обработку заново (игнорировать существующие результаты)'
    )

    args = parser.parse_args()

    # Создание парсера
    telegram_parser = TelegramParser()
    telegram_parser.setup_signal_handlers()

    # Определение путей к файлам
    input_file = Path(args.input) if args.input else config.get_input_path()
    output_file = Path(args.output) if args.output else config.get_output_path()

    try:
        # Авторизация
        await telegram_parser.authenticate()

        # Обработка файла
        await telegram_parser.process_excel(
            input_file=input_file,
            output_file=output_file,
            dry_run=args.dry_run,
            resume=not args.no_resume
        )

    except Exception as e:
        logging.error(f"Критическая ошибка: {e}")
        sys.exit(1)

    finally:
        await telegram_parser.cleanup()


if __name__ == '__main__':
    asyncio.run(main())
