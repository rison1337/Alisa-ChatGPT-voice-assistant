# GPT-Live на колонке

В мастере нативной установки выберите **GPT-Live API**. Если клиент уже установлен, закройте голосовой чат, обновите компоненты и выберите сервис в настройках.

```bash
alisa native install components
alisa native provider openai-live
alisa native start
alisa native verify
```

При первом подключении укажите ключ командой `alisa native login`. GPT-Live и OpenAI Realtime могут использовать один ключ API-проекта. Модели, настройки поиска, голоса и чаты сохраняются отдельно.

«Алиса, открой чат» начинает сеанс, «Алиса, закрой чат» завершает его. GPT-Live получает микрофон и воспроизводит ответ одновременно. Короткие поддакивания вроде «угу» генерирует сама модель в зависимости от разговора. Чтобы перебить ответ, начните говорить.

По умолчанию используются `gpt-live-1.1`, голос Brise и веб-поиск через `gpt-6-luna`. Другой голос можно выбрать через `alisa native voice cedar` или в веб-панели. Голос меняется со следующего сеанса.

```bash
alisa native provider openai-live --model gpt-live-1.1 --search-model gpt-6-luna
alisa native provider openai-live --web-search off
alisa native provider openai
```

Поиск выполняется в OpenAI через делегирование Responses с инструментом `web_search`. Если API передал URL-цитаты, они видны в веб-панели. Для подключения используется официальный GPT-Live WebRTC. Установщик не добавляет аудиофайлы разговоров. Для возобновления чата станция хранит до 8 КиБ последних текстовых фрагментов на чат, максимум 64 чата. Запись сеанса в API выключена.

[Документация GPT-Live](https://developers.openai.com/api/docs/guides/live) · [Голоса](https://developers.openai.com/api/docs/guides/live-conversations#voice-options) · [Тарификация](https://developers.openai.com/api/docs/pricing)
