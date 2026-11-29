import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideNoopAnimations } from '@angular/platform-browser/animations';
import Aura from '@primeuix/themes/aura';
import { providePrimeNG } from 'primeng/config';
import { of, throwError } from 'rxjs';

import type {
  AssetListItem,
  ExpectedDividendsResponse,
  IncomeItem,
  IncomeListResponse,
  PositionListResponse,
} from '../../../core/api/models';
import { AssetsService } from '../../../core/services/assets.service';
import { IncomeService } from '../../../core/services/income.service';
import { NotificationService } from '../../../core/services/notification.service';
import { PositionsService } from '../../../core/services/positions.service';
import { ExpectedDividendsDialogComponent } from './expected-dividends-dialog.component';

const ASSETS: AssetListItem[] = [
  {
    id: 1,
    secid: 'SBER',
    isin: 'RU0009029540',
    name: 'Сбербанк',
    short_name: 'Сбербанк',
    type: 'STOCK',
    board: 'TQBR',
    currency: 'RUB',
    lot_size: 10,
    is_active: true,
  },
  {
    id: 2,
    secid: 'SU26238RMFS4',
    isin: 'RU000A0JX0J2',
    name: 'ОФЗ 26238',
    short_name: 'ОФЗ 26238',
    type: 'BOND',
    board: 'TQCB',
    currency: 'RUB',
    lot_size: 1,
    is_active: true,
  },
  {
    id: 3,
    secid: 'GAZP',
    isin: 'RU0007661625',
    name: 'Газпром',
    short_name: 'Газпром',
    type: 'STOCK',
    board: 'TQBR',
    currency: 'RUB',
    lot_size: 10,
    is_active: true,
  },
];

const POSITIONS: PositionListResponse = {
  items: [
    {
      asset: { id: 1, secid: 'SBER', name: 'Сбербанк', type: 'STOCK' },
      quantity: 20,
      avg_price: '100.000000',
      avg_price_percent: null,
      current_price: '100.000000',
      current_price_type: 'RUB',
      current_face_value: null,
      market_value: '2000.00',
      invested: '2000.00',
      share: '1.0000',
      price_date: '2026-11-29',
      price_source: 'MANUAL',
      is_stale: false,
    },
  ],
  total_market_value: '2000.00',
  total_invested: '2000.00',
};

const TOTALS = {
  dividends_paid: '200.00',
  coupons_paid: '0.00',
  expected_coupons: '0.00',
  expected_dividends: '600.00',
};

const EXISTING_DIVIDEND: IncomeItem = {
  id: 10,
  asset_id: 1,
  asset_secid: 'SBER',
  kind: 'DIVIDEND',
  status: 'EXPECTED',
  amount_per_unit: '30.420000',
  quantity: 20,
  amount_total: '608.40',
  currency: 'RUB',
  record_date: '2026-12-31',
  pay_date: '2026-12-31',
  source: 'MANUAL',
  note: null,
  is_overdue: false,
};

const EMPTY_INCOMES: IncomeListResponse = { items: [], totals: TOTALS };
const EXISTING_INCOMES: IncomeListResponse = { items: [EXISTING_DIVIDEND], totals: TOTALS };

const SAVE_RESULT: ExpectedDividendsResponse = {
  created: 1,
  updated: 0,
  skipped: 1,
  items: [EXISTING_DIVIDEND],
  totals: TOTALS,
  warnings: ['SBER: дивиденд уже выплачен за этот год.'],
};

const NOTHING_SAVED_RESULT: ExpectedDividendsResponse = {
  created: 0,
  updated: 0,
  skipped: 1,
  items: [],
  totals: TOTALS,
  warnings: ['SBER: дивиденд уже выплачен за этот год.'],
};

