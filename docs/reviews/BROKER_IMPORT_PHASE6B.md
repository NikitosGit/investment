# Ревью Phase 6b: сверка с 3.1 и adjustment-операции

- **Ветка:** `feature/broker-import`
- **Коммиты:** `544aff8` Phase 6b: reconcile imports to 3.1;
  `c0674ee` Phase 6b: address review findings
- **Дата:** 2026-11-22 (ре-ревью `c0674ee` — 2026-11-22)
- **Ревьюер:** независимый субагент
- **План:** [`BROKER_IMPORT_PLAN.md`](../BROKER_IMPORT_PLAN.md) (§7, §18)
- **Прогресс:** [`BROKER_IMPORT_PROGRESS.md`](../BROKER_IMPORT_PROGRESS.md)
- **Предыдущий этап:** [`BROKER_IMPORT_PHASE6A.md`](BROKER_IMPORT_PHASE6A.md)
- **Scope:** `broker_import_adjustments.py`, `broker_import_{models,resolver,chain,preview,commit}.py`,
  `schemas/broker_import.py`, `scripts/import_broker_report.py`, тесты
  preview/commit/API/acceptance/CLI

## Вердикт

**PASS. Critical и Required нет — R1–R5 закрыты в `c0674ee`.**

Фонды действительно не попадают в БД, REPO/ВНБ/СПБ в полной цепочке
импортируются как обычные сделки, adjustments считаются как
`outgoing - (opening_db + deals_net)`, opening mismatch, `MISSING_IN_DB` и
«сделка без строки 3.1» не маскируются, commit остаётся одной транзакцией,
`income` не меняется. Приёмка 2025 проходит: 161 сделка + 2 adjustment,
позиции сходятся с 3.1 для 40 из 41 ISIN, единственное расхождение —
`TMOS/TQTF` (фонд).

Остались только не блокирующие Optional: устаревшая пользовательская
документация, доверие `ALREADY_APPLIED` только к `external_id` без сверки
количества, приблизительная дата `ADJUST_IN`/cost basis и пары тестовых/
чистовых мелочей. Дополнительно проверен commit каждого года 2022–2026 на
цепочке из его 3.1: расхождения только по фондам, у не-фондов diff = 0.

## Ре-ревью `c0674ee`

| Замечание | Статус | Доказательство |
|---|---|---|
| **R1.** REPO/ВНБ с `board=None` и без локального актива не коммитится | ✅ закрыт | `_resolve_assets` больше не блокирует `not board`: при `WILL_CREATE` площадка берётся из `get_security_info(code)`; `UNRESOLVED` остаётся только без типа stock/bond. Новый `test_repo_without_board_or_local_asset_is_created_via_moex`; независимый пробник: preview `IMPORT`/`WILL_CREATE`, commit **OK 1/1**, актив создан с `TQBR`. |
| **R2.** Повторный preview заново планирует существующий adjustment | ✅ закрыт | `adjustment_external_id` вынесен в models, preview читает `Operation.external_id` и ставит `ALREADY_APPLIED`, `computed_closing = report_closing`; `adjustments_duplicate` в счётчиках; no-op учитывает `already_applied`. Тест: повторный preview — `ALREADY_APPLIED`/duplicate, commit 0/0; пробник с фондами: повторный commit без флагов — **успешный no-op**, не 409. |
| **R3.** Сплит перед продажей даёт ложный `OVERSOLD` | ✅ закрыт | `_simulate` получает positive pre-adjustment (`report_closing - computed_closing`), `ADJUST_IN` датирован `period_from`. Новый `test_split_before_sale_does_not_create_false_oversold`: 10→20, SELL 15, финал **5**, adjustment создан. |
| **R4.** `UNRESOLVED` adjustment пропускается молча | ✅ закрыт | Строка получает `ChainStatus.ADJUSTMENT_UNRESOLVED`/warning, `UNRESOLVED` входит в `adjustments_error`, commit пишет warning. Новый `test_unresolved_adjustment_is_warned_and_skippable`; пробник: preview `can_commit=False`, strict 400, `allow_skips` — success + 2 warning про `MYST`. |
| **R5.** CLI не учитывает adjustments | ✅ закрыт | `ready = can_commit and (deals_importable or adjustments_total)`, печатаются «Корректировки» и `adjustments_created/skipped`; `NO_DEALS` больше не ставится при adjustment-only. Новый CLI-тест: preview exit 0, commit создаёт `ADJUST_IN`. |
| Прогоны | ✅ | targeted **126 passed** (было 122); весь backend **780 passed** (167 с); `ruff check`/`format --check` зелёные; `alembic check` — «No new upgrade operations detected». |
| Scope | ✅ | 14 файлов: сервис/схема/CLI/тесты/progress; frontend, миграций, PII и реального XLSX нет; `git ls-files '*.xlsx'` — только фикстура 2025. |

