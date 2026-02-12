#!/bin/bash
# Скрипт для проверки запущенных экземпляров бота

echo "Проверка запущенных экземпляров бота..."
echo ""

# Ищем процессы бота (Telegram и VK)
PROCESSES=$(ps aux | grep -E "pastvu_(telegram|vk)_bot\.py|run(_vk)?\.sh" | grep -v grep)

if [ -z "$PROCESSES" ]; then
    echo "✓ Экземпляры бота не найдены. Можно запускать."
    exit 0
else
    echo "⚠ Найдены запущенные процессы:"
    echo "$PROCESSES"
    echo ""
    echo "Для остановки используйте:"
    echo "  kill <PID>"
    echo ""
    echo "Или остановите все процессы:"
    echo "  pkill -f pastvu_telegram_bot.py   # Telegram-бот"
    echo "  pkill -f pastvu_vk_bot.py         # VK-бот"
    exit 1
fi

