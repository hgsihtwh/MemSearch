#!/bin/sh
# Резервная копия PostgreSQL из compose. Запуск: scripts/backup.sh [каталог]
# Хранятся 7 копий: по одной на день недели, через неделю файл заменяется новым.
set -eu
cd "$(dirname "$0")/.."
dir=${1:-backups}
umask 077 # в копии личные данные пользователей
mkdir -p "$dir"
file="$dir/memsearch-day$(date +%u).dump"
# Пароль не нужен: внутри контейнера вход через локальный сокет.
docker compose exec -T postgres sh -c \
  'exec pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$dir/memsearch.part"
# Старая копия заменяется, только если новая читается.
docker compose exec -T postgres pg_restore -l < "$dir/memsearch.part" > /dev/null
mv -f "$dir/memsearch.part" "$file"
echo "Копия сохранена: $file"
