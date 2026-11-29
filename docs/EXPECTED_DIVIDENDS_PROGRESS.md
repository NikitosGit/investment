# Ожидаемые дивиденды — прогресс Phase 7A/7B

Дата: 2026-11-29. Ветка: `feature/expected-dividends`. Backend 7A и frontend 7B.

- **Пользовательская документация:** [`EXPECTED_DIVIDENDS.md`](EXPECTED_DIVIDENDS.md)
- **Review:** [`reviews/EXPECTED_DIVIDENDS_7A.md`](reviews/EXPECTED_DIVIDENDS_7A.md),
  [`reviews/EXPECTED_DIVIDENDS_7B.md`](reviews/EXPECTED_DIVIDENDS_7B.md),
  [`reviews/EXPECTED_DIVIDENDS_FINAL.md`](reviews/EXPECTED_DIVIDENDS_FINAL.md)

Статус: 7A (`7861952`) — **PASS**. Все Critical и Required закрыты; R2
(кросс-годовая атрибуция PAID) исправлен в коммите
`Phase 7A: fix dividend year overlap` и покрыт тестом.
Отчёт: [`reviews/EXPECTED_DIVIDENDS_7A.md`](reviews/EXPECTED_DIVIDENDS_7A.md).

Статус 7B (`81028bf`, ре-ревью `2b77e99`) — **PASS**. Critical и Required нет;
R1 (сброс фильтров в режиме ожидаемых дивидендов) и R2 (текст предупреждения
при удалении прогноза) закрыты в `2b77e99`, ключевые Optional тоже. Отчёт:
[`reviews/EXPECTED_DIVIDENDS_7B.md`](reviews/EXPECTED_DIVIDENDS_7B.md).

Финальный review `0f3636c` / `7103664` — **PASS**. Все четыре Required
(R1–R4) закрыты и покрыты тестами; открытых Critical/Required нет. 827 backend,
314 frontend. Отчёт:
[`reviews/EXPECTED_DIVIDENDS_FINAL.md`](reviews/EXPECTED_DIVIDENDS_FINAL.md).

## Что сделано

- Bulk endpoint ручных прогнозов дивидендов на год:
  `POST /api/income/expected-dividends`.
- Одна запись `EXPECTED / DIVIDEND / MANUAL` на пару «актив + год» с
  идемпотентным `external_id = manual:expected-dividend:{asset_id}:{year}`.
- Сумма считается на чтении: `amount_per_unit × количество на record_date`
  (если дата реестра не задана — текущее количество). В БД `quantity` и
  `amount_total_kopecks` остаются `NULL`.
- `record_date` по умолчанию равен `pay_date` (а `pay_date` — 31.12 года).
- Если по активу за этот год уже есть `PAID` дивиденд, прогноз не создаётся, а
  существующий ручной прогноз удаляется: запись попадает в `skipped`, причина —
  в `warnings`.
- `mark-paid` переводит ожидаемый дивиденд в `PAID`, фиксируя количество на
  `record_date` и сумму; повторный bulk за тот же год после этого пропускается.
- Год ручного **ожидаемого** прогноза закреплён в `external_id`: PATCH `pay_date`
  и `mark-paid` не могут увести дату в другой год (`400`). Для смены года прогноз
  нужно удалить и создать заново. Для `PAID`-строки с ключом PATCH пока не
  ограничен (Optional O2 ревью).
- Ручной `PAID` дивиденд, `mark-paid` и синхронизация TradeAlmanac удаляют
  прогноз того же актива и года, чтобы прогноз и факт не считались дважды.
  `totals()` дополнительно исключает прогноз при наличии `PAID` за тот же год.
- Итоги: `IncomeTotals.dividends_expected_kopecks` →
  `IncomeTotalsOut.expected_dividends`; дашборд:
  `DashboardTotals.expected_dividends_kopecks` →
  `DashboardTotalsOut.expected_dividends`. `upcoming_coupons` не менялся.
- PATCH ожидаемого ручного дивиденда разрешает `amount_per_unit`, `pay_date`,
  `record_date`, `note`. Ограничения MOEX-купонов и запрет `quantity` /
  `amount_total` для всех `EXPECTED` сохранены.

## Контракт

```http
POST /api/income/expected-dividends
Content-Type: application/json

{
  "year": 2026,
  "items": [
    {
      "asset_id": 2,
      "amount_per_unit": "30.42",
      "pay_date": "2026-12-31",
      "record_date": "2026-05-15",
      "note": "прогноз"
    }
  ]
}
```

- `year`: 2000 … текущий год + 2; иначе `400`.
- `pay_date` необязателен, по умолчанию `31.12.<year>`; другой год → `400`.
- `record_date` необязателен, по умолчанию равен `pay_date`; количество
  прогноза восстанавливается на эту дату.
