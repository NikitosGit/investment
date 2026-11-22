# Ревью Phase 6b UI: корректировки на `/import` и в карточке актива

- **Ветка:** `feature/broker-import`
- **Коммиты:** `9d3edb0` Phase 6b: adjustment UI;
  `1b623f2` Phase 6b: address UI review findings
- **Дата:** 2026-11-22 (ре-ревью `1b623f2` — 2026-11-22)
- **Ревьюер:** независимый субагент
- **План:** [`BROKER_IMPORT_PLAN.md`](../BROKER_IMPORT_PLAN.md) (§18, Phase 6b)
- **Прогресс:** [`BROKER_IMPORT_PROGRESS.md`](../BROKER_IMPORT_PROGRESS.md)
- **Предыдущие этапы:** [`BROKER_IMPORT_PHASE6A.md`](BROKER_IMPORT_PHASE6A.md),
  [`BROKER_IMPORT_PHASE6B.md`](BROKER_IMPORT_PHASE6B.md)
- **Scope:** `features/import/*` (TS/HTML/spec), `features/asset-detail/*`
  (операции, диалог), `core/api/{schema,models}.ts`, `labels.ts`/spec

## Вердикт

**PASS. Critical и Required нет — R1 закрыт в `1b623f2`.**

Основной поток корректировок работает и соответствует контракту API: счётчики и
вкладка «Корректировки» читают реальные поля preview, `adjustments_error`
требует только `allow_skips`, chain-only расхождение — только
`accept_mismatches`, OVERSOLD — оба флага; adjustment-only отчёт коммитится без
подтверждения расхождений и показывает `adjustments_created/skipped`. В карточке
актива `ADJUST_IN/OUT` подписаны, их строки read-only, цена скрыта за «—».
`schema.ts` побайтово совпадает с OpenAPI, `any` нет, **297 тестов** и production
build зелёные.

После `1b623f2` `duplicatesOnly` учитывает плановые корректировки: сценарий
«все сделки — дубли + PLANNED adjustment + `requires_confirmation`» больше не
включает commit сам по себе, показывает `accept_mismatches` и требует его.
Остались только не блокирующие Optional/Nit.

## Ре-ревью `1b623f2`

| Замечание | Статус | Доказательство |
|---|---|---|
| **R1.** `duplicatesOnly` игнорирует PLANNED adjustments | ✅ закрыт | `duplicatesOnly` требует `plannedAdjustments().length === 0`; новый тест `requires mismatch confirmation for duplicates with a planned adjustment`: `duplicatesOnly=false`, `requiresMismatchAck=true`, `canCommit=false`, чекбокс отрисован, commit только с `acceptMismatches: true`. Мутация (возврат старого условия) → **1 FAILED** в `import-page.spec.ts`. |
| Optional 1. Счётчик `adjustments_skipped` всегда 0 | ✅ закрыт | Нулевая карточка «Пропущено» удалена; тест проверяет `not.toContain('Не будут записаны')`. |
| Optional 2. Блок карточек при `adjustments_total = 0` | ✅ закрыт | Блок обёрнут в `@if (data.counts.adjustments_total > 0)`; тест на отчёте без корректировок проверяет отсутствие «Всего корректировок». |
| Optional 3. Тексты для adjustment-only | ✅ закрыт | Кнопка «Импортировать изменения», уведомление `Создано корректировок: N`, подсказка результата «Корректировки записаны в портфель» — всё покрыто тестом. |
| Optional 4. Подсказки гейтов | ✅ закрыт | Чекбокс и 502-подсказка упоминают корректировки; `blockingReason` различает adjustment-only, deal-only и смешанный случай. |
| Optional 5. Тесты счётчиков и «—» | ✅ закрыт | Проверяются числа карточек (2/1/1/0), числа результата (2/1) и наличие «—» в строке adjustment. |
| Optional 6. Дублирование подписей направления | ✅ закрыт | `brokerAdjustmentDirectionLabel` делегирует в `operationTypeLabel`. |
| Optional 7. `ADJUST_OUT` как `danger` | ⚪ не менялся | `asset-detail-page.ts:226-227` по-прежнему `danger`; не блокирует, решение за автором. |
| Optional 8. Untracked review-файлы | ⚪ остаётся | `PHASE6A/PHASE6B/PHASE6B_UI` всё ещё не в git. |
| Прогоны | ✅ | `npm run test:ci` — **297 SUCCESS**; `npm run build` — чисто. |
| Scope | ✅ | 4 frontend-файла (import TS/HTML/spec, asset-detail spec); backend/PII/миграций нет. |

