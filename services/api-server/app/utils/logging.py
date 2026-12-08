"""
Модуль логирования для API Server.
Настраивает структурированное логирование с форматированием и уровнями.
"""
import logging
import os
import sys


def setup_logging(level: str = os.getenv("LOG_LEVEL", "INFO")) -> logging.Logger:
    """ 
    Настраивает и возвращает логгер для приложения.
    
    Args:
        level: Уровень логирования (DEBUG, INFO, WARNING, ERROR, CRITICAL)
    
    Returns:
        Настроенный логгер
    """
    # Создаем логгер
    logger = logging.getLogger("app")
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    
    # Очищаем существующие хендлеры
    logger.handlers.clear()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    
    # Формат логов
    formatter = logging.Formatter(
        fmt="%(asctime)s │ %(levelname)-8s │ %(name)s │ %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )
    
    # Консольный хендлер
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)
    
    # Предотвращаем дублирование логов
    logger.propagate = False
    
    return logger


# Глобальный логгер
logger = setup_logging()


def get_logger(name: str = None) -> logging.Logger:
    """
    Возвращает дочерний логгер с указанным именем.
    
    Args:
        name: Имя модуля (например, "routers.users")
    
    Returns:
        Дочерний логгер
    """
    if name:
        return logging.getLogger(f"app.{name}")
    return logger
