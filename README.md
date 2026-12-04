# PovarMods — Автосборщик 30-дневной истории планок (poliroid.me → GitHub → мод)

Схема: **GitHub Actions** раз в сутки забирает планки отметок (65/85/95/100%) и мастерства (3/2/1/Мастер) для сервера **RU (Мир Танков / Lesta)** из открытого API `poliroid.me`, копит 30-дневный архив и публикует один сжатый файл `docs/thresholds_30d.json.gz` (~100–200 КБ). Мод раз в сутки скачивает **только этот файл** с GitHub и не обращается к `poliroid.me`.

**Ключи и секреты не нужны.** Если `poliroid.me` ляжет или сменит формат — игроки продолжат получать последний архив с GitHub, а чинить нужно только `collect_lesta_thresholds.py` (мод пересобирать не надо).

## Что сделать на GitHub (5 минут, один раз)

1. **Создай публичный репозиторий**, например `povarmods-marks-feed` (кнопка *New repository* → Public → Create).
2. **Залей в корень репозитория содержимое этой папки:** `collect_lesta_thresholds.py` и папку `.github/workflows/` (с файлом `update_thresholds.yml`). Проще всего: *Add file → Upload files* и перетащить файлы вместе с папкой `.github`.
3. **Разреши Actions писать в репозиторий:** *Settings → Actions → General → Workflow permissions → Read and write permissions → Save*.
4. **Первый запуск с бэкфиллом (заполнит прошлые 30 дней сразу):**
   *Actions → Update Lesta 30-Day Thresholds → Run workflow* → поставь галочку **backfill** → *Run workflow*. Займёт ~5–10 минут.
   После завершения в репозитории появится `docs/thresholds_30d.json` и `docs/thresholds_30d.json.gz`.
5. **Дальше ничего делать не надо** — workflow сам запускается каждое утро в **04:45 МСК** (`cron: 45 1 * * *`) и дописывает новый день.
6. **Подключи ссылку в моде:**
   ```text
   https://raw.githubusercontent.com/<ТВОЙ_ЛОГИН>/<ИМЯ_РЕПО>/main/docs/thresholds_30d.json.gz
   ```
   - **Для всех игроков:** впиши URL в `DEFAULT_THRESHOLDS_FEED_URL` в `src/thresholds_api.py` и пересобери `.mtmod`.
   - **Для теста без пересборки:** добавь в `%APPDATA%\Lesta\MirTankov\mods\povarmods_marks_mastery\config.json`:
     ```json
     "thresholdsFeedUrl": "https://raw.githubusercontent.com/<ТВОЙ_ЛОГИН>/<ИМЯ_РЕПО>/main/docs/thresholds_30d.json.gz"
     ```

> GitHub отключает расписание в репозиториях без активности 60 дней, но ежедневный коммит с данными это предотвращает.

## Формат архива

```json
{"schema": 1, "days": {"2026-12-04": {"<intCD>": [d65, d85, d95, d100, x3, x2, x1, xMaster]}}}
```
`d*` — урон для отметок 65/85/95/100%, `x*` — опыт для мастерства 3/2/1/Мастер. Хранится не более 30 дней.

## Локальный запуск

```powershell
python collect_lesta_thresholds.py                 # ежедневный срез
python collect_lesta_thresholds.py --backfill      # разовое заполнение 30 дней
python collect_lesta_thresholds.py --backfill --limit 25 --out test_out   # быстрая проверка
```

## Откуда данные

`poliroid.me` API v2 (кластер `ru`): `/gunmarks/api/v2/data/ru/vehicles/65,85,95,100`, `/mastery/api/v2/data/ru/vehicles` (срез на сегодня) и `/…/vehicle/{id}` (история 35 дней по одному танку). Если большой «общий» ответ приходит обрезанным, сборщик сохраняет полные записи и добирает недостающие танки поштучно.