- Только `AssetType.STOCK`: иначе `400`; неизвестный актив → `404`.
- `amount_per_unit > 0`, до 6 знаков после запятой, рубли.
- Повтор `asset_id` внутри запроса → `400`; пустой `items` → `400`.
- Повторный bulk обновляет только переданные `pay_date`, `record_date` и
  `note`: отсутствующие поля сохраняют текущие значения.
- Ответ `201`:

```json
{
  "created": 1,
  "updated": 0,
  "skipped": 0,
  "items": ["IncomeItem..."],
  "totals": "IncomeTotalsOut",
  "warnings": []
}
```

`items` содержит только созданные и обновлённые записи. Вся операция — одна
транзакция: ошибка любого item откатывает весь запрос.

## Проверки

- `python -m uv run ruff check .`
- `python -m uv run ruff format --check .`
- `python -m uv run pytest` — 827 passed.
- `python -m uv run alembic check` — новых операций нет, миграция не нужна.

## Исправления по ревью 7A

- **C1:** год из `external_id` проверяется в PATCH `pay_date` и в `mark-paid`
  для ожидаемого дивиденда; кросс-годовой перенос возвращает `400`, корректная
  дата в том же году — `200`. Для `PAID`-строки PATCH пока разрешён (O2).
- **C2:** `record_date` добавлен в bulk-контракт и используется для количества
  ожидаемого дивиденда и для `mark-paid`; продажа после реестра не уменьшает
  выплату. Ожидаемые купоны по-прежнему считаются от текущего количества.
- **R1:** `create_manual`, `mark-paid` и `dividend_service.sync_dividends`
  удаляют ручной прогноз того же актива и года. `totals()` / `_expected_sum`
  дополнительно не суммирует прогноз при наличии `PAID` за тот же год.
- **R2 (закрыт в `7861952`):** `dividend_years` возвращает годы и `record_date`,
  и `pay_date` (плюс год ключа). Выплата января 2027 за реестр декабря 2026
  блокирует прогнозы обоих годов; `totals()` использует то же множество.
  Тест `test_cross_year_paid_dividend_blocks_both_years`.
- **Optional:** пустой `items` → `400`; повторный bulk не затирает
  непереданные `pay_date`/`record_date`/`note`; добавлены тесты на `quantity=0`,
  overdue, дашборд, сохранение полей и отсутствие двойного счёта.

## Известные ограничения

- Прогнозы на дашборде пока видны только в итоговой сумме; отдельного списка
  ожидаемых дивидендов нет.
- Признак «уже выплачено» — любой `PAID` дивиденд актива, у которого год ключа
  прогноза, год реестра или год выплаты совпадает с годом прогноза. Несколько
  фактических выплат в одном году считаются основанием не создавать годовой
  прогноз.
- PATCH `PAID`-дивиденда с ключом не проверяет год (O2); `record_date` в будущем
  учитывает запланированные операции (O1).

## Ревью Phase 7A

Ре-ревью `7861952`: вердикт **PASS**, Required нет. C1, C2, R1 и R2 закрыты и
покрыты тестами; ключевые Optional (пустой список, сохранение непереданных
полей, тестовые пробелы) также закрыты. Подробности —
[`reviews/EXPECTED_DIVIDENDS_7A.md`](reviews/EXPECTED_DIVIDENDS_7A.md).

Кросс-годовой R2 исправлен: PAID с `record_date=2026-12-20` и
`pay_date=2027-01-10` блокирует bulk и 2026, и 2027 (`skipped`), новых строк
нет, `expected_dividends=0.00`, `dividends_paid=600.00` без двойного счёта.

Функциональность в остальном подтверждена: bulk-контракт, идемпотентный ключ,
только `STOCK`, rollback, деньги строками, аддитивные итоги income/dashboard,
823 зелёных теста, `ruff` и `alembic check` чистые. Коммиты не содержат
frontend, миграций и PII.

## Phase 7B: frontend

- [x] `schema.ts` перегенерирован из OpenAPI: `ExpectedDividendsIn/Response`,
      `ExpectedDividendItemIn`, `expected_dividends` в income/dashboard totals.
- [x] `models.ts`/`IncomeService.upsertExpectedDividends(year, items)`.
- [x] Вкладка «Ожидаемые дивиденды» (`EXPECTED` + `DIVIDEND`) и bulk-диалог:
      год `2000..current+2`, только акции, количество из positions,
      предзаполнение существующих прогнозов, отправка выбранных `amount>0`,
      toast `created/updated/skipped`, предупреждения по skipped.
- [x] Таблица вкладки использует существующие даты/тикер/сумму за единицу,
      количество, итог и действия «Выплачено»/удалить.