Новый Nit: `hasPlannedAdjustments` (`import-page.ts:326`) объявлен, но нигде не
используется — удалить или задействовать в `adjustmentOnly`/`duplicatesOnly`.

## Что проверено

| Проверка | Результат |
|---|---|
| `npm run test:ci` (Edge 157) | **297 SUCCESS** (`1b623f2`) |
| `npm run build` | чисто, без предупреждений |
| `schema.ts` из `app.openapi()` + `openapi-typescript` | diff пустой (побайтово) |
| Мутация: убрать `adjustments_error` из `requiresSkips` | падает тест unresolved-adjustment (1 FAILED) |
| Мутация: убрать проверку planned adjustments из `duplicatesOnly` | падает тест duplicate+adjustment (1 FAILED) |
| Мутация: `isAdjustment()` → `false` | падает тест read-only (1 FAILED) |
| `git show --stat 9d3edb0` | 12 файлов, только frontend + progress |
| `any`/`as any` в диффе | нет |
| `git status` после проверок | чисто (только untracked review-файлы) |

## Проверено по пунктам

1. **`/import`, счётчики и вкладка.** `adjustments_total/in/out/skipped/
   duplicate/error` выводятся отдельным блоком; вкладка «Корректировки» —
   ISIN/код/название, направление («Корректировка +/−»), количество, причина,
   сопоставление с ссылкой `#asset_id`, статус. Статусы покрывают все значения
   enum (`PLANNED/ALREADY_APPLIED/UNRESOLVED/SKIPPED/ERROR`). В подтверждении
   показываются PLANNED-корректировки и `adjustments_error`, в результате —
   `adjustments_created/skipped`.
2. **Гейты.** `requiresSkips` = `deals_error + adjustments_error +
   parse_issues_error + OVERSOLD`; `requiresMismatchAck` = `requires_confirmation
   || !chain_ok || OVERSOLD`. Это совпадает с `_raise_adjustment_blocks` и
   `_raise_chain_blocks` backend. Adjustment-only отчёт с `UNRESOLVED`
   **не блокируется** жёстко: backend не добавляет UNRESOLVED-adjustment в
   `preview.assets`, поэтому `unresolvedAssets()` пуст и `allow_skips` реально
   разблокирует commit (проверено по коду preview `_build_assets`). Фонды/
   `UNSUPPORTED` остаются warning + `requires_confirmation` → `accept_mismatches`.
3. **Карточка актива.** `ADJUST_IN/OUT` подписаны в `labels.ts`
   (`Record<OperationType, string>` полон), строки read-only: нет edit/delete,
   вместо кнопок «Только чтение», цена и `price_rub` — «—». Диалог ограничен
   `BUY/SELL` (`ManualOperationType`), поэтому сохранить adjustment через UI
   нельзя; backend всё равно вернёт 400.
4. **Типы.** `schema.ts` перегенерирован без шума: только `AdjustmentDirection/
   Status`, `BrokerAdjustmentOut`, новые поля counts/result, `adjustments`,
   `ADJUSTMENT_UNRESOLVED`, `ManualOperationType` и `OperationCreateIn/
   UpdateIn.type`. `models.ts` — тонкие алиасы, strict TS проходит.
5. **Тесты.** Не тавтологичны: две мутации выше ловятся. Покрыты вкладка,
   счётчики (по подписям), adjustment-only commit с проверкой аргументов
   сервиса, `adjustments_error` → только `allow_skips`, labels, read-only и
   отсутствие цены. Пробелы — в Optional.
6. **Build/test/a11y.** 296 тестов, build; таблица в скроллируемой обёртке
   (`min-width: 1040px`), `aria-labelledby` на существующий `h3`, `scope="col"`,
   дизайн повторяет таблицу сделок. Ручной проверки 360/1280 px и консоли нет —
   как и в предыдущих этапах.
7. **Коммит.** Только scope 6b UI: import/asset-detail/core types/labels/specs и
   progress. Backend, миграций, PII, реального XLSX и чужих review-файлов нет;
   `git ls-files '*.xlsx'` — только fixture 2025.

## Required

R1 закрыт в `1b623f2` (см. ре-ревью). Формулировка первого ревью — для истории.