## Что проверено независимо

| Проверка | Результат |
|---|---|
| targeted preview/commit/API/acceptance/CLI | **126 passed** |
| весь backend `pytest` | **780 passed** (167 с) |
| `ruff check` / `format --check` | чисто, 165 файлов |
| `alembic check` | «No new upgrade operations detected» |
| Фонды в 2022–2026 | только `FXUS/SBGB/SBRB/TMOS/LQDT` (и `IE00BD3QHZ91` как unsupported-остаток); ни один не создан в БД ни сделкой, ни adjustment |
| REPO NVTK в 2025 | `IMPORT`, `VENUE_MAPPED` warning, в полной цепочке позиция 20 = 3.1 |
| REPO CHMF/IRAO/NLMK/TATNP/TRNFP в 2026 | импортируются, adjustments по ним не создаются |
| `MISSING_IN_DB` | на пустой БД 2023–2026 остаются error-строками, `can_commit=False`, adjustments по ним не строятся (ранний `_NO_ADJUSTMENT_STATUSES` + `opening_db != opening_report`) |
| Финальные позиции 2025 | acceptance: 161 сделка + 2 adjustment, расхождение с 3.1 только `TMOS` (фонд); NVTK/OZON/OZONOLD теперь совпадают |
| Финальные позиции 2022–2026 | независимый commit каждого года на цепочке из его входящих 3.1: расхождения **только по фондам** (`IE00BD3QHZ91`, `TMOS/TMOS@`, `SBGB`, `LQDT`); для не-фондов diff = 0 во всех пяти годах |
| `income` при adjustments | не читается/не пишется; создание актива идёт с `sync_coupons=False` |

### Dry-run на реальных отчётах (локально, не коммитятся)

Пустая временная БД / цепочка, смоделированная из входящих остатков 3.1:

| Год | Пустая БД | С цепочкой | Adjustments (с цепочкой) |
|---|---|---|---|
| 2022 | 43 = 5 import / 38 skip, 0 err | то же | 0 |
| 2023 | 46 = 30/16, 0 err | 30/16 | `VKCO IN 10`; дополнительно `US5603172082 OUT 10` |
| 2024 | 130 = 118/11, 1 err (`NBIS` SELL 2) | 119/11, 0 err | `VTBR OUT 99980` (это 2024, не 2026) |
| 2025 | 167 = 160/6, 1 err (`ENPG` SELL 5) | 161/6, 0 err | `OZON IN 2`, `OZONOLD OUT 2` |
| 2026 | 175 = 167/7, 1 err (`RU000A108L81` SELL 1) | 168/7, 0 err | `T IN 36` |

Обе «ошибки» — продажи без входящего остатка **только на пустой БД**: `NBIS`
есть в закрытии 2023 (2 шт.), облигация `RU000A108L81` — в закрытии 2025
(1 шт.); в полной цепочке они импортируются. Реальных ошибок, скрытых
adjustments, не найдено. `T` даёт `+36` только при входящем остатке 4
(`4 + 40 credited - 4 debited = 40`); `VTBR -99980` — 2024, в 2026 VTBR только
покупается. Повторный dry-run после `c0674ee` дал те же цифры.

