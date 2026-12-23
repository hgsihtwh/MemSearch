# Руководство администратора

Команды выполняются из корня репозитория. Подробности о локальном окружении — в [README](../README.md).

## Запуск

Нужны Docker с Compose v2 и свободное место: только модели занимают около 7 ГБ.

1. Скопируйте `.env.example` в `.env` и задайте `POSTGRES_PASSWORD`.
2. Запустите сервисы:

   ```sh
   docker compose up -d --build
   docker compose ps
   ```

3. Проверьте сервер: `http://localhost:8000/api/v1/health` отвечает `{"status":"ok","database":"ok"}`.
4. Откройте сайт: `http://localhost:5173`.

| Сервис | Что делает |
|---|---|
| `postgres` | База: аккаунты, ролики, тексты, векторы |
| `redis` | Очередь обработки и ограничение частоты запросов |
| `backend` | API; при старте применяет миграции |
| `worker` | Скачивает и обрабатывает ролики; видео и звук удаляет после обработки |
| `ml` | Модели речи, текста в кадре и векторов; скачиваются при первом обращении |
| `mailpit` | Показывает письма при локальной работе: `http://localhost:8025` |
| `frontend` | Сайт; запросы `/api` передаёт в `backend` |

Порты открыты только для этого компьютера. На сервере перед `frontend` поставьте обратный прокси
с HTTPS: без него не работают установка на телефон и расширение браузера.

## Настройки (`.env`)

| Переменная | Назначение |
|---|---|
| `POSTGRES_PASSWORD` | Пароль базы, обязателен. После создания базы замена в `.env` его не меняет |
| `PUBLIC_URL` | Адрес сайта для ссылок в письмах |
| `ML_URL` | Адрес ML-сервиса. Если он запущен на видеокарте вне Docker — `http://host.docker.internal:8100` |
| `SMTP_*` | Почтовый сервер. По умолчанию письма остаются в Mailpit и наружу не уходят |
| `ADMIN_TOKEN` | Ключ методов администратора. Пустой — методы закрыты |
| `BOT_TOKEN` | Общий секрет сервера и бота, не токен Telegram |
| `TELEGRAM_BOT_USERNAME` | Имя бота для ссылок входа и подключения |
| `MEMSEARCH_LLM_*` | Языковая модель для описаний, тегов и тем. Без ключа ролики обрабатываются без них |
| `MEMSEARCH_PROXY` | Прокси для скачивания с платформ |

`BOT_TOKEN` и `ADMIN_TOKEN` — случайные строки, например `openssl rand -hex 32`. Файл `.env` не
попадает в Git; не пересылайте его.

После изменения настроек выполните `docker compose up -d`.

## Telegram-бот

Бот запускается отдельно от Compose: ему нужен доступ к Telegram, поэтому он может работать на
другом сервере.

1. Создайте бота у [@BotFather](https://t.me/BotFather), его имя запишите в `TELEGRAM_BOT_USERNAME`.
2. Задайте переменные окружения для бота:

   | Переменная | Значение |
   |---|---|
   | `TELEGRAM_BOT_TOKEN` | Токен от BotFather |
   | `BOT_TOKEN` | Тот же секрет, что у сервера |
   | `API_URL` | Адрес API, по умолчанию `http://localhost:8000/api/v1` |
   | `TELEGRAM_PROXY` | Прокси до Telegram, например `socks5://host:1080`; необязательно |

3. Запустите: `uv run --locked python -m bot.main`.

Одновременно должен работать один экземпляр бота.

## Расширение браузера

Сборка не нужна. В Chrome откройте `chrome://extensions`, включите режим разработчика, нажмите
«Загрузить распакованное» и выберите папку `extension/`.

## Очередь и ошибки обработки

Методы администратора требуют заголовок `X-Admin-Token`:

- `GET /api/v1/admin/jobs?status=failed` — задания с причиной ошибки, временем и числом попыток;
- `GET /api/v1/admin/feedback` — оценки результатов поиска в CSV.

Временные сбои worker повторяет сам. После этого обработку перезапускает владелец ролика кнопкой
«Повторить» на его странице.

## Резервные копии

```sh
sh scripts/backup.sh                                                  # Linux
powershell -ExecutionPolicy Bypass -File scripts\backup.ps1           # Windows
```

Копия сохраняется в `backups/`; другой каталог передаётся параметром. Хранятся 7 копий, по одной на
день недели: `memsearch-day1.dump` — понедельник, `memsearch-day7.dump` — воскресенье. Через неделю
файл заменяется новым, и только если новая копия читается. В копиях есть личные данные, храните их
как базу. Копируйте их и на другой диск: копия рядом с базой не спасёт от поломки диска.

Превью роликов в копию не входят, они лежат в томе `storage`.

Ежедневный запуск в 3:00 настраивается один раз:

```sh
# Linux, crontab -e
0 3 * * * cd /путь/к/MemSearch && sh scripts/backup.sh >> backups/backup.log 2>&1
```

```powershell
# Windows
schtasks /Create /SC DAILY /ST 03:00 /TN "MemSearch backup" /TR "powershell -ExecutionPolicy Bypass -File C:\путь\MemSearch\scripts\backup.ps1"
```

## Восстановление

Сначала восстановите копию в отдельную базу и проверьте её. Рабочая база при этом не меняется.
Если в `.env` другой пользователь, замените `memsearch` после `-U`.

```sh
docker compose cp backups/memsearch-day1.dump postgres:/tmp/restore.dump
docker compose exec postgres createdb -U memsearch memsearch_restored
docker compose exec postgres pg_restore -U memsearch -d memsearch_restored --no-owner --exit-on-error /tmp/restore.dump
docker compose exec postgres psql -U memsearch -d memsearch_restored -c "SELECT count(*) FROM clips"
```

Чтобы перейти на неё, укажите `POSTGRES_DB=memsearch_restored` в `.env` и выполните
`docker compose up -d`. Прежняя база останется на месте.

## Типовые сбои

| Что видно | Что проверить |
|---|---|
| `/health` отвечает 503 | База недоступна: `docker compose ps`, `docker compose logs --tail=100 postgres` |
| Ошибка `bind` при запуске | Порт занят: задайте другой `POSTGRES_PORT`, `REDIS_PORT`, `BACKEND_PORT` или `FRONTEND_PORT` |
| Ролики долго «в очереди» | Работают ли `worker` и `redis`: `docker compose logs --tail=100 worker` |
| Поиск не отвечает, ролики с ошибкой обработки | ML-сервис: `docker compose logs --tail=100 ml`. При первом запуске он скачивает модели |
| Не приходят письма | Без настроек `SMTP_*` письма лежат в Mailpit |
| У новых роликов нет описаний и тегов | Заданы ли `MEMSEARCH_LLM_*` |
| «Telegram-бот не настроен» | Пуст `TELEGRAM_BOT_USERNAME` |
| Бот пишет, что MemSearch недоступен | Журнал бота: статус 401 — разный `BOT_TOKEN` у бота и сервера, статус 0 — неверный `API_URL` или сервер не запущен |

`docker compose down` останавливает сервисы и сохраняет данные. `docker compose down -v` безвозвратно
удаляет базу, превью и модели.
