# Review Phase 8B: график доходов по годам

- **Ветка:** `feature/income-by-year-chart`
- **Коммиты:** `b692432` «Phase 8B: income by year chart»,
  `1eda14e` «Phase 8B: address review findings»
- **Дата:** 2026-11-29
- **Ревьюер:** независимый субагент
- **Контекст:** [`INCOME_BY_YEAR_8A.md`](INCOME_BY_YEAR_8A.md),
  [`BACKEND_PROGRESS.md`](../BACKEND_PROGRESS.md) (Phase 8A/8B),
  [`FRONTEND_HANDOFF.md`](../FRONTEND_HANDOFF.md)

## Вердикт

**PASS.** Critical и Required закрыты в `1eda14e`. R1 (requested vs displayed
mode) и R2 (ошибка обновления при пустом предыдущем ответе) проверены
повторно: подписи, caption и aria берутся из фактического `data.mode`, error
баннер с retry рендерится до `isEmpty`, оба случая покрыты тестами. Ядро
сделано корректно: два dataset (дивиденды/купоны) в одном stack, `stacked` на
обеих осях, годы в порядке API, tooltip/ось в валюте ответа, деньги остаются
строками, ошибка диаграммы не блокирует дашборд, скрытая таблица даёт
screen-reader'у те же данные и не влияет на layout. Полный frontend —
**327 SUCCESS**, `npm run build` чистый; оба коммита содержат только frontend.

## Проверки (выполнены ревьюером)

| Проверка | Результат |
|---|---|
| `.\verify.ps1 -FrontendOnly` (Karma, Edge headless) | **327 SUCCESS** |
| `npm run build` | успешно, предупреждений сборки нет; initial 700.02 kB |
| `git show --stat b692432 1eda14e` | 21 файл, только `frontend/**` + тесты |
| `models.ts` / `schema.ts` vs `backend/app/schemas/dashboard.py`, `api/routes/dashboard.py` | поля `year/dividends/coupons/total`, `mode`, `currency`, enum `all\|paid\|expected` и путь `/api/dashboard/income-by-year` совпадают |
| mapping/stacked/tooltip/a11y (чтение + сопоставление с тестами) | dataset'ы и цвета не перепутаны, нулевой компонент года не отбрасывается |

## Ответы по чек-листу

| # | Проверка | Результат |
|---|---|---|
| 1 | Stacked bar, два dataset, `stacked` x/y, годы по возрастанию, tooltip/compact Y в валюте, легенда | ✅ «Дивиденды» `#0f766e` / «Купоны» `#f59e0b`, общий `stack: 'income'`; `x.stacked`/`y.stacked: true`, `beginAtZero`; tooltip `formatChartMoney` + footer «Итого», ось `formatCompactMoney`, валюта из ответа; легенда bottom. Сортировку лет делает backend, frontend порядок сохраняет |
| 2 | Режимы «Все/Выплаченные/Ожидаемые»: default all, `mode` в запросе, spinner, сохранение графика при ошибке, retry | ✅ `ngOnInit → load('all')`, guard на повторный тот же режим, `mode` уходит всегда; overlay при `loading && data`; при ошибке `data` не затирается; retry повторяет `requestedMode`; R1/R2 закрыты и покрыты тестами |
| 3 | Dashboard: секция, независимая загрузка, ошибка диаграммы не ломает карточки/позиции | ✅ секция после «Динамики стоимости»; собственные `loading/error/data`; тест фиксирует 6 карточек, error-state диаграммы и `p-table` при её падении |
| 4 | A11y: aria-label/describedby, скрытая таблица (год/дивиденды/купоны/итог), canvas не единственный носитель | ✅ `role="img"` + `aria-label` + `aria-describedby` на уникальную таблицу с caption (режим + валюта) и `<th scope="col">`; `visually-hidden` — absolute/clip, layout не ломает; loading-status вынесен из `role="img"` |
| 5 | Деньги строками; Number только для Chart.js; нет `any`/бизнес-расчётов | ✅ `Number()` только в datasets, y-tick, tooltip-сумме и aria-форматировании; `total` берётся из API; `any` нет |
| 6 | Типы/схема из OpenAPI, нет шума | ✅ только три алиаса в `models.ts`; `schema.ts` — вывод openapi-typescript, соответствует backend 8A |
| 7 | Тесты: mapping, stacked options, mode switch, empty/error/retry, a11y, dashboard independence; 327/build | ✅ 327 SUCCESS, build чистый; остаточные пробелы — O4 |
| 8 | Коммит: только frontend, без backend/PII | ✅ 21 файл в двух коммитах, backend/миграций/PII нет; чужие спеки (`app`, `shell`) обновлены только добавлением spy |

