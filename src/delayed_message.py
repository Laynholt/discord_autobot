import argparse
import discord
import asyncio
import pytz
import sys
from datetime import datetime, time, timedelta

from utils import load_env_config
from logger import setup_logging


_log = setup_logging()


def parse_args() -> argparse.Namespace:
    """
    Парсит аргументы командной строки
    
    Returns:
        argparse.Namespace: Объект с разобранными аргументами
    """
    parser = argparse.ArgumentParser(
        description='Discord бот для отправки сообщений в определенное время',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''
Примеры использования:
  python bot.py "Доброе утро!" 09:00
  python bot.py "Время обеда" 12:30:00 --channel private
  python bot.py "Встреча через 5 минут" 14:55 -c chat
  
Многострочные сообщения:
  python bot.py "Привет!\\nЭто вторая строка\\nИ третья" 09:00
  python bot.py --file message.txt 09:00 --channel private
        '''
    )
    
    group = parser.add_mutually_exclusive_group(required=True)
    
    group.add_argument(
        'message_text',
        nargs='?',
        help='Текст сообщения для отправки (используйте \\n для переноса строк)'
    )
    
    group.add_argument(
        '--file', '-f',
        help='Путь к файлу с текстом сообщения'
    )
    
    parser.add_argument(
        'send_time',
        help='Время отправки в формате HH:MM или HH:MM:SS (по московскому времени)'
    )
    
    parser.add_argument(
        '--channel', '-c',
        choices=['chat', 'private'],
        default='private',
        help='Выбор канала для отправки: chat (общий канал) или private (приватный канал). По умолчанию: private'
    )
    
    return parser.parse_args()


def read_message_from_file(file_path: str) -> str:
    """
    Читает текст сообщения из файла
    
    Args:
        file_path (str): Путь к файлу с сообщением
        
    Returns:
        str: Содержимое файла
        
    Raises:
        FileNotFoundError: Если файл не найден
        IOError: Если возникла ошибка при чтении файла
    """
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            content = f.read().strip()
            if not content:
                raise ValueError(f"Файл '{file_path}' пуст")
            return content
    except FileNotFoundError:
        raise FileNotFoundError(f"Файл '{file_path}' не найден")
    except Exception as e:
        raise IOError(f"Ошибка при чтении файла '{file_path}': {e}")


def process_message_text(text: str) -> str:
    """
    Обрабатывает текст сообщения, заменяя escape-последовательности
    
    Args:
        text (str): Исходный текст с escape-последовательностями
        
    Returns:
        str: Обработанный текст с переносами строк
    """
    # Заменяем escape-последовательности
    return text.replace('\\n', '\n').replace('\\t', '\t').replace('\\r', '\r')


def parse_time(time_str: str) -> time:
    """
    Парсит время из строки в формате HH:MM или HH:MM:SS
    
    Args:
        time_str (str): Время в формате "HH:MM" или "HH:MM:SS"
        
    Returns:
        time: Объект времени
        
    Raises:
        ValueError: Если формат времени неверный
    """
    try:
        # Пробуем парсить с секундами
        if time_str.count(':') == 2:
            return datetime.strptime(time_str, '%H:%M:%S').time()
        # Пробуем парсить без секунд
        elif time_str.count(':') == 1:
            return datetime.strptime(time_str, '%H:%M').time()
        else:
            raise ValueError("Неверный формат времени")
    except ValueError:
        raise ValueError(f"Неверный формат времени '{time_str}'. Используйте формат HH:MM или HH:MM:SS")


class MyClient(discord.Client):
    """
    Кастомный клиент Discord бота с функцией автоматической отправки сообщений
    в указанное время
    """
    
    def __init__(self, message_text: str, send_time: time, channel_id: int, *args, **kwargs):
        """
        Инициализация клиента с дополнительными параметрами для планировщика
        
        Args:
            message_text (str): Текст сообщения для отправки
            send_time (time): Время отправки сообщения
            channel_id (int): ID канала для отправки сообщения
        """
        super().__init__(*args, **kwargs)
        # Флаг для предотвращения множественного запуска планировщика
        self.scheduler_running: bool = False
        # Часовой пояс Москвы для корректной работы с местным временем
        self.moscow_tz: pytz.BaseTzInfo = pytz.timezone('Europe/Moscow')
        # Сохраняем переданные параметры
        self._message_text: str = message_text
        self._send_time: time = send_time
        self._channel_id: int = channel_id

    async def on_ready(self) -> None:
        """
        Событие, которое срабатывает когда бот успешно подключается к Discord
        Запускает планировщик сообщений, если он еще не запущен
        """
        _log.info('Бот успешно подключен как %s', self.user)
        
        # Запускаем планировщик только один раз
        if not self.scheduler_running:
            # Создаем асинхронную задачу для планировщика сообщений
            self.loop.create_task(self.message_scheduler())
            self.scheduler_running = True
    
    async def send_message_to_channel(self, channel_id: int, message_content: str) -> bool:
        """
        Отправляет сообщение в указанный канал по его ID
        
        Args:
            channel_id (int): Уникальный идентификатор канала Discord
            message_content (str): Текст сообщения для отправки
            
        Returns:
            bool: True если сообщение отправлено успешно, False в случае ошибки
        """
        try:
            # Получаем объект канала по его ID
            channel: discord.abc.Messageable | None = self.get_channel(channel_id) # type: ignore
            
            # Проверяем, что канал найден
            if channel is None:
                _log.error("Канал с ID %s не найден", channel_id)
                return False
            
            # Отправляем сообщение в канал
            await channel.send(message_content)
            channel_name = getattr(channel, 'name', f'ID:{channel_id}')
            _log.info("Сообщение успешно отправлено в канал '%s'", channel_name)
            return True
            
        except discord.Forbidden:
            # Ошибка прав доступа - у бота нет разрешения на отправку сообщений
            _log.error("Отсутствуют права для отправки сообщений в канал %s", channel_id)
            return False
        except discord.HTTPException as e:
            # Ошибки API Discord (лимиты, проблемы с сетью и т.д.)
            _log.error("HTTP ошибка при отправке сообщения в канал %s: %s", channel_id, e)
            return False
        except Exception as e:
            # Любые другие непредвиденные ошибки
            _log.exception("Неожиданная ошибка при отправке сообщения в канал %s: %s", channel_id, e)
            return False


    async def wait_until_delayed_time(self, send_datetime: datetime) -> None:
        """
        Ожидает до переданного времени.
        Args:
            send_datetime (datetime): Время отправки.
        """
        current_datetime: datetime = datetime.now(self.moscow_tz)
        
        if current_datetime > send_datetime:
            send_datetime += timedelta(days=1)
        
        time_difference = send_datetime - current_datetime
        wait_seconds: float = time_difference.total_seconds()
        
        # Форматируем время ожидания для удобного отображения
        hours_to_wait = int(wait_seconds // 3600)
        minutes_to_wait = int((wait_seconds % 3600) // 60)
        seconds_to_wait = int(wait_seconds % 60)
        
        _log.info("Время ожидания до следующего диапазона: %dч %dм %dс", 
                    hours_to_wait, minutes_to_wait, seconds_to_wait)
        
        # Ждем до запланированного времени
        await asyncio.sleep(wait_seconds)
        

    async def message_scheduler(self) -> None:
        """
        Основной планировщик сообщений
        Отправляет сообщение в заданное время по Москве и завершает работу
        """
        _log.info("Планировщик автоматических сообщений запущен")
        _log.info("Сообщение будет отправлено в канал ID: %d в %s по МСК", 
                 self._channel_id, self._send_time.strftime('%H:%M:%S'))
        
        try:
            # Получаем текущую дату и время в московском часовом поясе
            current_datetime: datetime = datetime.now(self.moscow_tz)
            _log.debug("Текущее время в Москве: %s", current_datetime.strftime('%Y-%m-%d %H:%M:%S'))
            
            send_datetime: datetime = current_datetime.replace(
                hour=self._send_time.hour,
                minute=self._send_time.minute,
                second=self._send_time.second,
                microsecond=0  # Обнуляем микросекунды для точности
            )
            
            # Проверяем, что сейчас время для отправки
            if send_datetime != current_datetime:
                await self.wait_until_delayed_time(send_datetime)
            
            
            _log.info("Отправка запланированного сообщения...")
            # Отправляем сообщение
            success: bool = await self.send_message_to_channel(
                channel_id=self._channel_id, message_content=self._message_text
            )
            
            if success:
                _log.info("Автоматическое сообщение успешно отправлено в %s МСК", 
                        datetime.now(self.moscow_tz).strftime('%H:%M:%S'))
            else:
                _log.error("Не удалось отправить запланированное сообщение")
            
            # Завершаем работу бота после отправки сообщения
            _log.info("Сообщение отправлено, завершаем работу бота...")
            await self.close()
                
            
        except asyncio.CancelledError:
            # Обработка отмены задачи (например, при выключении бота)
            _log.info("Планировщик сообщений остановлен по запросу")
            
        except Exception as e:
            # Обработка любых других ошибок в планировщике
            _log.exception("Критическая ошибка в планировщике сообщений: %s", e)


# Главная функция запуска бота
def main() -> None:
    """
    Главная функция запуска Discord бота
    Настраивает логирование и запускает клиент
    """    
    try:
        # Загружаем конфигурацию из .env
        try:
            config = load_env_config()
        except (FileNotFoundError, IOError, ValueError) as e:
            _log.error("Ошибка загрузки конфигурации: %s", e)
            sys.exit(1)
        
        # Парсим аргументы командной строки
        args = parse_args()
        
        # Определяем ID канала на основе выбора пользователя
        channel_key = 'CHAT_CHANNEL_ID' if args.channel == 'chat' else 'PRIVATE_CHANNEL_ID'
        channel_id = int(config[channel_key])
        channel_name = 'общий канал' if args.channel == 'chat' else 'приватный канал'
        
        # Определяем текст сообщения
        if args.file:
            # Читаем сообщение из файла
            try:
                message_text = read_message_from_file(args.file)
                _log.info("📁 Сообщение загружено из файла: %s", args.file)
            except (FileNotFoundError, IOError, ValueError) as e:
                _log.error(e)
                sys.exit(1)
        else:
            # Используем сообщение из аргументов и обрабатываем escape-последовательности
            message_text = process_message_text(args.message_text)
        
        # Парсим время
        try:
            send_time = parse_time(args.send_time)
        except ValueError as e:
            _log.error("Ошибка в формате времени: %s", e)
            sys.exit(1)
        
        _log.info("🚀 Запуск Discord бота...")
        _log.info("📝 Сообщение: '%s'", message_text.replace('\n', '\\n'))
        _log.info("📺 Канал: %s (ID: %d)", channel_name, channel_id)
        _log.info("⏰ Время отправки: %s МСК", send_time.strftime('%H:%M:%S'))
        
        # Создание экземпляра клиента бота с параметрами
        client: MyClient = MyClient(
            message_text=message_text,
            send_time=send_time,
            channel_id=channel_id
        )

        # Запускаем бота с токеном из конфигурации
        client.run(config['TOKEN'])
        
    except KeyboardInterrupt:
        _log.info("Бот остановлен пользователем (Ctrl+C)")
        
    except discord.LoginFailure:
        _log.error("Ошибка авторизации: проверьте правильность токена в файле .env")
        
    except Exception as e:
        _log.exception("Критическая ошибка при запуске бота: %s", e)


# Точка входа в программу
if __name__ == "__main__":
    main()