- [x] Dashboard: карточка «Ожидаемые дивиденды» из
      `totals.expected_dividends`; сетка остаётся адаптивной.
- [x] Деньги/цены — строками и пайпами; расчётов на клиенте нет.
- [x] Тесты: `IncomeService`, диалог (год, предзаполнение, отправка items,
      skipped/warnings), вкладка, dashboard card; OnPush/signals/a11y.
- [x] Прогоны: frontend **310 passed** (после `2b77e99`), `npm run build`
      без предупреждений.

Ограничения 7B: bulk-диалог задаёт только `amount_per_unit`; `pay_date`
по умолчанию 31.12 года, `record_date` — на усмотрение backend. Отдельного
списка ожидаемых дивидендов на дашборде нет (только итоговая карточка).

**Исправления review 7B (`Phase 7B: address review findings`):** R1 закрыт —
`hasFilters` учитывает `asset_id`/даты и в режиме «Ожидаемые дивиденды»
(исключён только скрытый `kind`), поэтому «Сбросить», подпись списка и пустое
состояние работают по фактическим фильтрам; добавлен тест фильтра/сброса.
R2 — предупреждение при удалении разделено: EXPECTED COUPON говорит о
восстановлении MOEX, MANUAL EXPECTED DIVIDEND — «не восстановится
автоматически»; оба текста покрыты тестами. Optional: границы года
`2000…current+2`, повторное открытие, ошибка загрузки/retry, ошибка сохранения,
невалидные `0`/7 знаков, stale-ошибка снимается при исправлении, `role="alert"`/
`aria-live` и фокус первого невалидного поля; тост успеха не показывается, если
`created+updated=0`; скелетоны обновлены до 6/4 карточек; `yearOptions`
пересчитываются при каждом открытии; неактивные акции исключены; после
сохранения список перезагружается с `reset`. Прогоны: frontend **310 passed**,
`npm run build` без предупреждений.

**Исправления финального review 7B (`Phase 7B: fix dividends filters and edit`):**
R2 — вкладка «Ожидаемые купоны» всегда запрашивает `kind=COUPON`, а карточка
актива показывает отдельную секцию «Ожидаемые дивиденды» (загрузка
`kind=DIVIDEND&status=EXPECTED`), купонная секция фильтрует только `COUPON`.
R3 — row-edit ручного прогноза дивиденда отключён с подсказкой «Изменить через
“Добавить ожидаемые дивиденды”»; `docs/EXPECTED_DIVIDENDS.md` больше не
обещает row-edit суммы/дат. R4 — `schema.ts` перегенерирован после backend
`0f3636c`; bulk-диалог сохраняет точную строку `amount_per_unit` до 6 знаков
(round-trip `30.420001`). Тесты: купон/дивиденд разделены в income и карточке
актива, disabled edit, round-trip 6 знаков. Прогоны: frontend **314 passed**,
`npm run build` без предупреждений.

**Fix: preserve focus in expected dividends amount input:** суммы строк вынесены
в отдельный `amounts` signal (`Map<asset_id,string>`); ввод больше не меняет
массив `rows`, поэтому `p-table` не пересоздаёт DOM-input и фокус сохраняется.
`enabled` обновляется мутацией конкретной строки, `save()`/валидация читают
`amounts`. Добавлен regression-тест: фокус на input суммы, несколько
`input`-событий — `document.activeElement` остаётся тем же, значение
сохраняется. Прогоны: frontend **315 passed**, `npm run build` без
предупреждений.

## Ревью Phase 7B

Ре-ревью `2b77e99`: **PASS**, Critical и Required нет. Подробности —
[`reviews/EXPECTED_DIVIDENDS_7B.md`](reviews/EXPECTED_DIVIDENDS_7B.md).

- **R1 (закрыт):** `hasFilters` учитывает `assetId`/`from`/`to` в режиме
  ожидаемых дивидендов (`kind` — только вне режима); «Сбросить», подписи и
  пустое состояние работают; тест `counts and resets asset/date filters…`.
- **R2 (закрыт):** удаление `EXPECTED`-купона по-прежнему предупреждает про
  MOEX, ручной прогноз дивиденда — «не восстановится автоматически»; отдельный
  тест на оба текста.
- **Optional закрыты:** границы года `2000..current+2`, сброс года при повторном
  открытии, ошибки загрузки/`retry` и сохранения, `aria-live`/фокус на
  невалидном поле, тост только при `created+updated>0`, скелетоны 6/4,
  `yearOptions` пересобираются при открытии, неактивные акции скрыты,
  после сохранения — `reset`, подсказка про снятый флажок.
- **Осталось (не блокер):** дублирование decimal-валидации (O6), предзаполнение
  берёт первую строку на актив/год (O9), date-dependent тесты (N2).

