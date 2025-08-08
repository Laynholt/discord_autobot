import random
import discord
import asyncio
import pytz
import sys
from datetime import datetime, time, timedelta

from utils import load_env_config
from logger import setup_logging


_log = setup_logging()


class MyClient(discord.Client):
    """
    Кастомный клиент Discord бота с функцией автоматической отправки сообщений
    в рабочие дни в случайное время
    """
    
    def __init__(self, channel_id: int, *args, **kwargs):
        """
        Инициализация клиента с дополнительными параметрами для планировщика
        
        Args:
            channel_id (int): ID канала для отправки сообщения
        """
        super().__init__(*args, **kwargs)
        # Флаг для предотвращения множественного запуска планировщика
        self.scheduler_running: bool = False
        # Часовой пояс Москвы для корректной работы с местным временем
        self.moscow_tz: pytz.BaseTzInfo = pytz.timezone('Europe/Moscow')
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

    def get_random_time_in_range(self, start_time: time, end_time: time) -> time:
        """
        Генерирует случайное время между заданными временными границами
        с точностью до секунды
        
        Args:
            start_time (datetime.time): Начальное время диапазона (например, 10:30:00)
            end_time (datetime.time): Конечное время диапазона (например, 12:00:00)
            
        Returns:
            datetime.time: Случайно сгенерированное время в заданном диапазоне
        """
        # Конвертируем время в количество секунд с начала дня
        # Это позволяет легко работать с диапазонами времени
        start_seconds: int = (start_time.hour * 3600 + 
                             start_time.minute * 60 + 
                             start_time.second)
        end_seconds: int = (end_time.hour * 3600 + 
                           end_time.minute * 60 + 
                           end_time.second)
        
        # Генерируем случайное количество секунд в заданном диапазоне
        random_seconds: int = random.randint(start_seconds, end_seconds)
        
        # Конвертируем секунды обратно в часы, минуты и секунды
        hours: int = random_seconds // 3600
        minutes: int = (random_seconds % 3600) // 60
        seconds: int = random_seconds % 60
        
        generated_time = time(hours, minutes, seconds)
        _log.debug("Сгенерировано случайное время: %s", generated_time.strftime('%H:%M:%S'))
        return generated_time

    def is_weekday(self, date: datetime) -> bool:
        """
        Проверяет, является ли указанная дата рабочим днем (понедельник-пятница)
        
        Args:
            date (datetime): Дата для проверки
            
        Returns:
            bool: True если это рабочий день (пн-пт), False если выходной (сб-вс)
        """
        # weekday() возвращает: 0=понедельник, 1=вторник, ..., 6=воскресенье
        # Рабочие дни: 0-4 (понедельник-пятница)
        is_working_day = date.weekday() < 5
        _log.debug("Проверка дня недели для %s: %s", 
                  date.strftime('%Y-%m-%d'), 
                  "рабочий день" if is_working_day else "выходной")
        return is_working_day

    async def wait_until_next_day(self, start_datetime: datetime) -> None:
        """
        Ожидает до диапазона следующего дня.
        Args:
            start_datetime (datetime): Начало диапазона следующего дня.
        """
        current_datetime: datetime = datetime.now(self.moscow_tz)
        
        if current_datetime > start_datetime:
            start_datetime += timedelta(days=1)
        
        time_difference = start_datetime - current_datetime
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
        Работает в бесконечном цикле и отправляет сообщения в случайное время
        в рабочие дни между 10:30 и 12:00 по московскому времени
        """
        # Настройки планировщика
        message_text = '+'
        
        start_time: time = time(10, 30, 0)    # Начало временного окна (10:30:00)
        end_time: time = time(12, 0, 0)       # Конец временного окна (12:00:00)
        
        _log.info("Планировщик автоматических сообщений запущен")
        _log.info("Настройки: отправка в рабочие дни (пн-пт) с %s до %s МСК", 
                 start_time.strftime('%H:%M'), end_time.strftime('%H:%M'))
        
        # Основной цикл планировщика
        while True:
            try:
                # Получаем текущую дату и время в московском часовом поясе
                moscow_now: datetime = datetime.now(self.moscow_tz)
                _log.debug("Текущее время в Москве: %s", moscow_now.strftime('%Y-%m-%d %H:%M:%S'))
                
                start_datetime: datetime = moscow_now.replace(
                    hour=start_time.hour,
                    minute=start_time.minute,
                    second=start_time.second,
                    microsecond=0  # Обнуляем микросекунды для точности
                )
                end_datetime: datetime = moscow_now.replace(
                    hour=end_time.hour,
                    minute=end_time.minute,
                    second=end_time.second,
                    microsecond=0  # Обнуляем микросекунды для точности
                )
                
                # Проверяем, является ли сегодня рабочим днем
                if self.is_weekday(moscow_now):
                    # Проверяем, что сейчас время в диапазоне
                    if start_datetime <= moscow_now <= end_datetime:
                        # Генерируем случайное время отправки в заданном диапазоне
                        target_time: time = self.get_random_time_in_range(
                            start_time=time(
                                moscow_now.hour,
                                moscow_now.minute,
                                moscow_now.second + 3
                            ),
                            end_time=end_time
                        )
                        
                        # Создаем полную дату и время для отправки сегодня
                        target_datetime: datetime = moscow_now.replace(
                            hour=target_time.hour,
                            minute=target_time.minute,
                            second=target_time.second,
                            microsecond=0  # Обнуляем микросекунды для точности
                        )
                        
                        # Проверяем, не прошло ли уже запланированное время сегодня
                        if target_datetime > moscow_now:
                            # Вычисляем количество секунд до запланированного времени
                            time_difference: timedelta = target_datetime - moscow_now
                            wait_seconds: float = time_difference.total_seconds()
                            
                            # Форматируем время ожидания для удобного отображения
                            hours_to_wait = int(wait_seconds // 3600)
                            minutes_to_wait = int((wait_seconds % 3600) // 60)
                            seconds_to_wait = int(wait_seconds % 60)
                            
                            # Выводим информацию о запланированной отправке
                            _log.info("Следующее сообщение запланировано на %s МСК", 
                                    target_datetime.strftime('%d.%m.%Y в %H:%M:%S'))
                            _log.info("Время ожидания: %dч %dм %dс", 
                                    hours_to_wait, minutes_to_wait, seconds_to_wait)
                            
                            # Ждем до запланированного времени
                            await asyncio.sleep(wait_seconds)
                            
                            # Получаем точное время отправки для сообщения
                            current_moscow_time: datetime = datetime.now(self.moscow_tz)
                            
                            _log.info("Отправка запланированного сообщения...")
                            
                            # Отправляем сообщение
                            success: bool = await self.send_message_to_channel(
                                channel_id=self._channel_id, message_content=message_text
                            )
                            
                            if success:
                                _log.info("Автоматическое сообщение успешно отправлено в %s МСК", 
                                        current_moscow_time.strftime('%H:%M:%S'))
                            else:
                                _log.error("Не удалось отправить запланированное сообщение")
                        
                        else:
                            # Если время уже прошло, выводим информацию
                            _log.info("Запланированное время (%s) уже прошло сегодня, ожидание следующего дня", 
                                    target_time.strftime('%H:%M:%S'))
                else:
                    # Сегодня выходной день
                    weekday_names: list[str] = [
                        'Понедельник', 'Вторник', 'Среда', 'Четверг', 
                        'Пятница', 'Суббота', 'Воскресенье'
                    ]
                    today_name: str = weekday_names[moscow_now.weekday()]
                    _log.info("Сегодня %s (выходной день), автоматические сообщения не отправляются", 
                             today_name)
                
                # Ждем до следующего диапазона
                await self.wait_until_next_day(start_datetime)
                
            except asyncio.CancelledError:
                # Обработка отмены задачи (например, при выключении бота)
                _log.info("Планировщик сообщений остановлен по запросу")
                break
                
            except Exception as e:
                # Обработка любых других ошибок в планировщике
                _log.exception("Критическая ошибка в планировщике сообщений: %s", e)
                _log.info("Попытка перезапуска планировщика через 5 минут...")
                await asyncio.sleep(300)  # 300 секунд = 5 минут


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
        
        # Определяем ID канала
        channel_id = int(config['CHAT_CHANNEL_ID'])          
        _log.info("🚀 Запуск Discord бота...")
        
        # Создание экземпляра клиента бота с параметрами
        client: MyClient = MyClient(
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