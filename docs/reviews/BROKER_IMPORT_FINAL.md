# Финальное ревью фичи: импорт истории сделок из брокерского отчёта

- **Ветка:** `feature/broker-import`
- **HEAD:** `45836a0`, 24 коммита от `master`
- **Дата re-review:** 2026-11-22
- **Ревьюер:** независимый финальный субагент
- **План:** [`BROKER_IMPORT_PLAN.md`](../BROKER_IMPORT_PLAN.md)
- **Прогресс:** [`BROKER_IMPORT_PROGRESS.md`](../BROKER_IMPORT_PROGRESS.md)
- **Отчёты этапов:** [`reviews/`](.) (0, 1, 2a–2c, 3, 4, 5a)
- **Пользовательская документация:** [`BROKER_IMPORT.md`](../BROKER_IMPORT.md)

## Вердикт

**PASS.** Critical и Required нет. Все пять Required первого финального
ревью закрыты, проверены независимо и покрыты тестами. Фича готова к merge.

Приёмка 2025 воспроизводится: 160 импортированных сделок, 7 пропусков,
0 ошибок, цепочка 36 `OK` / 3 `UNSUPPORTED` / 2 `CORPORATE_ACTION`.
Финальные прогоны: backend **744 passed**, frontend **292 passed**,
`ruff check`/`format --check` и production build — зелёные.

## Проверено

| Проверка | Результат |
|---|---|
| `pytest -q` (весь backend) | **744 passed**, exit 0 |
| Targeted parser + fixture + commit | зелёные, включая новые limit/income/allow_skips тесты |
| `ruff check app tests` | All checks passed |
| `ruff format --check app tests` | 164 files already formatted |
| `npm run test:ci` (Edge, headless) | **292 SUCCESS** |
| `npm run build` | production build без ошибок и предупреждений |
| `verify.ps1 -BackendOnly` / `-FrontendOnly` | по сообщению автора: 744 / 292, exit 0; компоненты перепроверены выше |
| `git grep` по исходной фамилии в HEAD | пусто |
| `git ls-files '*.xls*'` | только `backend/tests/fixtures/broker/tbank_2025_sanitized.xlsx` |
| Forged XLSX `A1:XFD1048576` | `SHEET_TOO_LARGE` до `load_workbook`, без зависания |
| Файл без `<dimension>` с клеткой `XFD1048576` | фактическая проверка после загрузки отклоняет за 0.2 с |
| Merged `A1:ZZ100000` | `SHEET_TOO_LARGE`, счётчики диапазонов/клеток |
| Сбой bondization + `allow_skips=True` | затронутая облигация пропущена с warning, остальные сделки импортированы |
| Импорт облигации с купоном | `income` не изменён; амортизация синхронизирована |
| Обычный `create_from_moex` с купоном | купон создаётся (поведение API не сломано) |
| PII-скан фикстуры | SHA-256 токенов по `xl/**` и `docProps/**`, включая `sharedStrings`; A5 — плейсхолдер |
| Точки входа `/import` | portfolio/settings specs: `href="/import"`, `aria-label`, tabIndex |

## Закрытие Required первого review

| Required | Статус | Доказательство |
|---|---|---|
| **R1. PII-литерал** | ✅ закрыт для HEAD | `576457f`: литерал удалён, тест переведён на SHA-256 токенов `xl/**`/`docProps/*`; `git grep` по исходной фамилии в HEAD пуст; реальный отчёт не отслеживается. Остаточное замечание — история и хэш, см. Optional 1–2. |
| **R2. Лимиты XLSX** | ✅ закрыт | `576457f`: preflight `dimension`/merged/XML и фактическая проверка после загрузки; 10 000 строк, 256 колонок, 20 000 merged-диапазонов, 5 000 000 клеток, XML ≤ 32 МБ; тесты на forged `XFD1048576`, merged `A1:ZZ100000` и файл с «лгущей» dimension. |
| **R3. `allow_skips`** | ✅ закрыт | `fb14e8b`: `UNRESOLVED`, отсутствие MOEX-клиента, сбой создания актива и bondization пропускаются с warning; без флага — безопасные 400/502. Тесты на оба режима; UI-подсказка 502 теперь соответствует поведению. |
| **R4. `income`** | ✅ закрыт | `fb14e8b`: импорт вызывает bondization с `include_coupons=False`; амортизация синхронизируется, `income` не меняется. Обычные `create_from_moex`/`refresh_asset` по-прежнему создают купоны; тесты на оба пути. |
| **R5. План/доки/точки входа** | ✅ закрыт | `32abd26`: ссылка «Импорт отчёта» в «Портфеле», карточка «Импорт истории сделок» в «Настройках», тесты `href="/import"`/`aria-label`; `45836a0`: план и `BROKER_IMPORT.md` фиксируют локальный маппинг и MOEX-поиск после merge. |