## Critical

Нет.

## Required

Все пять закрыты в `c0674ee` (см. ре-ревью). Ниже — исходные формулировки
первого ревью `544aff8`, сохранённые для истории.

1. **R1. REPO/ВНБ с пустой площадкой: preview готов, commit — 400.** ✅ **Закрыт.**
   `broker_import_commit.py:425-448`: ветка `or not board` отдавала
   `IMPORT_ASSET_UNRESOLVED`, поэтому MOEX-fallback для `board=None` был
   недостижим. Воспроизведено: REPO `NVTK` без локального актива — preview
   `IMPORT`/`WILL_CREATE`/`can_commit=True`, commit — 400. Теперь площадка
   запрашивается у MOEX, добавлен commit-тест.

2. **R2. Повторный preview заново планирует уже импортированные adjustments.**
   ✅ **Закрыт.** `build_preview` проверяет существующий `external_id` и ставит
   `ALREADY_APPLIED`; no-op учитывает его, поэтому повторный импорт 2025 с
   фондами без флагов больше не даёт 409. Добавлены `adjustments_duplicate`,
   тест повторного preview/commit.

3. **R3. Сплит/консолидация перед сделками ломает валидный отчёт.** ✅ **Закрыт**
   для сплита: `_simulate` получает pre-adjustment, `ADJUST_IN` датирован
   `period_from`; тест 10→20 + SELL 15 даёт финал 5. Остаточные оговорки по
   консолидации и cost basis — в Optional 3–4.

4. **R4. `UNRESOLVED` adjustment при `allow_skips` пропускается молча.**
   ✅ **Закрыт.** Строка остаётся `ADJUSTMENT_UNRESOLVED`/warning, `UNRESOLVED`
   считается в `adjustments_error`, commit добавляет warning; strict-режим
   блокирует, `allow_skips` пропускает явно и с предупреждением.

5. **R5. CLI не знает про adjustments.** ✅ **Закрыт.** Preview готов при
   наличии сделок **или** adjustments, печатаются счётчики, adjustment-only
   отчёт даёт exit 0 и импортируется; добавлен CLI-тест.

## Optional

1. **Пользовательская документация отстала от поведения.** `docs/BROKER_IMPORT.md:43`
   всё ещё говорит, что РЕПО пропускается, а `:249` — про 160 сделок/7
   пропусков. После 6b это неверно (161 + 2 adjustments, REPO NVTK
   импортируется). Обновить или пометить «6b, UI/docs — следующий подэтап».
2. **`ALREADY_APPLIED` доверяет только `external_id`.** Если брокер перевыпустил
   отчёт за тот же период с другим количеством (или ручной маппинг сменил
   актив), preview пометит строку «уже применена» и `OK`, хотя в БД другое
   количество/актив; commit — no-op. Для v1 («тот же файл — no-op») допустимо,
   но стоит сверять `quantity`/`asset_id` существующей операции и иначе давать
   warning/ошибку.
3. **Внутренне противоречивая строка 3.1 маскируется.** Если
   `incoming + credited - debited != outgoing`, но `credited/debited != 0`,
   adjustment всё равно строится, строка становится `OK`. Ошибка отчёта
   отличается от корпоративного действия; стоит оставлять warning или
   отказываться от adjustment.
4. **Дата и cost basis.** `ADJUST_IN` теперь `period_from`, `ADJUST_OUT` —
   `period_to`. Для quantity-only семантики это приемлемо, но если перевод
   пришёл позже продажи, pre-adjustment может скрыть реальный oversell;
   консолидация перед продажей оставляет cost basis проданных бумаг
   pre-consolidation. 3.1 не содержит дат движений — стоит зафиксировать
   допущение в docs.
