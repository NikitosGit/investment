# Финальное ревью Phase 6: перед реальным импортом

- **Ветка:** `feature/broker-import`
- **HEAD:** `0c0f7f4` (`Phase 6c: address final review findings`), frontend `e799f46`
- **Дата re-review:** 2026-11-22
- **Ревьюер:** независимый финальный субагент
- **План:** [`BROKER_IMPORT_PLAN.md`](../BROKER_IMPORT_PLAN.md) (§18)
- **Прогресс:** [`BROKER_IMPORT_PROGRESS.md`](../BROKER_IMPORT_PROGRESS.md)
- **Отчёты Phase 6:** [`PHASE6A`](BROKER_IMPORT_PHASE6A.md), [`PHASE6B`](BROKER_IMPORT_PHASE6B.md), [`PHASE6B_UI`](BROKER_IMPORT_PHASE6B_UI.md)

## Вердикт

**PASS. Реальный импорт разрешён условно** — с
`allow_skips=True, accept_mismatches=True`, после backup и с явным принятием
A2/B2. При этих флагах цепочка 2022→2026 импортируется, финальные количества
на 2026-10-31 сходятся по всем не-фондам, `income=0`, повторный commit — no-op.
Это **не чистая цепочка**: старые открытые бумаги и их cost basis теряются,
промежуточные годы не сверяются, а повторный preview 2026 может остаться
`can_commit=False` из-за пропущенной открытой `RU000A108L81`.

Все 4 Required предыдущего ревью (`1fbfabf`) закрыты в `0c0f7f4`/`e799f46`.
Код: backend **788 passed**, frontend **298 passed**, build/ruff/alembic чистые,
`schema.ts` совпадает с OpenAPI. Critical/Required нет; Optional ниже не
блокируют первый импорт, поскольку A2/B2 — явные решения пользователя.

## Что проверено

| Проверка | Результат |
|---|---|
| Весь backend | **788 passed** |
| Frontend | **298 SUCCESS**; `npm run build` чистый |
| `ruff check` / `format --check`, `alembic check` | чисто |
| `schema.ts` из OpenAPI | **0 строк drift**; `final_quantity`/`closed` есть |
| `models.ts` / UI закрытого актива | типы и метка закрытого/нулевого остатка добавлены |
| A2 `final_quantity=None` | не auto-skip: strict error / skip только с `allow_skips` |
| Full-history A2 с `MoexNotFound`/`MoexParseError` | проходит с флагами; фантомных позиций нет |
| Реальный MOEX: `US5603172082`, `OZONOLD`, `NBIS`, `NL0009805522` | `MoexNotFound` |
| Реальный MOEX: `ENPG`, `RU000A108L81` | `MoexParseError` (USD) |
| Реальный MOEX: `OZON`, `VKCO`, `T`, `VTBR`, `MAGN`, … | находятся |
| A2+флаги, полная цепочка (fake для найденных, ошибки для реально недоступных) | 2/27/118/159/167 импорта; финальные количества — только фонды |
| A2+флаги, `income` | 0 |
| A2+флаги, повторный commit 2026 | no-op (0 импортировано) |
| A2+флаги, повторный preview 2026 | `can_commit=False` при пропущенной `RU000A108L81`; без неё — `True` |
| Поздние сделки 2025-12-30 | исправлены: повторный preview без late-deal mismatch |
| Identity 3.1 | не маскируется: `BALANCE_INCONSISTENT`, adjustment не создаётся |

## Закрытие прежних Critical/Required

| Пункт | Статус |
|---|---|
| **C1. Старые бумаги и real MOEX** | **Закрыт в рамках A2.** Closed `MoexNotFound` (outgoing=0) пропускается даже без флагов; open (outgoing>0) — strict error / с `allow_skips` skip. `final_quantity=None` больше не считается закрытым. Fallback-актив не создаётся, история не импортируется. `ENPG`/`RU000A108L81` с `MoexParseError` требуют `allow_skips` (A2 только про `MoexNotFound`). |
| **C2. Cost basis конверсий** | **Закрыт решением B2.** Basis не переносится; `OZON` cost=0, `VKCO` занижен; avg/invested приблизительны. Зафиксировано в `BROKER_IMPORT.md`/плане. |
| **R1. Late deals** | **Закрыт:** `opening_db` исключает операции текущего отчёта по `external_id`; повторный preview 2026 без late-deal mismatch. |
| **R2. Identity 3.1** | **Закрыт:** `identity_broken` → `BALANCE_INCONSISTENT`, adjustment не создаётся. |
| **R3. Full-history dry-run** | **Закрыт:** добавлен `ErroringReportMoexClient` с реальными `MoexNotFound`/`MoexParseError`; тест проверяет цепочку 2022→2026, флаги, финальные количества, `income=0`, отсутствие фантомных позиций и repeat commit no-op. Не-чистый repeat preview (`can_commit=False` из-за `RU000A108L81`) подтверждён отдельным прогоном; явного assert на него в тесте нет (Optional). |
| **R4. Документация** | **Закрыт:** верхняя строка плана и README/progress говорят «условно готово», A2/B2 и ограничения описаны. |
| **R5. UI/API fallback** | **Закрыт для A2:** `final_quantity`/`closed` проброшены в типы/UI, закрытый актив помечается. Предсоздание/маппинг открытых бумаг по-прежнему недоступно — это Optional. |

