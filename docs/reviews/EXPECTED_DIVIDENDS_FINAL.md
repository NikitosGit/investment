# Финальное ревью: ручные ожидаемые дивиденды

- **Ветка:** `feature/expected-dividends` (от master `0f5ff2b`)
- **Коммиты:** `8458ebb` → `9f9660f` → `7861952` (7A), `81028bf` → `2b77e99`
  (7B), `7c5ac91` (docs), `0f3636c` + `7103664` (фиксы финального ревью)
- **Дата:** 2026-11-29 (повторное ревью после фиксов)
- **Ревьюер:** независимый финальный субагент
- **Предыдущие review:** [`EXPECTED_DIVIDENDS_7A.md`](EXPECTED_DIVIDENDS_7A.md),
  [`EXPECTED_DIVIDENDS_7B.md`](EXPECTED_DIVIDENDS_7B.md)
- **Прогресс:** [`EXPECTED_DIVIDENDS_PROGRESS.md`](../EXPECTED_DIVIDENDS_PROGRESS.md)

## Вердикт

**PASS.** Все четыре Required предыдущего прохода закрыты в `0f3636c` и
`7103664` и покрыты тестами. Critical и открытых Required нет; замечания
ниже — Optional/Nit, не блокирующие merge. 7A/7B-блокеры также остаются
закрытыми.

## Проверки (выполнены ревьюером)

| Проверка | Результат |
|---|---|
| targeted backend (`expected-dividends`, income, mark-paid, dividend, openapi, dashboard, acceptance) | 100% passed |
| полный `pytest -q` | **827 passed** (823 + 4 новых; ошибок нет) |
| `ruff check .` / `ruff format --check .` | чисто, 169 файлов |
| `alembic check` | «No new upgrade operations detected» |
| frontend `npm run test:ci` (Edge headless) | **314 SUCCESS** |
| `npm run build` | успешно, предупреждений нет |
| `git status` | только docs ревью; временные probe-файлы удалены |

## Закрытие Required

| # | Замечание | Статус | Доказательство |
|---|---|---|---|
| **R1** | `record_date` вне года ключа; `mark-paid` удалял прогноз другого года | ✅ закрыт | `0f3636c`: проверка года в `upsert` (`income_service.py:357-368`) и PATCH (`income_rules.py:105-127,173`). Тест `test_record_date_year_is_locked_and_mark_paid_keeps_other_years`: PATCH 2026→2027-01-05 даёт 400; после `mark-paid` 2026 прогноз 2027 остаётся (`expected_dividends=800.00`, `dividends_paid=600.00`). |
| **R2** | Прогнозы дивидендов под заголовками «Ожидаемые купоны» | ✅ закрыт | `7103664`: вкладка `EXPECTED` всегда `kind=COUPON` (`income-page.ts:434-444`), карточка актива получила отдельную секцию «Ожидаемые дивиденды» (`asset-detail-page.ts:165-170,352-380`, `.html:347-380`). Тесты `requests only coupons…`, `shows expected dividends separately…`. |
| **R3** | Документация обещала row-edit дат/суммы, которого не было | ✅ закрыт | `7103664`: row-edit ручного прогноза дивиденда отключён с подсказкой (`income-page.html:266-280`), `EXPECTED_DIVIDENDS.md:37-40,65-73` больше не обещает row-edit и честно говорит «даты — через API, сумма — bulk». Тест `does not open the coupon editor…`. |
| **R4** | 6 знаков `amount_per_unit` терялись при повторном сохранении | ✅ закрыт | `0f3636c`: `IncomeItem` отдаёт `format_price` — 6 знаков (`schemas/income.py:41-44`). Тест round-trip `30.420001` × 100 000 = `3 042 000.10` на backend и frontend; `income-page`/`asset-detail` используют 6-значную строку в bulk-диалоге. |

## Повторное ревью фиксов

- Backend: валидация `record_date` стоит до первой записи в bulk; PATCH
  проверяет год до присваивания; ошибка откатывает транзакцию. Очистка
  `mark-paid` по-прежнему использует `dividend_years`, но все пути записи
  теперь держат `pay_date` и `record_date` в году ключа, поэтому множество
  сводится к одному году — это подтверждено тестом с сохранением прогноза
  соседнего года.
- `amount_per_unit` теперь 6 знаков у всех `IncomeItem` (включая PAID и
  купоны); `amount_total` и totals остались 2-значными. Контракт
  задокументирован в `EXPECTED_DIVIDENDS.md`; frontend форматирует сумму через
  `MoneyPipe`, а bulk-диалог сохраняет исходную строку.
- Frontend: `hasFilters` не считает скрытый `kind`, `EXPECTED`-вкладка
  фильтрует купоны, карточка актива грузит дивиденды отдельным запросом.
  Row-edit отключён только для `EXPECTED`+`DIVIDEND`+`MANUAL`; купоны и PAID
  редактируются как раньше.
