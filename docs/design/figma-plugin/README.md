# Плагин Figma: десктоп-экраны MemSearch

Рисует в файле Figma настоящие слои (не картинку): страница **«Desktop — MemSearch»**
с 9 экранами 1440 px на auto-layout, компонентами и стилями.

| Что создаётся | |
|---|---|
| Стили цветов | `MemSearch/primary`, `bg`, `surface`, `soft`, `text`, `muted`… — из мобильных «(Design)»-фреймов |
| Стили текста | `MemSearch/Display 32` … `Label 11`, шрифт Golos Text (если его нет — Inter) |
| Компоненты | `Button/Primary`, `Secondary`, `Outline`; `Chip/Selected`, `Default`; `Tag/Violet`, `Pink`, `Blue`, `Gray`; `Video card`; `Sidebar` с вариантами `Active=Home / Spaces / Profile` |
| Экраны | Home, Search results, Spaces, Profile + Connect Telegram, Sign in, Create account, Forgot password, Check your email, Add your first video |

## Как запустить (Figma Desktop, один раз)

1. Скачайте папку `docs/design/figma-plugin` из ветки `feat/sprint-5-ml`
   (нужны `manifest.json` и `code.js`).
2. Откройте файл MemSearch в **приложении** Figma (в браузере локальные плагины не запускаются).
3. Меню → **Plugins → Development → Import plugin from manifest…** → выберите `manifest.json`.
4. **Plugins → Development → MemSearch Desktop** — через несколько секунд появится новая страница.

Повторный запуск создаёт ещё одну страницу и обновляет стили, старые экраны не трогает.

## Изменить и пересобрать

Правки — в `src.js`, обложки — `images/*.jpg` (кадры коллекции 9:16). Затем
`python build.py` собирает `code.js`.
