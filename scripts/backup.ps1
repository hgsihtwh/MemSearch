# Резервная копия PostgreSQL из compose. Запуск: powershell -File scripts/backup.ps1 [-Directory каталог]
# Хранятся 7 копий: по одной на день недели, через неделю файл заменяется новым.
param([string]$Directory = "backups")
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
New-Item -ItemType Directory -Force $Directory | Out-Null
$day = [int](Get-Date).DayOfWeek
if ($day -eq 0) { $day = 7 }
$part = Join-Path $Directory "memsearch.part"
$file = Join-Path $Directory "memsearch-day$day.dump"
# PowerShell 5.1 портит двоичные данные при перенаправлении, поэтому вывод пишет cmd.
# Пароль не нужен: внутри контейнера вход через локальный сокет.
cmd /c "docker compose exec -T postgres sh -c ""exec pg_dump -U `$POSTGRES_USER -d `$POSTGRES_DB -Fc"" > ""$part"""
if ($LASTEXITCODE) { throw "pg_dump завершился с кодом $LASTEXITCODE" }
# Старая копия заменяется, только если новая читается.
cmd /c "docker compose exec -T postgres pg_restore -l < ""$part"" > nul"
if ($LASTEXITCODE) { throw "Новая копия не читается, прежняя сохранена" }
Move-Item -Force $part $file
Write-Output "Копия сохранена: $file"
