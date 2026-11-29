# Учет инвестиций — frontend

Angular-приложение для локального учёта одного инвестиционного портфеля. Работает
только с backend API `/api`; все бизнес-расчёты (стоимость, средние, доли,
купоны, итоги) выполняет backend.

## Экраны

Все экраны реализованы, заглушек Stage 0 больше нет:

| Маршрут | Экран |
|---|---|
| `/dashboard` | Итоги портфеля, график стоимости, доходы по годам, открытые позиции и ближайшие купоны; переключатель периода `1M/3M/1Y/ALL` |
| `/portfolio` | Позиции, итоги, фильтр «Все/Акции/Облигации», поиск и добавление активов MOEX |
| `/assets/:assetId` | Карточка актива: позиция, операции BUY/SELL (создание, редактирование, удаление), доходы, история котировок |
| `/income` | Доходы: вкладки выплаченных, ожидаемых купонов и ожидаемых дивидендов, фильтры, создание/редактирование/удаление, отметка «выплачен» |
| `/import` | Импорт XLSX-отчёта Т-Банка: загрузка, preview, маппинг активов, commit и обновление котировок |
| `/settings` | Настройки обновления котировок и периода дашборда, статус системы, ручной refresh MOEX, backup и экспорт JSON/CSV |

`/` перенаправляет на `/dashboard`; неизвестный маршрут показывает страницу
«Не найдено».

## Стек и версии

| Компонент | Версия |
|---|---|
| Node.js / npm | 24.22.0 / 11.19.1 (подходят LTS 20/22/24) |
| Angular core / CLI / build | **20.3.34** / **20.3.42** / **20.3.42** |
| PrimeNG / `@primeuix/themes` | **20.4.0** / **2.0.0** (MIT, без license key) |
| TypeScript / RxJS / Zone.js | **5.9.3** / **7.8.2** / **0.15.1** |
| Chart.js | **4.4.9** |
| Karma / Jasmine | **6.4.4** / **5.9.0** |
| `openapi-typescript` | **7.13.0** |

PrimeNG 20.x и 21.x — MIT-линейка; PrimeNG 22+ требует коммерческую
лицензию. Не обновляйте PrimeNG до 22+ без юридического решения.

## Установка и dev-запуск

```powershell
cd frontend
npm ci
npm start
```

Приложение: <http://localhost:4200>. Dev-сервер проксирует `/api` на
`http://127.0.0.1:8000` (`proxy.conf.json`). Backend запускается отдельно:

```powershell
cd ..\backend
python -m uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Проверка прокси: <http://localhost:4200/api/health>. Если `uv` не установлен,
используйте `python -m uv ...`; миграции: `uv run alembic upgrade head`.

### Демо-данные

Seed создаёт портфель, SBER, ОФЗ 26238, операции, котировки и доходы без
обращений к сети:

```powershell
cd backend
uv run alembic upgrade head
uv run python -m app.scripts.seed_demo
```

Повторный seed идемпотентен. Подробнее — в
[`backend/README.md`](../backend/README.md).

## Тесты

```powershell
# Edge (Windows)
$env:CHROME_BIN = 'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
npm run test:ci

