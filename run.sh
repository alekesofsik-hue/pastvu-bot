#!/bin/bash
# Скрипт для запуска бота с активированным виртуальным окружением

cd "$(dirname "$0")"

# Проверяем наличие запущенных процессов
RUNNING=$(ps aux | grep -E "pastvu_telegram_bot\.py" | grep -v grep)
if [ -n "$RUNNING" ]; then
    echo "⚠ Предупреждение: обнаружены запущенные экземпляры бота:"
    echo "$RUNNING"
    echo ""
    read -p "Продолжить запуск? (y/N): " -n 1 -r
    echo
    if [[ ! $REPLY =~ ^[Yy]$ ]]; then
        echo "Запуск отменён. Используйте './check_bot.sh' для проверки процессов."
        exit 1
    fi
fi

# Активируем виртуальное окружение
source venv/bin/activate

# Проверяем наличие токена
if [ -z "$TELEGRAM_BOT_TOKEN" ] && [ ! -f .env ]; then
    echo "Ошибка: файл .env не найден или TELEGRAM_BOT_TOKEN не установлен"
    echo "Создайте файл .env с токеном бота"
    exit 1
fi

# Запускаем бота
python pastvu_telegram_bot.py