5. **Частичный `ADJUST_OUT` на облигации.** `face_value_kopecks` берётся на
   `period_to`, bondization для adjustment-only актива не вызывается, средний
   номинал на единицу растёт. Нужен тест на облигацию и решение по
   амортизации/частичному погашению.
6. **Мёртвые/несогласованные счётчики и поля.** `AdjustmentStatus.SKIPPED`
   по-прежнему нигде не присваивается, `counts.adjustments_skipped` в preview
   всегда 0 (в commit это число непланируемых); `note` дублирует `reason`.
7. **Дублирование issue для `ADJUSTMENT_UNRESOLVED`.** `build_adjustments`
   добавляет error-issue, а `_chain_issues` — ещё warning с тем же кодом и
   сообщением; в UI будет две записи. Стоит оставить одну.
8. **CLI и duplicate-only.** `ready` считает `adjustments_total > 0`, включая
   `ALREADY_APPLIED`, поэтому повторный adjustment-only отчёт даёт exit 0, а
   повторный deal-only — exit 2. Мелочь, но поведение стоит выровнять.
9. **Двойной вызов MOEX при fallback площадки.** `get_security_info` для
   `create_board`, затем ещё раз внутри `create_from_moex`; лишние HTTP-вызовы
   в write-транзакции.
10. **Ссылки на review-файлы.** `BROKER_IMPORT_PROGRESS.md` ссылается на
    `reviews/BROKER_IMPORT_PHASE6A.md` и `PHASE6B.md`, но оба файла untracked;
    их нужно добавить в git, иначе ссылки мёртвые.
11. **Остаточные пробелы в тестах:** консолидация + последующая продажа и
    cost basis; частичный облигационный adjustment; `ALREADY_APPLIED` с
    изменившимся количеством; фонд, определяемый только по имени на `SPBRU`
    (LQDT 2026, есть в dry-run, но не в синтетическом тесте); реальный
    MOEX-путь по ISIN (fake-клиент в R1-тесте возвращает другой ISIN).

## Nit

1. Докстринг `broker_import_adjustments.py:6` — «read-only: it mutates the
   in-memory chain rows» звучит противоречиво; уточнить «no DB/network writes».
2. `row.severity = "error"` — литерал вместо `Severity`.
3. `_NO_ADJUSTMENT_STATUSES` + отдельная проверка `MISMATCH`/`identity_broken`
   читаются как три разных политики; можно свести в один явный predicate.
4. `BrokerAdjustmentPreview.note` и `reason` всегда равны — одно поле лишнее.
5. В acceptance-тесте константа `FIRST_TRADE_DATE` больше не используется
   (заменена на `PERIOD_FROM`); убрать или переиспользовать.
6. R1-тест использует ISIN как `code` сделки и fake-MOEX, возвращающий другой
   ISIN; для проверки именно ISIN-пути стоит вернуть исходный ISIN из клиента.

## Тесты: оценка

Тесты поведенческие и не тавтологичны: split/consolidation меняют ожидаемые
quantity/cost, oversell-ветка достижима, acceptance 2025 проверяет 2
adjustments и позиции по ISIN, mutation `adjustments_ready`, знака `diff` или
`pre_adjustment` уронил бы соответствующие проверки. Новые тесты закрывают
ровно те дыры, которые нашло первое ревью: REPO-commit, повторный
preview/commit, сплит+продажа, warning при `UNRESOLVED`, CLI adjustment-only.

Осталось покрыть консолидацию + продажу (cost basis), частичный облигационный
adjustment и сценарий изменённого перевыпущенного отчёта; это Optional, не
блокирует merge.

## Что вне scope / следующие подэтапы

- Frontend: regenerate OpenAPI-схемы, вкладка «Корректировки», счётчики,
  подписи `ADJUST_*` (по плану — отдельный подэтап 6b).
- Пользовательская документация и `BROKER_IMPORT.md` (Optional 1).
- Политика DELETE для импортированных BUY/SELL остаётся прежней (6a).