# либо Chrome
$env:CHROME_BIN = 'C:\Program Files\Google\Chrome\Application\chrome.exe'
npm run test:ci
```

`test:ci` = `ng test --watch=false --browsers=ChromeHeadless`; `npm test`
запускает watch-режим. Тесты не ходят в реальный HTTP: сервисы мокаются, для
клиента используется `provideHttpClientTesting()`. Текущее состояние — **327
passed**. Из корня репозитория все проверки запускает `.\verify.ps1`
(`-FrontendOnly` — только frontend, `-SkipBuild`/`-SkipTests` — сокращённый
прогон).

## Сборка

```powershell
npm run build
```

Angular 20 application builder пишет production-сборку в
**`<repo-root>\dist\browser`** (в этом репозитории —
`D:\Work\ai test\dist\browser`) благодаря `"outputPath": { "base": "../dist" }`
в `angular.json`. Не путайте с `frontend/dist`: FastAPI раздаёт только
repo-root `dist/browser`.

## Импорт брокерского отчёта

Экран `/import` доступен из sidebar и мобильного меню, по ссылке «Импорт
отчёта» в «Портфеле» и из карточки «Импорт истории сделок» в «Настройках».
Поток:

1. выбрать один `.xlsx` до 20 МБ (проверка расширения и размера в браузере);
2. нажать «Проверить отчёт» — preview строится без записи в БД;
3. посмотреть карточки и вкладки «Сделки», «Корректировки», «Пропущено»,
   «Сверка остатков», «Активы», «Проблемы»;
4. для `UNRESOLVED`-активов выбрать локальный актив (список фильтруется по
   типу) и применить — preview пересчитается; MOEX-поиска/создания в маппинге
   пока нет;
5. при необходимости включить `allow_skips`/`accept_mismatches`; `allow_skips`
   пропускает parser/deal-ошибки, ошибки корректировок и сбои MOEX/bondization
   с warning, а в API/CLI также `UNRESOLVED`; `accept_mismatches` нужен для
   фондовых `UNSUPPORTED`. Доступность commit зависит от ошибок разбора,
   oversold и подтверждения расхождений;
6. выполнить commit — уходит SHA-256 из preview, при `409` экран обновляет
   preview;
7. после результата нажать «Обновить котировки» (`POST /api/quotes/refresh`).

Карточки показывают `adjustments_total/in/out/duplicate/error`; результат —
`adjustments_created/skipped`. Adjustment-only отчёт коммитится без
подтверждения расхождений и показывает «Корректировки записаны в портфель».
В карточке актива `ADJUST_IN/OUT` read-only, цена показывается как «—».

Серверные лимиты XLSX: 10 000 строк, 256 колонок, 20 000 merged-диапазонов,
5 000 000 merged-клеток, 32 МБ XML листа; upload — 20 МБ, ZIP — 200 МБ.
Импорт не создаёт и не меняет доходы (`income`): купоны и дивиденды остаются
вне scope. Фонды `TQTF`/ПАИ/ETF/БПИФ пропускаются; РЕПО/СПБ/внебиржевые идут как
обычные `BUY/SELL`; корпоративные действия закрываются `ADJUST_IN/OUT` и меняют
только количество, не cost basis. Реальный импорт 2022–2026 выполнен
2026-11-22 (477 операций); котировки появятся после `quotes/refresh`.

Сервис — `core/services/broker-import.service.ts` (multipart `preview`/`commit`,
`asset_map` JSON, флаги, `expected_sha256`). В тестах экрана: initial, выбор
файла, preview, вкладки (включая «Корректировки»), счётчики adjustments,
маппинг, флаги, OVERSOLD, adjustment-only, read-only `ADJUST_IN/OUT`, ошибки
400/409/413/422/502, пустой preview, stale commit, ARIA, обновление котировок.

## Ожидаемые дивиденды

На `/income` есть вкладка **«Ожидаемые дивиденды»** (`EXPECTED` + `DIVIDEND`)
и кнопка **«Добавить ожидаемые дивиденды»**:

- bulk-диалог: год `2000…current+2`, только акции, текущее количество из
  positions, сумма на акцию (1–6 знаков, `> 0`), предзаполнение существующих
  прогнозов; диалог задаёт только сумму, даты по умолчанию — 31.12 и
  `record_date` = дата выплаты;
- сохранение отправляет только отмеченные строки с суммой `> 0`, показывает
  `created/updated/skipped` и `warnings`; снятый флажок не удаляет прогноз;
- в таблице доступны «Выплачено», изменение и удаление; после выплаты прогноз
  исчезает, строка переходит в фактические дивиденды.

На дашборде добавлена карточка «Ожидаемые дивиденды» из
`totals.expected_dividends`; сетка остаётся адаптивной. Сервис —
`IncomeService.upsertExpectedDividends(year, items)`. Тесты покрывают границы
года, повторное открытие, ошибки/retry, отправку items, счётчики, предзаполнение,
«Выплачено», dashboard-карточку и ARIA/фокус. Полный сценарий —
[`../docs/EXPECTED_DIVIDENDS.md`](../docs/EXPECTED_DIVIDENDS.md).

## Доходы по годам

На `/dashboard` под графиком стоимости есть секция **«Дивиденды и купоны по
годам»** — stacked bar с двумя dataset (дивиденды/купоны):

- режимы «Все», «Выплаченные», «Ожидаемые»; по умолчанию `all`;
- tooltip, ось Y и подписи — в рублях из `currency` ответа;
- отдельные `loading`/empty/error/retry; ошибка графика не блокирует карточки,
  позиции и ближайшие купоны;
- `aria-label`/`aria-describedby` и визуально скрытая таблица
  «год / дивиденды / купоны / итого» для screen-reader'ов;
- годы идут в порядке API, нулевые годы не показываются.

Сервис — `DashboardService.getIncomeByYear(mode)`; контракт —
`GET /api/dashboard/income-by-year?mode=all|paid|expected`. Деньги остаются
строками API, в Chart.js преобразуются в `number` только для отрисовки. Тесты
покрывают mapping/stacked options, смену режима, empty/error/retry, a11y-таблицу,
нулевой компонент и независимость от остального дашборда. Подробнее —
[`../docs/INCOME_BY_YEAR_CHART.md`](../docs/INCOME_BY_YEAR_CHART.md).

## Production: FastAPI + `start.ps1`

Одна команда из корня репозитория:

```powershell
.\start.ps1
```

Скрипт проверяет `uv` (fallback — `python -m uv`), выполняет
`alembic upgrade head` в `backend`, при отсутствии `dist/browser/index.html`
проверяет Node/npm, при необходимости делает `npm ci` и `npm run build`, затем
запускает `uvicorn app.main:app --host 127.0.0.1 --port 8000` и открывает
браузер только после успешного `GET /api/health` (poll с таймаутом).

Параметры:

```powershell
.\start.ps1 -Build                 # пересобрать frontend перед запуском
.\start.ps1 -Port 8010             # другой порт
.\start.ps1 -NoBrowser             # не открывать браузер
.\start.ps1 -HealthTimeoutSeconds 120  # ждать health-check до 120 секунд
.\start.ps1 -NpmCi -Build          # принудительный чистый npm ci
```

FastAPI после API-роутов раздаёт `dist/browser`: существующий файл отдаётся
напрямую, неизвестный не-API путь (`/dashboard`, `/assets/1`) — `index.html`.
`/api/*`, `/docs` и `/openapi.json` в SPA-fallback не попадают. `index.html`
отдаётся с `Cache-Control: no-cache`, хэшированные JS/CSS/шрифты/картинки — с
`public, max-age=31536000, immutable`. Если сборки нет, статика не включается и
API/dev-режим продолжают работать.

Ручной эквивалент:

```powershell
cd backend
uv run alembic upgrade head
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

## Генерация типов API

Backend должен быть запущен:

```powershell
npm run api:types
```

Скрипт: `openapi-typescript http://127.0.0.1:8000/openapi.json -o src/app/core/api/schema.ts`.
`schema.ts` не редактируется вручную; после изменения backend перегенерируйте
файл и проверьте diff. Удобные алиасы — в `src/app/core/api/models.ts`.
`environment.ts` и `environment.development.ts` используют `apiBaseUrl: '/api'`,
поэтому dev-proxy и production работают на одном origin.

## Структура

```text
src/app/
├── app.component.ts          # корень, <router-outlet />
├── app.config.ts             # router, HTTP + interceptor, PrimeNG Aura, ru-RU
├── app.routes.ts             # shell + lazy-страницы
├── core/
│   ├── api/                  # ApiClient, ApiError, schema.ts, models.ts
│   ├── interceptors/         # api-error.interceptor.ts
│   ├── formatting/           # money/price/percent/share/date pipes, validators
│   └── services/             # dashboard, portfolio, positions, assets, operations,
│                             # income, quotes, settings, system, health,
│                             # broker-import, notifications
├── layout/
│   ├── shell/                # sticky topbar, router outlet, toast, confirm
│   ├── sidebar/              # desktop navigation
│   └── navigation.ts         # nav model + active-section mapping
├── shared/
│   ├── a11y/                 # focus helpers, aria-describedby
│   ├── forms/                # server field errors
│   └── ui/                   # page-header, stat-card, positions-table, chart,
│                             # period-switcher, empty/error/loading states, badges
└── features/
    ├── dashboard/
    ├── portfolio/            # + asset-search-dialog
    ├── asset-detail/         # + operation-dialog
    ├── income/               # + income-form/mark-paid dialogs
    ├── import/               # загрузка, preview, маппинг, commit
    ├── settings/
    └── not-found/
```

Оболочка: sticky topbar + desktop sidebar (≥ 901 px) и hamburger/slide-down меню
на мобильных (≤ 900 px). Активный раздел подсвечивается, `aria-current="page"`
выставляется из одного `activeSection` signal; `/assets/:assetId` относится к
разделу «Портфель».

## Деньги, цены и даты

- Все денежные значения приходят с API **строками** (`"16242.00"`), цены —
  строки с 6 знаками (`"302.000000"`). Клиент не пересчитывает суммы, средние,
  доли и купоны.
- Преобразование строки в `number` допустимо только для отображения в
  `Intl.NumberFormat` (пайпы `money`, `price`, `percent`, `share`).
- `PercentPipe` — для значений, уже выраженных в процентах (`95.123000`).
  `SharePipe` — только для долей портфеля (`0.2789` → `27,89 %`).
- Даты `YYYY-MM-DD` форматируются без `Date`/таймзоны; ISO timestamps — в
  локальной таймзоне браузера (`date` pipe). Длинные доли секунды
  нормализуются до миллисекунд.

## Ограничения

- Поддерживаются площадки MOEX `TQBR` (акции), `TQCB` (корпоративные
  облигации) и `TQOB` (ОФЗ). ОФЗ на `TQOB` поддерживаются.
- Нет авторизации и мультипортфельности: сервис рассчитан на локальный запуск
  `127.0.0.1` с одним портфелем «Мой портфель».
- Импорт отчётов поддерживает только Т-Банк XLSX: доходы и раздел 2 не
  импортируются, `income` не меняется; фонды `TQTF`/ПАИ/ETF/БПИФ пропускаются,
  РЕПО/СПБ идут как обычные `BUY/SELL`, корпоративные действия закрываются
  `ADJUST_IN/OUT` (только количество, не cost basis); один файл за раз; отката
  нет (нужен backup). Маппинг — только по локальным активам. Подробнее —
  [`../docs/BROKER_IMPORT.md`](../docs/BROKER_IMPORT.md).
- Тёмная тема отключена; внешние шрифты не используются, приложение работает
  офлайн (кроме запросов к API/MOEX на backend).
- A11y Stage 5: не проверялись реальные скринридеры, W3C validator,
  Firefox/Safari и инструментальный contrast; Playwright E2E не добавлен.
  Остаётся опциональный `aria-controls` неактивной вкладки `/income`.
- `npm audit --omit=dev`: **0 vulnerabilities**. Полный `npm audit` показывает
  **24 moderate в dev-инструментах** (Angular CLI/build, Karma,
  `openapi-typescript`); high/critical — 0. Это dev-зависимости, production-бандл
  они не затрагивают; обновление требует отдельного решения.

## Диагностика

- **`/api/*` возвращает 404 в dev** — backend не запущен или слушает другой
  порт; проверьте <http://127.0.0.1:8000/api/health>.
- **Production deep link отдаёт JSON 404** — не собран `dist/browser/index.html`
  или FastAPI запущен из другого repo-root; выполните `npm run build` и
  перезапустите `start.ps1`.
- **Порт 8000 занят** — остановите старый процесс либо запустите
  `.\start.ps1 -Port 8010`.
- **Karma не находит браузер** — задайте `CHROME_BIN` (Edge/Chrome) и повторите
  `npm run test:ci`.
- **Устаревшая сборка после изменений** — `.\start.ps1 -Build` или удалите
  `dist`/`.angular/cache`, затем `npm run build`.
- **Нет таблиц / health показывает ошибку БД** — выполните
  `uv run alembic upgrade head` в `backend`.
