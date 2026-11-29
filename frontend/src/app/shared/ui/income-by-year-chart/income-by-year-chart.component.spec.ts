import { ChangeDetectionStrategy, Component, input } from '@angular/core';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideNoopAnimations } from '@angular/platform-browser/animations';
import Aura from '@primeuix/themes/aura';
import type { ChartData, ChartOptions } from 'chart.js';
import { ChartModule } from 'primeng/chart';
import { providePrimeNG } from 'primeng/config';
import { Subject, of, throwError } from 'rxjs';

import { ApiError } from '../../../core/api/api-error';
import type { IncomeByYearResponse } from '../../../core/api/models';
import { DashboardService } from '../../../core/services/dashboard.service';
import { NotificationService } from '../../../core/services/notification.service';
import {
  IncomeByYearChartComponent,
  buildIncomeByYearAriaLabel,
  buildIncomeByYearChartData,
  buildIncomeByYearChartOptions,
} from './income-by-year-chart.component';

@Component({
  selector: 'p-chart',
  standalone: true,
  template: '<div class="chart-stub"></div>',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
class ChartStubComponent {
  readonly type = input<string>();
  readonly data = input<ChartData>();
  readonly options = input<ChartOptions>();
  readonly ariaLabel = input<string>();
}

const DATA: IncomeByYearResponse = {
  mode: 'all',
  currency: 'RUB',
  years: [
    { year: 2025, dividends: '1000.00', coupons: '250.00', total: '1250.00' },
    { year: 2026, dividends: '300.00', coupons: '525.00', total: '825.00' },
  ],
};

const EMPTY: IncomeByYearResponse = { mode: 'all', currency: 'RUB', years: [] };

describe('IncomeByYearChartComponent', () => {
  let dashboard: jasmine.SpyObj<DashboardService>;
  let notifications: jasmine.SpyObj<NotificationService>;

  beforeEach(async () => {
    dashboard = jasmine.createSpyObj<DashboardService>('DashboardService', [
      'getDashboard',
      'getIncomeByYear',
    ]);
    dashboard.getIncomeByYear.and.returnValue(of(DATA));

    notifications = jasmine.createSpyObj<NotificationService>('NotificationService', [
      'success',
      'info',
      'warn',
      'error',
    ]);

    await TestBed.configureTestingModule({
      imports: [IncomeByYearChartComponent],
      providers: [
        provideNoopAnimations(),
        providePrimeNG({ theme: { preset: Aura, options: { darkModeSelector: false } } }),
        { provide: DashboardService, useValue: dashboard },
        { provide: NotificationService, useValue: notifications },
      ],
    })
      .overrideComponent(IncomeByYearChartComponent, {
        remove: { imports: [ChartModule] },
        add: { imports: [ChartStubComponent] },
      })
      .compileComponents();
  });

  function create(): ComponentFixture<IncomeByYearChartComponent> {
    const fixture = TestBed.createComponent(IncomeByYearChartComponent);
    fixture.detectChanges();
    return fixture;
  }

  it('loads the default all mode and renders the chart plus a11y table', () => {
    const fixture = create();
    const element = fixture.nativeElement as HTMLElement;
    const chart = element.querySelector('.income-chart__canvas');

    expect(dashboard.getIncomeByYear).toHaveBeenCalledWith('all');
    expect(fixture.componentInstance.requestedMode()).toBe('all');
    expect(element.querySelector('.chart-stub')).not.toBeNull();
    expect(chart?.getAttribute('role')).toBe('img');
    expect(chart?.getAttribute('aria-describedby')).toBe(fixture.componentInstance.tableId);
    expect(fixture.componentInstance.tableId).toContain('income-by-year-table-');

    const table = element.querySelector(`#${fixture.componentInstance.tableId}`);
    expect(table).not.toBeNull();
    expect(table?.querySelectorAll('tbody tr').length).toBe(2);
    expect(table?.textContent).toContain('2026');
    expect(table?.textContent).toContain('300.00');
    expect(table?.textContent).toContain('525.00');
    expect(table?.textContent).toContain('825.00');
  });

  it('switches mode, keeps the previous chart while loading and reloads data', () => {
    const fixture = create();
    const component = fixture.componentInstance;
    const pending = new Subject<IncomeByYearResponse>();
    dashboard.getIncomeByYear.and.returnValue(pending.asObservable());

    component.onModeChange('paid');
    fixture.detectChanges();

    expect(dashboard.getIncomeByYear).toHaveBeenCalledWith('paid');
    expect(component.loading()).toBeTrue();
    expect(fixture.nativeElement.querySelector('.chart-stub')).not.toBeNull();
    expect(fixture.nativeElement.querySelector('.income-chart__overlay')).not.toBeNull();
    expect(
      fixture.nativeElement.querySelector('.income-chart__plot > .income-chart__overlay'),
    ).not.toBeNull();
    expect(
      fixture.nativeElement.querySelector('.income-chart__canvas .income-chart__overlay'),
    ).toBeNull();

    pending.next({ ...DATA, mode: 'paid' });
    pending.complete();
    fixture.detectChanges();

    expect(component.loading()).toBeFalse();
    expect(component.requestedMode()).toBe('paid');
    expect(component.displayedMode()).toBe('paid');
  });

  it('shows an empty state when there are no years', () => {
    dashboard.getIncomeByYear.and.returnValue(of(EMPTY));
    const fixture = create();
    const element = fixture.nativeElement as HTMLElement;

    expect(element.querySelector('app-empty-state')).not.toBeNull();
    expect(element.querySelector('.chart-stub')).toBeNull();
    expect(element.querySelector('[id^="income-by-year-table"]')).toBeNull();
  });

  it('shows an error state and retries', () => {
    dashboard.getIncomeByYear.and.returnValues(
      throwError(() => new ApiError(0, 'NETWORK_ERROR', 'Нет связи с сервером')),
      of(DATA),
    );
    const fixture = create();
    const element = fixture.nativeElement as HTMLElement;

    expect(element.querySelector('app-error-state')).not.toBeNull();
    expect(element.textContent).toContain('Нет связи с сервером');

    const component = fixture.componentInstance;
    component.retry();
    fixture.detectChanges();

    expect(element.querySelector('app-error-state')).toBeNull();
    expect(element.querySelector('.chart-stub')).not.toBeNull();
  });

  it('keeps the existing chart and notifies when a mode switch fails', () => {
    const fixture = create();
    const element = fixture.nativeElement as HTMLElement;
    dashboard.getIncomeByYear.and.returnValue(
      throwError(() => new ApiError(0, 'NETWORK_ERROR', 'Нет связи с сервером')),
    );

    fixture.componentInstance.onModeChange('expected');
    fixture.detectChanges();

    expect(element.querySelector('.chart-stub')).not.toBeNull();
    expect(element.querySelector('.income-chart__error')).not.toBeNull();
    expect(notifications.error).toHaveBeenCalled();

    expect(fixture.componentInstance.requestedMode()).toBe('expected');
    expect(fixture.componentInstance.displayedMode()).toBe('all');
    expect(fixture.componentInstance.modeLabel()).toBe('Все');
    expect(element.querySelector('caption')?.textContent).toContain('режим Все');
    expect(fixture.componentInstance.chartAriaLabel()).toContain('выплаченные и ожидаемые');
    expect(fixture.componentInstance.chartData().datasets[0].data).toEqual([1000, 300]);
  });

  it('shows an error banner and retry when an empty chart fails to refresh', () => {
    dashboard.getIncomeByYear.and.returnValue(of(EMPTY));
    const fixture = create();
    const element = fixture.nativeElement as HTMLElement;
    dashboard.getIncomeByYear.and.returnValue(
      throwError(() => new ApiError(0, 'NETWORK_ERROR', 'Нет связи с сервером')),
    );

    fixture.componentInstance.onModeChange('expected');
    fixture.detectChanges();

    expect(element.querySelector('app-empty-state')).not.toBeNull();
    expect(element.querySelector('.income-chart__error')).not.toBeNull();
    expect(element.querySelector('.income-chart__error')?.textContent).toContain('Повторить');
    expect(element.querySelector('.income-chart__error')?.textContent).toContain(
      'Нет связи с сервером',
    );
  });

  it('ignores a stale response when modes switch quickly', () => {
    const first = new Subject<IncomeByYearResponse>();
    const second = new Subject<IncomeByYearResponse>();
    dashboard.getIncomeByYear.and.returnValues(
      first.asObservable(),
      second.asObservable(),
    );
    const fixture = create();
    const component = fixture.componentInstance;

    component.onModeChange('paid');
    second.next({ ...DATA, mode: 'paid' });
    second.complete();
    fixture.detectChanges();

    first.next(DATA);
    first.complete();
    fixture.detectChanges();

    expect(component.displayedMode()).toBe('paid');
    expect(component.data()?.mode).toBe('paid');
  });

  it('maps API years to stacked dividend and coupon datasets', () => {
    const data = buildIncomeByYearChartData(DATA);
    const options = buildIncomeByYearChartOptions();

    expect(data.labels).toEqual(['2025', '2026']);
    expect(data.datasets.map((dataset) => dataset.label)).toEqual(['Дивиденды', 'Купоны']);
    expect(data.datasets[0].data).toEqual([1000, 300]);
    expect(data.datasets[1].data).toEqual([250, 525]);
    expect(data.datasets.every((dataset) => dataset.stack === 'income')).toBeTrue();
    expect(options.responsive).toBeTrue();
    expect(options.maintainAspectRatio).toBeFalse();
    expect(options.plugins?.legend?.position).toBe('bottom');
    expect(options.plugins?.tooltip?.mode).toBe('index');
    expect((options.scales?.['x'] as { stacked?: boolean }).stacked).toBeTrue();
    expect((options.scales?.['y'] as { stacked?: boolean }).stacked).toBeTrue();
    expect(options.scales?.['y']).toBeDefined();
  });

  it('keeps a zero-valued component and formats tooltip and axis callbacks', () => {
    const zeroData: IncomeByYearResponse = {
      mode: 'all',
      currency: 'RUB',
      years: [{ year: 2026, dividends: '0.00', coupons: '525.00', total: '525.00' }],
    };
    const data = buildIncomeByYearChartData(zeroData);
    const options = buildIncomeByYearChartOptions('RUB');

    expect(data.datasets[0].data).toEqual([0]);
    expect(data.datasets[1].data).toEqual([525]);

    const label = options.plugins?.tooltip?.callbacks?.label as
      | ((context: unknown) => string)
      | undefined;
    const footer = options.plugins?.tooltip?.callbacks?.footer as
      | ((items: unknown[]) => string)
      | undefined;
    const tick = options.scales?.['y']?.ticks?.callback as
      | ((value: unknown) => string)
      | undefined;

    const labelText = label?.({
      dataset: { label: 'Купоны' },
      parsed: { y: 525 },
    });
    const footerText = footer?.([
      { parsed: { y: 0 } },
      { parsed: { y: 525 } },
    ]);
    const tickText = tick?.(1000);

    expect(labelText?.replace(/[\u00a0\u202f]/g, ' ')).toBe('Купоны: 525,00 ₽');
    expect(footerText?.replace(/[\u00a0\u202f]/g, ' ')).toBe('Итого: 525,00 ₽');
    expect(tickText?.replace(/[\u00a0\u202f]/g, ' ')).toBe('1 тыс. ₽');
  });

  it('describes the stacked chart for screen readers', () => {
    const label = buildIncomeByYearAriaLabel(DATA, 'all').replace(/[\u00a0\u202f]/g, ' ');

    expect(label).toContain('с 2025 по 2026');
    expect(label).toContain('дивиденды 300,00 ₽');
    expect(label).toContain('купоны 525,00 ₽');
    expect(label).toContain('итого 825,00 ₽');
    expect(buildIncomeByYearAriaLabel(null, 'paid')).toContain('нет данных');
  });
});