- Тесты не тавтологичны: проверяют 400 на дату, сохранность чужого года,
  отсутствие открытия купонного диалога, раздельные выборки и round-trip
  6 знаков.

## Optional (не блокируют merge)

- **O1.** Будущая `record_date` учитывает запланированные операции.
- **O2.** PATCH `PAID`-строки с ключом не проверяет год (ключ и дата могут
  разойтись; дубликата нет).
- **O3.** Любой `PAID` за год блокирует годовой прогноз; несколько выплат в
  году моделируются только фактами.
- **O4.** Диапазон `2000…current+2`; прогноз за прошлый год остаётся в
  all-time `expected_dividends`, пока его не удалят.
- **O5.** Гонка двух bulk на новый ключ даёт `IntegrityError` → 500;
  `paid_rows`/`remove_expected_dividends` не фильтруют `portfolio_id`
  (портфель один).
- **O6.** `record_date` в пределах года может быть позже `pay_date`; отдельной
  проверки порядка дат нет.
- **O7.** Предзаполнение берёт первую строку на пару «актив/год».
- **O8.** `AMOUNT_PATTERN`/`isPositiveAmount` дублируют
  `positiveDecimalValidator(6)`.
- **O9.** В `dividend_service` ветка существующего ручного дивиденда удаляет
  прогноз только по `record_date.year`; на практике перекрыто остальными
  путями.
- **O10.** Date-dependent тесты (`new Date().getFullYear()` / `today`).
- **O11.** `Skipped`-предупреждения — свободный текст без `asset_id`/кода.
- **O12.** Bulk-ответ всегда `201`, даже при update-only/skip-all.
- **O13.** Карточка актива делает второй запрос `/income` ради дивидендов,
  хотя первый уже вернул все доходы; можно фильтровать локально.
- **O14.** Отключённая кнопка row-edit не фокусируется с клавиатуры; подсказка
  доступна только как `title`/`aria-label` (лучше ссылка/кнопка на bulk).
- **O15.** В UI больше нет редактирования `note`/`record_date` прогноза —
  только через API; если это нужно пользователю, стоит добавить поля в
  bulk-диалог.
- **O16.** `docs/README.md` всё ещё говорит «310 frontend» (фактически 314);
  `docs/FRONTEND_HANDOFF.md` содержит старые 2-значные примеры
  `amount_per_unit` и старое описание EXPECTED-редактирования.

## Nit

- N1. `is_manual_expected_dividend` не проверяет `status`.
- N2. Имена `dividends_expected_kopecks` / `expected_dividends_kopecks`
  сосуществуют в разных слоях.
- N3. `ExpectedDividendsIn.year` не имеет `Field(ge=…, le=…)`.
- N4. `focusInvalid` в bulk-диалоге использует `setTimeout` без очистки.
- N5. Коммит-сообщения «Phase 7A/7B» не отражают, что это финальные фиксы;
  история читается, но менее информативна, чем могла бы.

## Ответы по чек-листу

| # | Проверка | Результат |
|---|---|---|
| 1 | Bulk: год/pay_date/record_date, STOCK, дубли, пустой список, 400/404, rollback | ✅ `record_date` теперь тоже ограничена годом |
| 2 | Upsert по ключу, created/updated/skipped, PAID skip и удаление прогноза | ✅ |
| 3 | Двойной счёт: income/dashboard, mark-paid, ручной PAID, TradeAlmanac | ✅; чужой год сохраняется |
| 4 | Деньги: строки, micro/копейки, округление, 6 знаков | ✅ round-trip подтверждён |
| 5 | PATCH/mark-paid: поля, год ключа, количество на record_date | ✅ |
| 6 | Вкладка, bulk-диалог, предзаполнение, фильтры, удаление/«Выплачено» | ✅ |
| 7 | Dashboard-карточка, сетка, старые карточки | ✅ |
| 8 | Контракт OpenAPI ↔ `schema.ts` ↔ `models.ts`, `expected_dividends` в обоих totals | ✅ |
| 9 | A11y/UX, responsive | ✅; O14 — discoverability отключённой кнопки |
| 10 | Тесты покрывают год, record_date, PAID, double-count, rollback, UI | ✅ + новые regression-тесты |
| 11 | Документация честна по семантике и ограничениям | ✅ `EXPECTED_DIVIDENDS.md`; O16 — общие docs |
| 12 | Scope коммитов: backend/frontend/docs, без миграций и PII | ✅ |

## Merge

**Можно merge.** Critical и Required нет, 827 backend / 314 frontend,
`ruff`/`build`/`alembic check` зелёные. Optional/Nit можно закрыть после merge.