## Critical

Нет.

## Required

Нет. Все 4 Required предыдущего ревью закрыты и проверены:

1. **Frontend-контракт.** `npm run api:types` перегенерирован: `schema.ts` ↔
   OpenAPI diff **0**; `models.ts` знает `final_quantity`/`closed`; UI помечает
   закрытый актив и нулевой финальный остаток. Frontend **298 passed**, build
   чистый.
2. **A2 `final_quantity is None`.** `_resolve_assets` автоматически пропускает
   `MoexNotFound` только при явном `final_quantity == 0`. Для `None` без
   `allow_skips` — `IMPORT_ASSET_UNRESOLVED`, с флагом — skip+warning. Тест
   `test_unknown_final_quantity_is_not_auto_skipped` это фиксирует.
3. **A2 full-history тест.** `test_full_chain_with_real_moex_error_shapes`
   использует `ErroringReportMoexClient` (`MoexNotFound` для
   `US5603172082`/`OZONOLD`/`NBIS`/`NL0009805522`, `MoexParseError` для
   `ENPG`/`RU000A108L81`). Chain gate откладывается до резолва неизвестных
   финальных активов; skipped-коды исключаются из повторной проверки. Тест
   подтверждает количества, отсутствие фантомных позиций, `income=0` и no-op
   repeat commit. Не-чистый repeat preview при пропущенной `RU000A108L81`
   (`can_commit=False`) подтверждён отдельным прогоном, но в тесте явно не
   зафиксирован — это Optional, не блокирует поведения.
4. **Статус плана.** Верхняя строка `BROKER_IMPORT_PLAN.md` и
   README/progress: «условно готово к реальному импорту» с явными условиями
   `allow_skips/accept_mismatches`, без промежуточной истории и с приблизительным
   cost basis.

## Optional

- В `test_full_chain_with_real_moex_error_shapes` нет явного
  `assert closed_preview.can_commit is False`; фактическое поведение проверено
  отдельным прогоном. Добавить assert, чтобы не-чистый repeat preview не
  дрейфовал.
- `allow_skips` — глобальный флаг: при реальном импорте он пропустит не только
  VK GDR, но и `ENPG`, `RU000A108L81`, `NBIS`, `NL0009805522` и любые другие
  ошибки. Нет per-asset allow-list; проверять warnings после каждого года.
- Промежуточные позиции 2022–2024 по пропущенным старым бумагам не совпадают с
  3.1; принято A2, но стоит вывести это в итоговый результат/документацию.
- `ENPG`/`RU000A108L81` дают `MoexParseError`, а A2 автоматически обрабатывает
  только `MoexNotFound`; рассмотреть единый `DELISTED_OR_FOREIGN_CLOSED` для
  parse-error closed/open, или явно описать в UI.
- Cost basis: `OZON` 0, `VKCO` занижен (B2); avg/invested/график приблизительны.
- N HTTP-вызовов bondization в write-транзакции; repair snapshots; даты
  adjustments; `ALREADY_APPLIED` только по `external_id`; частичный bond
  adjustment; fund-детекция по подстрокам; REPO cost basis.
- Мёртвый код/дубли (`TRANSFER`, closing-ветка, счётчики, `hasPlannedAdjustments`),
  responsive/a11y 360/1280, server body limit/XML hardening,
  `compare_server_default`.

## Можно ли запускать реальный импорт

**Да, условно**, если одновременно выполнены все условия:

1. Сделан backup; `alembic upgrade head`; reset с `--yes` только после проверки
   backup.
2. Импорт 2022→2026 выполняется с `allow_skips=True, accept_mismatches=True`;
   пользователь принимает, что `allow_skips` может пропустить **любую**
   проблемную бумагу, а не только VK GDR.
3. Пользователь принимает, что промежуточные 2022–2024 позиции по пропущенным
   бумагам не сверяются, а cost basis конверсий (B2) приблизителен.
4. После каждого года проверяются warnings; после 2026 — финальные количества
   по не-фондам (в нашем прогоне только `FXUS`/`TMOS@` отсутствуют), `income=0`.
5. Повторный preview 2026 может быть `can_commit=False` из-за пропущенной
   `RU000A108L81`; повторный commit — no-op. Если нужен чистый repeat preview,
   сначала предсоздать/замапить открытые бумаги — сейчас UI/API этого не даёт.

**Не запускать**, если требуется строгая цепочка без пропусков, корректный
cost basis/avg price или чистый повторный preview. В этом случае блокируют
A2/B2-ограничения, а не ошибка кода.

## Итог

Phase 6c закрывает выбранные A2/B2 и все 4 Required: frontend-контракт, A2
`None`, full-history тест с реальными ошибками MOEX и статус плана. Реальный
импорт с флагами возможен, финальные количества и `income` сходятся. Остались
только Optional; Critical/Required нет. Перед запуском — backup, проверка
warnings и финальной сверки; после — только non-fund количества, без ожидания
корректного cost basis.