describe('ExpectedDividendsDialogComponent', () => {
  let incomes: jasmine.SpyObj<IncomeService>;
  let assets: jasmine.SpyObj<AssetsService>;
  let positions: jasmine.SpyObj<PositionsService>;
  let notifications: jasmine.SpyObj<NotificationService>;

  beforeEach(async () => {
    incomes = jasmine.createSpyObj<IncomeService>('IncomeService', [
      'list',
      'upsertExpectedDividends',
    ]);
    incomes.list.and.returnValue(of(EMPTY_INCOMES));
    incomes.upsertExpectedDividends.and.returnValue(of(SAVE_RESULT));

    assets = jasmine.createSpyObj<AssetsService>('AssetsService', ['list']);
    assets.list.and.returnValue(of({ items: ASSETS }));

    positions = jasmine.createSpyObj<PositionsService>('PositionsService', ['getPositions']);
    positions.getPositions.and.returnValue(of(POSITIONS));

    notifications = jasmine.createSpyObj<NotificationService>('NotificationService', [
      'success',
      'info',
      'warn',
      'error',
    ]);

    await TestBed.configureTestingModule({
      imports: [ExpectedDividendsDialogComponent],
      providers: [
        provideNoopAnimations(),
        providePrimeNG({ theme: { preset: Aura, options: { darkModeSelector: false } } }),
        { provide: IncomeService, useValue: incomes },
        { provide: AssetsService, useValue: assets },
        { provide: PositionsService, useValue: positions },
        { provide: NotificationService, useValue: notifications },
      ],
    }).compileComponents();
  });

  function create(): ComponentFixture<ExpectedDividendsDialogComponent> {
    const fixture = TestBed.createComponent(ExpectedDividendsDialogComponent);
    fixture.componentRef.setInput('visible', true);
    fixture.detectChanges();
    return fixture;
  }

  it('loads stocks, quantities and existing dividends for the current year', () => {
    incomes.list.and.returnValue(of(EXISTING_INCOMES));
    const fixture = create();
    const component = fixture.componentInstance;
    const year = new Date().getFullYear();
    const content = fixture.nativeElement.textContent ?? '';

    expect(component.year()).toBe(year);
    expect(assets.list).toHaveBeenCalled();
    expect(positions.getPositions).toHaveBeenCalled();
    expect(incomes.list).toHaveBeenCalledWith({
      status: 'EXPECTED',
      kind: 'DIVIDEND',
      from: `${year}-01-01`,
      to: `${year}-12-31`,
    });
    expect(component.rows().map((row) => row.asset.secid)).toEqual(['GAZP', 'SBER']);
    const sber = component.rows().find((row) => row.asset.secid === 'SBER');
    expect(sber?.enabled).toBeTrue();
    expect(component.amountFor(1)).toBe('30.42');
    expect(sber?.quantity).toBe(20);
    expect(content).toContain('SBER');
    expect(content).toContain('GAZP');
    expect(content).not.toContain('SU26238RMFS4');
  });

  it('limits year options to 2000 and current+2', () => {
    const fixture = create();
    const component = fixture.componentInstance;
    const currentYear = new Date().getFullYear();
    const values = component.yearOptions().map((option) => option.value);

    expect(values[0]).toBe(currentYear + 2);
    expect(values[values.length - 1]).toBe(2000);
  });

  it('reloads when reopened and resets the year to the current one', () => {
    const fixture = create();
    const component = fixture.componentInstance;
    const currentYear = new Date().getFullYear();
    component.onYearChange(currentYear + 1);

    fixture.componentRef.setInput('visible', false);
    fixture.detectChanges();
    fixture.componentRef.setInput('visible', true);
    fixture.detectChanges();

    expect(component.year()).toBe(currentYear);
    expect(incomes.list.calls.mostRecent().args[0]?.from).toBe(`${currentYear}-01-01`);
  });

  it('shows a load error and retries', () => {
    assets.list.and.returnValues(
      throwError(() => new Error('offline')),
      of({ items: ASSETS }),
    );
    const fixture = create();
    const component = fixture.componentInstance;

    expect(component.loadError()).toContain('Произошла непредвиденная ошибка');
    expect(fixture.nativeElement.textContent).toContain('Не удалось загрузить акции');

    component.retry();
    fixture.detectChanges();

    expect(component.loadError()).toBeNull();
    expect(component.rows().length).toBe(2);
  });

  it('keeps the dialog open and shows a save error', () => {
    incomes.upsertExpectedDividends.and.returnValue(
      throwError(() => new Error('save failed')),
    );
    const fixture = create();
    const component = fixture.componentInstance;

    component.onIncludeChange(1, true);
    component.onAmountChange(1, '30.42');
    component.save();
    fixture.detectChanges();

    expect(component.serverError()).toContain('Произошла непредвиденная ошибка');
    expect(component.visible()).toBeTrue();
    expect(fixture.nativeElement.textContent).toContain('Произошла непредвиденная ошибка');
  });

  it('does not report success when every row was skipped', () => {
    incomes.upsertExpectedDividends.and.returnValue(of(NOTHING_SAVED_RESULT));
    const fixture = create();
    const component = fixture.componentInstance;

    component.onIncludeChange(1, true);
    component.onAmountChange(1, '30.42');
    component.save();
    fixture.detectChanges();

    expect(notifications.success).not.toHaveBeenCalled();
    expect(notifications.warn).toHaveBeenCalledWith(
      'SBER: дивиденд уже выплачен за этот год.',
      'Не все прогнозы сохранены',
    );
  });

  it('round-trips six fraction digits without rounding', () => {
    positions.getPositions.and.returnValue(
      of({
        ...POSITIONS,
        items: [{ ...POSITIONS.items[0], quantity: 100_000 }],
      }),
    );
    incomes.list.and.returnValue(
      of({
        items: [
          {
            ...EXISTING_DIVIDEND,
            amount_per_unit: '30.420001',
            quantity: 100_000,
            amount_total: '3042000.10',
          },
        ],
        totals: TOTALS,
      }),
    );

    const fixture = create();
    const component = fixture.componentInstance;

    expect(component.amountFor(1)).toBe('30.420001');
    component.save();
    fixture.detectChanges();

    expect(incomes.upsertExpectedDividends).toHaveBeenCalledWith(component.year(), [
      { asset_id: 1, amount_per_unit: '30.420001' },
    ]);
  });

  it('keeps focus and the typed value while entering an amount', () => {
    const fixture = create();
    const component = fixture.componentInstance;
    component.onIncludeChange(1, true);
    fixture.detectChanges();

    const input = fixture.nativeElement.querySelector(
      '#expected-div-amount-1',
    ) as HTMLInputElement | null;

    expect(input).not.toBeNull();
    input?.focus();

    for (const value of ['3', '30', '30.', '30.4']) {
      if (!input) {
        break;
      }
      input.value = value;
      input.dispatchEvent(new Event('input'));
      fixture.detectChanges();

      expect(document.activeElement).toBe(input);
    }

    expect(component.amountFor(1)).toBe('30.4');
  });

  it('reloads existing dividends when the year changes', () => {
    const fixture = create();
    const component = fixture.componentInstance;
    const nextYear = new Date().getFullYear() + 1;

    component.onYearChange(nextYear);
    fixture.detectChanges();

    expect(component.year()).toBe(nextYear);
    expect(incomes.list.calls.mostRecent().args[0]?.from).toBe(`${nextYear}-01-01`);
    expect(incomes.list.calls.mostRecent().args[0]?.to).toBe(`${nextYear}-12-31`);
  });

  it('sends only selected positive amounts and reports skipped warnings', () => {
    const fixture = create();
    const component = fixture.componentInstance;
    const year = component.year();

    component.onIncludeChange(1, true);
    component.onAmountChange(1, '30,42');
    component.onIncludeChange(3, true);
    component.onAmountChange(3, '');
    component.save();

    expect(component.validationError()).toContain('Укажите сумму больше нуля');
    expect(incomes.upsertExpectedDividends).not.toHaveBeenCalled();

    component.onIncludeChange(3, false);
    expect(component.validationError()).toBeNull();

    component.onIncludeChange(3, true);
    component.onAmountChange(3, '0');
    component.save();
    expect(component.validationError()).toContain('Укажите сумму больше нуля');

    component.onAmountChange(3, '1.1234567');
    component.save();
    expect(component.validationError()).toContain('Укажите сумму больше нуля');

    component.onIncludeChange(3, false);
    component.save();
    fixture.detectChanges();

    expect(incomes.upsertExpectedDividends).toHaveBeenCalledWith(year, [
      { asset_id: 1, amount_per_unit: '30.42' },
    ]);
    expect(notifications.success).toHaveBeenCalledWith(
      'Создано: 1, обновлено: 0, пропущено: 1.',
      'Ожидаемые дивиденды сохранены',
    );
    expect(notifications.warn).toHaveBeenCalledWith(
      'SBER: дивиденд уже выплачен за этот год.',
      'Не все прогнозы сохранены',
    );
    expect(component.visible()).toBeFalse();
  });
});