## Повторное ревью `1eda14e`: Required закрыты

| # | Замечание | Статус | Доказательство |
|---|---|---|---|
| **R1** | После неудачной смены режима подписи/caption/aria описывали запрошенный режим, а не показанный | ✅ закрыт | `requestedMode` — только для selectButton/retry; `displayedMode = data()?.mode ?? requestedMode()` (`component.ts:182`), от него считаются `modeLabel`, `chartAriaLabel` и caption (`html:6,60,80`). Тест: `all` → падение `expected` → `displayedMode()='all'`, `modeLabel()='Все'`, caption «режим Все», aria «выплаченные и ожидаемые», данные прежние, retry идёт с `requestedMode`. |
| **R2** | Ошибка обновления при пустом предыдущем ответе не рендерилась и не имела retry | ✅ закрыт | Error-баннер (`html:34-46`) теперь внутри ветки `data()` и до `isEmpty` (`:48`), поэтому при `{ years: [] }` видны `p-message` и «Повторить». Тест `shows an error banner and retry when an empty chart fails to refresh` проверяет empty-state + error + текст кнопки. |

Новых Required по диффу нет. `retry()` использует `requestedMode`, поэтому
повторяет именно неудавшийся режим; stale-ответы по-прежнему отсекаются
`requestSequence` (добавлен тест на гонку).

## Optional

Закрыто в `1eda14e`:

- ~~O1~~ overlay `role="status"` вынесен из `role="img"` в
  `.income-chart__plot`, добавлен regression-тест на вложенность.
- ~~O3~~ общие money-хелперы вынесены в `core/formatting/chart-format.ts`
  (`formatChartMoney`, `formatCompactMoney`), `value-chart` переведён на них.
- ~~O5~~ `tableId` уникален (`income-by-year-table-<n>`), тесты и dashboard
  используют фактический id.
- ~~O7~~ в tooltip добавлен footer «Итого»; покрыт тестом.
- O2 частично: tooltip/ось/aria используют `data.currency`, в caption
  добавлена валюта; ячейки таблицы по-прежнему сырые строки (`300.00`).
- O4 частично: добавлены тесты нулевого года, tooltip/footer/y-tick, гонки;
  не покрыты клик retry в пустом состоянии и отсутствие второго запроса на
  инициализации.

Осталось (не блокирует):

- **O2.** Ячейки скрытой таблицы — сырые money-строки без `MoneyPipe`;
  валюта теперь только в caption.
- **O4.** Нет теста на клик «Повторить» после ошибки в пустом состоянии и на
  «один запрос при инициализации»; responsive 360/1280 — вручную.
- **O6.** График живёт только в ветке `@else` дашборда, поэтому при нуле
  открытых позиций (`isEmpty()` дашборда) исторические выплаты по годам
  недоступны — секция не рендерится. Если это не осознанно, показывать график
  и для «Нет открытых позиций».
- **O8.** `FRONTEND_HANDOFF.md` так и не содержит контракт
  `/api/dashboard/income-by-year` (8A O6). `docs/README.md` обновлён до 327.

## Nit

- **N1.** ~~Дубль landmark~~ закрыт: обёртка дашборда стала `<div>`.
- **N2.** При ошибке с имеющимися данными одновременно показываются inline
  `p-message` и toast с тем же текстом — возможно, намеренно, но шумно.
- **N3.** При неудачной смене режима selectButton подсвечивает запрошенный
  режим, а подсказка честно говорит «Режим: Все»; расхождение объясняет
  error-баннер, но взгляд всё равно цепляется. Можно откатывать toggle к
  `displayedMode`.
- **N4.** Footer «Итого» считается по items tooltip, поэтому при скрытом в
  легенде dataset сумма будет частичной.
- **N5.** `dashboard-page.spec.ts:413` проверяет только наличие `p-table`, а не
  строки позиций; достаточно `app-stat-card`/`p-table`, чтобы поймать
  «карточки живы», но не «данные позиций на месте».
- **N6.** В прогоне тестов остаётся сторонний warning `'QuotesService defaults
  the history period to 1Y' has no expectations` — не относится к 8B, но
  противоречит привычке «0 предупреждений».

## Merge

**Можно merge.** Critical и Required нет; 327 frontend зелёные, build чистый,
backend не тронут. Optional/Nit можно закрывать после merge.