## Critical

Нет.

## Required

Нет.

## Optional

1. **История git всё ещё содержит PII-литерал.** `git log -S` находит его в
   `a457320` (добавление) и `576457f` (удаление), хотя HEAD чист. У ветки нет
   upstream; если она будет опубликована, перед push/merge нужно переписать
   историю (rebase/amend) или осознанно принять, что фамилия осталась в старых
   коммитах. Для локального merge это не блокирует.
2. **SHA-256 одной фамилии в тесте — псевдонимизация, а не анонимизация.**
   Хэш без соли перебирается по словарю русских фамилий. Для публичного
   репозитория лучше убрать фингерпринт и проверять структурные признаки PII
   (счёт/договор/адрес/телефон/email/ФИО), а не один токен.
3. **Поздние пропуски и `chain_ok`.** Если bondization/создание актива падает
   уже после preview, `allow_skips` пропускает сделки, но `BrokerImportResult`
   всё ещё отдаёт `chain_ok`/`requires_confirmation` из preview. Добавить
   признак «импорт неполный» или пересчитать цепочку после поздних пропусков.
4. **N HTTP-вызовов bondization внутри write-транзакции.** Предзагрузка/кэш
   графика или вынос за транзакцию снизят latency и риск отказа на плохой сети.
5. **Snapshots:** сбой `_refresh_snapshots` логируется, но повторный no-op
   импорт его не чинит; значения snapshot в приёмке не сверяются; `today_local`
   оставляет тесты зависимыми от календарной даты.
6. **Нет end-to-end «reset → импорт года открытия»:** прошлый год в 5a
   моделируется посевом из 3.1. Ограничение описано.
7. **Upload hardening:** 20 МБ проверяются после multipart-разбора (Starlette
   может спулить файл на диск); XML entity expansion отдельно не ограничен
   (`defusedxml` не установлен); `.gitignore` исключает весь каталог фикстур,
   а не точный файл.
8. **N+1:** `session.get(Asset, asset_id)` на каждую сделку в
   `_build_operations`; при больших отчётах лучше заранее сложить активы в dict.
9. **Мёртвый/избыточный код:** `ChainStatus.TRANSFER`, недостижимая ветка
   `computed_closing != report_closing`, дубли счётчиков
   `deals_importable`/`deals_import`, `find_column`, `_normalize_price`.
10. **UI и `UNRESOLVED`:** API/CLI с `allow_skips` пропускают неизвестный код, а
    UI всё равно требует ручного маппинга (это задокументировано). Можно
    добавить явную кнопку «пропустить без маппинга».
11. **Responsive/a11y:** нет автоматизированной проверки `/import` на 360/1280
    px, клавиатуре и консоли; есть DOM-тесты ARIA и медиа-запрос.
12. **Документация:** AKD виден в preview, но не пишется в `note`; `SHEET_TOO_LARGE`
    в API отдаёт только безопасные детали (`rows`/merged-счётчики отбрасываются
    фильтром `_SAFE_DETAIL_KEYS`).

## Известные долги после merge

- история git с PII-литералом — переписать перед публикацией ветки;
- хэш фамилии — при желании заменить на структурную PII-проверку;
- N bondization-вызовов, repair snapshots, reset→year-opening E2E;
- значения snapshots и фиксированные часы в тестах;
- server-level body limit и XML hardening;
- N+1 в `_build_operations`;
- `TRANSFER`/недостижимая closing-ветка/дубли счётчиков/мёртвый код;
- responsive/a11y и AKD-в-note;
- `compare_server_default=True`;
- корпоративные действия OZON/OZONOLD — осознанное ограничение v1.

## Итоговая оценка готовности

**Готово к merge.** Функциональное ядро, данные, транзакционность,
идемпотентность, API/CLI/UI, OpenAPI-контракт, обработка ошибок и приёмка 2025
в хорошем состоянии; все Required закрыты, Critical нет. Оставшиеся пункты —
не блокирующие улучшения и известные ограничения, зафиксированные выше и в
`BROKER_IMPORT_PROGRESS.md`.