1. **`duplicatesOnly` не учитывал плановые корректировки — UI-тупик при 409.**
   `import-page.ts:335-338` считает отчёт «только дубли», если
   `deals_import === 0 && deals_duplicate > 0`, не глядя на `adjustments`.
   Сценарий: повторный импорт после `allow_skips`, где сделки уже в базе, а
   корректировка осталась `PLANNED`, плюс фондовая строка `UNSUPPORTED`
   (`requires_confirmation=true`). Тогда `duplicatesOnly=true` →
   `requiresMismatchAck=false` (чекбокс «Импортировать несмотря на расхождения»
   не рендерится), а `canCommit()` возвращает `true` из-за `|| duplicatesOnly()`.
   Backend видит `planned_adjustments` и доходит до `_raise_chain_blocks` →
   409 `IMPORT_CHAIN_MISMATCH`, подтвердить расхождение в UI невозможно.
   Исправление: считать отчёт «нечего писать» только когда писать действительно
   нечего — `duplicatesOnly = deals_import === 0 && deals_duplicate > 0 &&
   plannedAdjustments().length === 0`; добавить тест «дубли + PLANNED
   adjustment + `requires_confirmation` → виден `accept_mismatches`, commit без
   флага запрещён».

## Optional

1. ✅ **Закрыто (`1b623f2`): счётчик `adjustments_skipped` в preview.** Нулевая
   карточка «Пропущено — Не будут записаны» удалена (backend всё ещё отдаёт
   всегда 0 — поле остаётся в контракте, но UI его не показывает).
2. ✅ **Закрыто:** блок карточек обёрнут в `@if (adjustments_total > 0)`, при
   нуле карточек нет.
3. ✅ **Закрыто:** «Импортировать изменения», «Создано корректировок: N» и
   «Корректировки записаны в портфель» для adjustment-only.
4. ✅ **Закрыто:** чекбокс и 502-подсказка упоминают корректировки,
   `blockingReason` различает adjustment-only/deal-only/смешанный случай.
5. ✅ **Закрыто:** тесты проверяют числа карточек (2/1/1/0), результата (2/1) и
   наличие «—».
6. ✅ **Закрыто:** `brokerAdjustmentDirectionLabel` делегирует в
   `operationTypeLabel`.
7. ⚪ **`ADJUST_OUT` окрашен как `danger`.** Не менялось; это легитимное
   уменьшение количества, `info`/`warn` был бы нейтральнее. Не блокирует.
8. ⚪ **Untracked review-файлы.** `PHASE6A.md`, `PHASE6B.md` и этот файл не в
   git, хотя progress на них ссылается (известный Optional 6b №10).

## Nit

1. Заголовок «Корректировки по остаткам 3.1» повторяется дважды подряд —
   перед счётчиками и внутри вкладки.
2. `operation-dialog.component.ts:344,354` молча приводит любой не-`SELL` тип к
   `BUY`: для adjustment это была бы потеря типа. Сейчас недостижимо (кнопок
   редактирования нет), но явная проверка/`null` была бы честнее.
3. `brokerChainStatusSeverity` использует `default: 'danger'` при исчерпывающем
   union — маскирует будущие новые статусы; остальные switch в файле
   исчерпывающие.
4. Комментарий в подтверждении «Корректировки с ошибкой/без актива» рядом с
   `adjustments_error` хорош, но рядом нет ссылки на вкладку, как у ошибок
   разбора.
5. `hasPlannedAdjustments` (`import-page.ts:326`) объявлен, но не используется —
   удалить или задействовать в `adjustmentOnly`/`duplicatesOnly`.

## Оценка тестов

Тесты поведенческие и проверяют контракт, а не реализацию: мутации
`requiresSkips` (удаление `adjustments_error`), `isAdjustment` и проверки
planned adjustments в `duplicatesOnly` дают по одному падению в целевых спеках;
после восстановления — **297 SUCCESS**, build чистый. Кейс adjustment-only
проверяет фактические аргументы `brokerImport.commit` (`allowSkips: false`,
`acceptMismatches: false`, SHA из preview) и числа результата. Новый тест
«дубли + PLANNED adjustment» проверяет именно Required-сценарий, а не только
отрисовку чекбокса. Остались только пробелы Optional 7 и untracked-файлы.

## Итог

Корректировки в UI сделаны в объёме Phase 6b и совместимы с backend-гейтами;
R1 закрыт в `1b623f2` вместе с большинством Optional. Required нет — **PASS**,
готово к merge.