Подтверждено: bulk-диалог (год `2000..current+2`, только акции, количество,
предзаполнение, отправка выбранных `amount>0`, счётчики/warnings), вкладка,
dashboard-карточка и сетка, типы из OpenAPI, деньги строками и пайпами,
отсутствие клиентских расчётов, scope коммитов (только frontend).
Прогоны ревьюера: frontend **310 SUCCESS** (Edge headless), `npm run build`
без предупреждений.

## Финальный review `0f3636c` / `7103664` / всей фичи

Дата: 2026-11-29. Отчёт:
[`reviews/EXPECTED_DIVIDENDS_FINAL.md`](reviews/EXPECTED_DIVIDENDS_FINAL.md).

**Вердикт: PASS.** Critical и Required нет. 7A/7B-блокеры закрыты; 827 backend
и 314 frontend зелёные, `ruff`/build/`alembic check` чистые.

- **R1 — закрыт (`0f3636c`).** `record_date` в bulk и PATCH ограничена годом
  ключа (`400` для другого года), поэтому `mark-paid` больше не удаляет прогноз
  другого года. Тест: PATCH 2026→2027 отклонён, после `mark-paid` 2026 прогноз
  2027 сохраняется (`expected_dividends=800.00`, `dividends_paid=600.00`).
- **R2 — закрыт (`7103664`).** Вкладка «Ожидаемые купоны» всегда запрашивает
  `kind=COUPON`; карточка актива показывает отдельную секцию «Ожидаемые
  дивиденды». Тесты на раздельные выборки.
- **R3 — закрыт (`7103664`).** Row-edit ручного прогноза дивиденда отключён с
  подсказкой; `EXPECTED_DIVIDENDS.md` больше не обещает row-edit — сумма
  меняется bulk-диалогом, даты через API.
- **R4 — закрыт (`0f3636c`).** `IncomeItem.amount_per_unit` отдаётся с 6
  знаками (`format_price`), round-trip `30.420001` × 100 000 =
  `3 042 000.10` покрыт backend- и frontend-тестами.

Merge — можно. Остальные O1–O16 (см. финальный отчёт) не блокируют.

## Итоговый статус

- [x] Phase 7A backend — **PASS** (`8458ebb` → `9f9660f` → `7861952`)
- [x] Phase 7B UI — **PASS** (`81028bf` → `2b77e99`)
- [x] Backend **827 passed**, frontend **314 passed**, `ruff`/build/`alembic check` зелёные
- [x] Ручные ожидаемые дивиденды работают end-to-end: bulk API, вкладка,
      диалог, dashboard-карточка, «Выплачено»/удаление, totals
- [x] `income_paid`/`dividends_paid` не затронуты; прогноз исчезает при факте

**Merge — можно.** Все Required финального review (R1–R4) закрыты;
открытых Critical/Required нет. Финальный отчёт:
[`reviews/EXPECTED_DIVIDENDS_FINAL.md`](reviews/EXPECTED_DIVIDENDS_FINAL.md).

## Optional/долги (не блокируют merge)

- O1: `record_date` в будущем учитывает запланированные (ещё не наступившие)
  операции; для строгого расчёта нужно ограничение `min(record_date, today)`.
- O2: PATCH `PAID`-строки с ключом не проверяет год; ключ и дата могут
  разойтись. Дубликата нет.
- O3: любой `PAID` за год блокирует годовой прогноз; для нескольких выплат в
  году нужен ключ по `record_date` или override.
- O4: диапазон `2000…current+2`; прогноз за прошлый год остаётся в all-time
  `expected_dividends`, пока его не удалить.
- O5: `paid_rows`/`remove_expected_dividends` не фильтруют `portfolio_id`
  (портфель один); гонка двух bulk на новый ключ может дать `IntegrityError`.
- O6: `record_date` теперь ограничена годом ключа, но не ограничена сверху
  сегодняшней датой; количество считается на переданную дату.
- 7B O6: `AMOUNT_PATTERN`/`isPositiveAmount` дублируют
  `positiveDecimalValidator`; 7B O9 — предзаполнение берёт первую строку на
  пару «актив/год».
- O13: карточка актива делает второй запрос `/income` ради ожидаемых
  дивидендов, хотя первый уже вернул все доходы.
- O14: отключённая кнопка row-edit прогноза дивиденда не фокусируется с
  клавиатуры; подсказка только в `title`/`aria-label`.
- O15: `note`/`record_date` прогноза в UI не редактируются — только через API;
  при необходимости стоит добавить поля в bulk-диалог.
- O16: `docs/README.md` всё ещё говорит «310 frontend» (фактически 314);
  `FRONTEND_HANDOFF.md` содержит старые 2-значные примеры `amount_per_unit`.
- N2: часть тестов зависит от `new Date().getFullYear()`; на границе Нового
  года теоретически возможен флейк.
