import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideNoopAnimations } from '@angular/platform-browser/animations';
import { provideRouter } from '@angular/router';
import Aura from '@primeuix/themes/aura';
import { providePrimeNG } from 'primeng/config';
import { of, Subject, throwError } from 'rxjs';

import { ApiError } from '../../core/api/api-error';
import type {
  AssetListItem,
  BrokerAdjustment,
  BrokerChainRow,
  BrokerDeal,
  BrokerImportPreview,
  BrokerImportResult,
} from '../../core/api/models';
import { AssetsService } from '../../core/services/assets.service';
import { BrokerImportService } from '../../core/services/broker-import.service';
import { NotificationService } from '../../core/services/notification.service';
import { QuotesService } from '../../core/services/quotes.service';
import { ImportPage, importFileSize } from './import-page';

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
    id: 5,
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

const IMPORT_DEAL: BrokerDeal = {
  row_number: 10,
  trade_number: '1001',
  trade_date: '2025-03-01',
  trade_time: '10:15:00',
  side: 'BUY',
  code: 'SBER',
  asset_name: 'Сбербанк',
  isin: 'RU0009029540',
  board: 'TQBR',
  quantity: 10,
  price: '300.000000',
  price_currency: 'RUB',
  amount_no_akd: '3000.00',
  akd: '0.00',
  amount_total: '3000.00',
  settlement_currency: 'RUB',
  external_id: 'broker:tbank:1001',
  status: 'IMPORT',
  reason: null,
  asset_id: 1,
  asset_resolution: 'EXISTING',
  issues: [],
};

const SKIPPED_DEAL: BrokerDeal = {
  ...IMPORT_DEAL,
  row_number: 11,
  trade_number: '1002',
  code: 'TMOS',
  asset_name: 'Т-Технологии',
  isin: 'RU000A1075R4',
  board: 'TQTF',
  side: 'BUY',
  quantity: 1,
  price: '2500.000000',
  amount_total: '2500.00',
  status: 'SKIPPED',
  reason: 'Площадка TQTF не поддерживается',
  asset_id: null,
  asset_resolution: 'UNSUPPORTED',
};

const ERROR_DEAL: BrokerDeal = {
  ...IMPORT_DEAL,
  row_number: 12,
  trade_number: '1003',
  code: 'ENPG',
  asset_name: 'ЭН+ ГРУП',
  isin: 'RU000A1038V6',
  side: 'SELL',
  quantity: 3,
  status: 'ERROR',
  reason: 'Продажа без входящего остатка',
  asset_id: null,
  asset_resolution: 'UNRESOLVED',
};

const CHAIN_OK: BrokerChainRow = {
  isin: 'RU0009029540',
  code: 'SBER',
  name: 'Сбербанк',
  opening_db: 0,
  opening_report: 0,
  credited: 10,
  debited: 0,
  deals_net: 10,
  non_deal_net: 0,
  computed_closing: 10,
  report_closing: 10,
  status: 'OK',
  severity: null,
  reason: 'Остатки сходятся',
};

const CHAIN_MISMATCH: BrokerChainRow = {
  ...CHAIN_OK,
  isin: 'RU0007661625',
  code: 'GAZP',
  name: 'Газпром',
  opening_report: 5,
  computed_closing: 0,
  report_closing: 5,
  status: 'MISMATCH',
  severity: 'error',
  reason: 'Остатки не сходятся',
};

function preview(overrides: Partial<BrokerImportPreview> = {}): BrokerImportPreview {
  return {
    broker: 'Т-Банк',
    broker_key: 'tbank',
    broker_raw: null,
    period: {
      date_from: '2025-01-01',
      date_to: '2025-12-31',
      report_date: '2026-01-10',
    },
    counts: {
      deals_total: 3,
      deals_importable: 1,
      deals_import: 1,
      deals_duplicate: 0,
      deals_skipped: 1,
      deals_error: 1,
      assets_total: 3,
      issues_error: 1,
      issues_warning: 1,
      parse_issues_error: 0,
      adjustments_total: 0,
      adjustments_in: 0,
      adjustments_out: 0,
      adjustments_skipped: 0,
      adjustments_duplicate: 0,
      adjustments_error: 0,
    },
    deals: [IMPORT_DEAL, SKIPPED_DEAL, ERROR_DEAL],
    assets: [
      {
        code: 'SBER',
        name: 'Сбербанк',
        isin: 'RU0009029540',
        board: 'TQBR',
        status: 'EXISTING',
        deal_count: 1,
        asset_id: 1,
        final_quantity: 10,
        closed: false,
      },
      {
        code: 'ENPG',
        name: 'ЭН+ ГРУП',
        isin: 'RU000A1038V6',
        board: 'TQBR',
        status: 'UNRESOLVED',
        deal_count: 1,
        asset_id: null,
        final_quantity: null,
        closed: false,
      },
      {
        code: 'DELIST',
        name: 'Делистингованная бумага',
        isin: 'RU000DELIST0',
        board: 'TQBR',
        status: 'WILL_CREATE',
        deal_count: 1,
        asset_id: null,
        final_quantity: 0,
        closed: true,
      },
    ],
    adjustments: [],
    chain: [CHAIN_OK, CHAIN_MISMATCH],
    issues: [
      {
        severity: 'warning',
        code: 'UNEXECUTED_DEALS',
        section: '1.2',
        row_number: null,
        message: 'Неисполненные сделки пропущены',
        details: {},
      },
      {
        severity: 'error',
        code: 'CHAIN_MISMATCH',
        section: '3.1',
        row_number: 20,
        message: 'Остатки не сходятся',
        details: {},
      },
    ],
    chain_ok: false,
    can_commit: false,
    requires_confirmation: true,
    sha256: 'a'.repeat(64),
    ...overrides,
  };
}

const RESOLVED_PREVIEW = preview({
  assets: [
    {
      code: 'SBER',
      name: 'Сбербанк',
      isin: 'RU0009029540',
      board: 'TQBR',
      status: 'EXISTING',
      deal_count: 1,
      asset_id: 1,
      final_quantity: 10,
      closed: false,
    },
    {
      code: 'ENPG',
      name: 'ЭН+ ГРУП',
      isin: 'RU000A1038V6',
      board: 'TQBR',
      status: 'ALIAS',
      deal_count: 1,
      asset_id: 5,
      final_quantity: 5,
      closed: false,
    },
  ],
});

const CLEAN_PREVIEW = preview({
  counts: {
    deals_total: 1,
    deals_importable: 1,
    deals_import: 1,
    deals_duplicate: 0,
    deals_skipped: 0,
    deals_error: 0,
    assets_total: 1,
    issues_error: 0,
    issues_warning: 0,
    parse_issues_error: 0,
    adjustments_total: 0,
    adjustments_in: 0,
    adjustments_out: 0,
    adjustments_skipped: 0,
    adjustments_duplicate: 0,
    adjustments_error: 0,
  },
  deals: [IMPORT_DEAL],
  assets: [RESOLVED_PREVIEW.assets[0]],
  chain: [CHAIN_OK],
  issues: [],
  chain_ok: true,
  can_commit: true,
  requires_confirmation: false,
});

const ISSUE_ERROR_PREVIEW = preview({
  counts: {
    deals_total: 1,
    deals_importable: 1,
    deals_import: 1,
    deals_duplicate: 0,
    deals_skipped: 0,
    deals_error: 0,
    assets_total: 1,
    issues_error: 2,
    issues_warning: 0,
    parse_issues_error: 2,
    adjustments_total: 0,
    adjustments_in: 0,
    adjustments_out: 0,
    adjustments_skipped: 0,
    adjustments_duplicate: 0,
    adjustments_error: 0,
  },
  deals: [IMPORT_DEAL],
  assets: [RESOLVED_PREVIEW.assets[0]],
  chain: [CHAIN_OK],
  issues: [
    {
      severity: 'error',
      code: 'ROW_INVALID',
      section: '1.1',
      row_number: 21,
      message: 'Не удалось разобрать строку сделки',
      details: {},
    },
  ],
  chain_ok: true,
  can_commit: false,
  requires_confirmation: false,
});

const CHAIN_ONLY_PREVIEW = preview({
  counts: {
    deals_total: 1,
    deals_importable: 1,
    deals_import: 1,
    deals_duplicate: 0,
    deals_skipped: 0,
    deals_error: 0,
    assets_total: 1,
    issues_error: 1,
    issues_warning: 0,
    parse_issues_error: 0,
    adjustments_total: 0,
    adjustments_in: 0,
    adjustments_out: 0,
    adjustments_skipped: 0,
    adjustments_duplicate: 0,
    adjustments_error: 0,
  },
  deals: [IMPORT_DEAL],
  assets: [RESOLVED_PREVIEW.assets[0]],
  chain: [CHAIN_MISMATCH],
  issues: [
    {
      severity: 'error',
      code: 'CHAIN_MISMATCH',
      section: '3.1',
      row_number: 20,
      message: 'Остатки не сходятся',
      details: {},
    },
  ],
  chain_ok: false,
  can_commit: false,
  requires_confirmation: false,
});

const OVERSOLD_PREVIEW = preview({
  counts: {
    deals_total: 1,
    deals_importable: 1,
    deals_import: 1,
    deals_duplicate: 0,
    deals_skipped: 0,
    deals_error: 0,
    assets_total: 1,
    issues_error: 0,
    issues_warning: 0,
    parse_issues_error: 0,
    adjustments_total: 0,
    adjustments_in: 0,
    adjustments_out: 0,
    adjustments_skipped: 0,
    adjustments_duplicate: 0,
    adjustments_error: 0,
  },
  deals: [IMPORT_DEAL],
  assets: RESOLVED_PREVIEW.assets,
  chain: [
    {
      ...CHAIN_OK,
      computed_closing: -3,
      report_closing: 0,
      status: 'OVERSOLD',
      severity: 'error',
      reason: 'Продажа уводит позицию в минус',
    },
  ],
  issues: [],
  chain_ok: false,
  can_commit: false,
  requires_confirmation: true,
});

const ADJUSTMENT_IN: BrokerAdjustment = {
  isin: 'RU000A0JX0J2',
  code: 'SU26238RMFS4',
  name: 'ОФЗ 26238',
  direction: 'IN',
  quantity: 2,
  reason: 'Зачислено 2, списано 0, сделки 0',
  asset_resolution: 'EXISTING',
  asset_id: 2,
  status: 'PLANNED',
  note: null,
};

const ADJUSTMENT_OUT: BrokerAdjustment = {
  ...ADJUSTMENT_IN,
  isin: 'RU0009029540',
  code: 'SBER',
  name: 'Сбербанк',
  direction: 'OUT',
  quantity: 3,
  reason: 'Списано 3, зачислено 0, сделки 0',
  asset_id: 1,
};

const ADJUSTMENT_ONLY_PREVIEW = preview({
  counts: {
    deals_total: 0,
    deals_importable: 0,
    deals_import: 0,
    deals_duplicate: 0,
    deals_skipped: 0,
    deals_error: 0,
    assets_total: 1,
    issues_error: 0,
    issues_warning: 0,
    parse_issues_error: 0,
    adjustments_total: 2,
    adjustments_in: 1,
    adjustments_out: 1,
    adjustments_skipped: 0,
    adjustments_duplicate: 0,
    adjustments_error: 0,
  },
  deals: [],
  assets: [RESOLVED_PREVIEW.assets[0]],
  adjustments: [ADJUSTMENT_IN, ADJUSTMENT_OUT],
  chain: [CHAIN_OK],
  issues: [],
  chain_ok: true,
  can_commit: true,
  requires_confirmation: false,
});

const ADJUSTMENT_ERROR_PREVIEW = preview({
  counts: {
    deals_total: 1,
    deals_importable: 1,
    deals_import: 1,
    deals_duplicate: 0,
    deals_skipped: 0,
    deals_error: 0,
    assets_total: 1,
    issues_error: 1,
    issues_warning: 0,
    parse_issues_error: 0,
    adjustments_total: 1,
    adjustments_in: 0,
    adjustments_out: 1,
    adjustments_skipped: 0,
    adjustments_duplicate: 0,
    adjustments_error: 1,
  },
  deals: [IMPORT_DEAL],
  assets: [RESOLVED_PREVIEW.assets[0]],
  adjustments: [
    {
      ...ADJUSTMENT_OUT,
      asset_resolution: 'UNRESOLVED',
      asset_id: null,
      status: 'UNRESOLVED',
    },
  ],
  chain: [CHAIN_OK],
  issues: [],
  chain_ok: true,
  can_commit: false,
  requires_confirmation: false,
});

const DUPLICATE_WITH_ADJUSTMENT_PREVIEW = preview({
  counts: {
    deals_total: 2,
    deals_importable: 0,
    deals_import: 0,
    deals_duplicate: 2,
    deals_skipped: 0,
    deals_error: 0,
    assets_total: 1,
    issues_error: 0,
    issues_warning: 0,
    parse_issues_error: 0,
    adjustments_total: 1,
    adjustments_in: 1,
    adjustments_out: 0,
    adjustments_skipped: 0,
    adjustments_duplicate: 0,
    adjustments_error: 0,
  },
  deals: [
    { ...IMPORT_DEAL, status: 'DUPLICATE' },
    { ...IMPORT_DEAL, row_number: 11, trade_number: '1002', status: 'DUPLICATE' },
  ],
  assets: [RESOLVED_PREVIEW.assets[0]],
  adjustments: [ADJUSTMENT_IN],
  chain: [CHAIN_OK],
  issues: [],
  chain_ok: true,
  can_commit: true,
  requires_confirmation: true,
});

const RESULT: BrokerImportResult = {
  imported_deals: 10,
  skipped_deals: 1,
  duplicate_deals: 2,
  adjustments_created: 2,
  adjustments_skipped: 1,
  created_assets: 1,
  aliases_saved: 3,
  first_trade_date: '2025-03-01',
  quotes_refresh_required: true,
  warnings: ['Неисполненные сделки пропущены'],
  chain_ok: false,
  requires_confirmation: true,
};

const ADJUSTMENT_RESULT: BrokerImportResult = {
  ...RESULT,
  imported_deals: 0,
  skipped_deals: 0,
  duplicate_deals: 2,
  adjustments_created: 2,
  adjustments_skipped: 1,
  created_assets: 0,
  first_trade_date: '2025-01-01',
  chain_ok: true,
  requires_confirmation: false,
};

function setFileObject(fixture: ComponentFixture<ImportPage>, file: File): File {
  const input = fixture.nativeElement.querySelector(
    '#broker-report-file',
  ) as HTMLInputElement;

  Object.defineProperty(input, 'files', { value: [file], configurable: true });
  input.dispatchEvent(new Event('change'));
  fixture.detectChanges();

  return file;
}

function setFile(fixture: ComponentFixture<ImportPage>, name = 'broker-report.xlsx'): File {
  return setFileObject(
    fixture,
    new File(['xlsx-bytes'], name, {
      type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    }),
  );
}

function text(fixture: ComponentFixture<ImportPage>): string {
  return (fixture.nativeElement as HTMLElement).textContent ?? '';
}

describe('ImportPage', () => {
  let brokerImport: jasmine.SpyObj<BrokerImportService>;
  let assets: jasmine.SpyObj<AssetsService>;
  let quotes: jasmine.SpyObj<QuotesService>;
  let notifications: jasmine.SpyObj<NotificationService>;

  beforeEach(async () => {
    brokerImport = jasmine.createSpyObj<BrokerImportService>('BrokerImportService', [
      'preview',
      'commit',
    ]);
    brokerImport.preview.and.returnValue(of(preview()));
    brokerImport.commit.and.returnValue(of(RESULT));

    assets = jasmine.createSpyObj<AssetsService>('AssetsService', ['list']);
    assets.list.and.returnValue(of({ items: ASSETS }));

    quotes = jasmine.createSpyObj<QuotesService>('QuotesService', ['refreshAll']);
    quotes.refreshAll.and.returnValue(
      of({ updated: 3, failed: 0, last_refresh_at: '2026-01-10T10:00:00', errors: [] }),
    );

    notifications = jasmine.createSpyObj<NotificationService>('NotificationService', [
      'success',
      'info',
      'warn',
      'error',
    ]);

    await TestBed.configureTestingModule({
      imports: [ImportPage],
      providers: [
        provideRouter([]),
        provideNoopAnimations(),
        providePrimeNG({ theme: { preset: Aura, options: { darkModeSelector: false } } }),
        { provide: BrokerImportService, useValue: brokerImport },
        { provide: AssetsService, useValue: assets },
        { provide: QuotesService, useValue: quotes },
        { provide: NotificationService, useValue: notifications },
      ],
    }).compileComponents();
  });

  function create(): ComponentFixture<ImportPage> {
    const fixture = TestBed.createComponent(ImportPage);
    fixture.detectChanges();
    return fixture;
  }

  async function withPreview(data: BrokerImportPreview = preview()) {
    brokerImport.preview.and.returnValue(of(data));
    const fixture = create();
    setFile(fixture);
    fixture.componentInstance.previewReport();
    fixture.detectChanges();
    return fixture;
  }

  it('starts with the upload form, loads local assets and has no preview', () => {
    const fixture = create();
    const element = fixture.nativeElement as HTMLElement;

    expect(assets.list).toHaveBeenCalled();
    expect(element.querySelector('#broker-report-file')).toBeTruthy();
    expect(element.querySelector('app-stat-card')).toBeNull();
    expect(element.querySelector('p-table')).toBeNull();
    expect(text(fixture)).toContain('Файл ещё не выбран');
  });

  it('accepts only .xlsx and remembers the chosen file', () => {
    const fixture = create();

    setFile(fixture, 'report.txt');
    expect(fixture.componentInstance.selectedFile()).toBeNull();
    expect(notifications.error).toHaveBeenCalled();

    const file = setFile(fixture, 'report.xlsx');
    expect(fixture.componentInstance.selectedFile()).toBe(file);
    expect(text(fixture)).toContain('report.xlsx');
  });

  it('previews the report and renders counters, broker and deal rows', () => {
    const fixture = create();
    const file = setFile(fixture);
    const component = fixture.componentInstance;

    component.previewReport();
    fixture.detectChanges();

    expect(brokerImport.preview).toHaveBeenCalledWith(file, {});
    expect(component.preview()).not.toBeNull();
    expect(text(fixture)).toContain('Т-Банк');
    expect(text(fixture)).toContain('Предпросмотр импорта');
    expect(text(fixture)).toContain('К импорту');
    expect(text(fixture)).toContain('SBER');
    expect(text(fixture)).toContain('Сбербанк');
    expect(text(fixture)).toContain('Пропущена');
    expect(text(fixture)).toContain('Ошибка');
    expect(text(fixture)).not.toContain('Всего корректировок');
    expect(fixture.nativeElement.querySelectorAll('p-table tbody tr').length).toBe(3);
  });

  it('renders adjustment counters and the adjustments tab', () => {
    return withPreview(ADJUSTMENT_ONLY_PREVIEW).then((fixture) => {
      const component = fixture.componentInstance;
      const element = fixture.nativeElement as HTMLElement;
      const content = text(fixture);
      const cardText = (label: string): string =>
        Array.from(element.querySelectorAll('app-stat-card'))
          .map((card) => (card.textContent ?? '').replace(/[\u00a0\u202f]/g, ' '))
          .find((value) => value.includes(label)) ?? '';

      expect(content).toContain('Всего корректировок');
      expect(content).toContain('Зачисления');
      expect(content).toContain('Списания');
      expect(content).toContain('Корректировка меняет только количество');
      expect(content).not.toContain('Не будут записаны');
      expect(cardText('Всего корректировок')).toContain('2');
      expect(cardText('Зачисления')).toContain('1');
      expect(cardText('Списания')).toContain('1');
      expect(cardText('Дубли')).toContain('0');

      component.onTabChange('adjustments');
      fixture.detectChanges();

      const adjusted = text(fixture);
      expect(adjusted).toContain('Корректировки по остаткам 3.1');
      expect(adjusted).toContain('ОФЗ 26238');
      expect(adjusted).toContain('Сбербанк');
      expect(adjusted).toContain('Корректировка +');
      expect(adjusted).toContain('Корректировка −');
      expect(adjusted).toContain('К импорту');
      expect(fixture.nativeElement.querySelectorAll('p-table tbody tr').length).toBe(2);
    });
  });

  it('commits an adjustment-only report without mismatch confirmation', () => {
    return withPreview(ADJUSTMENT_ONLY_PREVIEW).then((fixture) => {
      const component = fixture.componentInstance;
      brokerImport.commit.and.returnValue(of(ADJUSTMENT_RESULT));

      expect(component.plannedAdjustments().length).toBe(2);
      expect(component.requiresSkips()).toBeFalse();
      expect(component.requiresMismatchAck()).toBeFalse();
      expect(component.canCommit()).toBeTrue();
      expect(text(fixture)).toContain('Будет создано корректировок: 2');
      expect(text(fixture)).toContain('Импортировать изменения');

      component.commit();
      fixture.detectChanges();

      expect(brokerImport.commit).toHaveBeenCalledWith(jasmine.any(File), {
        assetMap: {},
        allowSkips: false,
        acceptMismatches: false,
        expectedSha256: 'a'.repeat(64),
      });
      expect(notifications.success).toHaveBeenCalledWith(
        'Создано корректировок: 2.',
        'Импорт завершён',
      );

      const content = text(fixture);
      const cardText = (label: string): string =>
        Array.from((fixture.nativeElement as HTMLElement).querySelectorAll('app-stat-card'))
          .map((card) => (card.textContent ?? '').replace(/[\u00a0\u202f]/g, ' '))
          .find((value) => value.includes(label)) ?? '';

      expect(content).toContain('Корректировки записаны в портфель');
      expect(cardText('Создано корректировок')).toContain('2');
      expect(cardText('Корректировки пропущены')).toContain('1');
    });
  });

  it('requires mismatch confirmation for duplicates with a planned adjustment', () => {
    return withPreview(DUPLICATE_WITH_ADJUSTMENT_PREVIEW).then((fixture) => {
      const component = fixture.componentInstance;

      expect(component.duplicatesOnly()).toBeFalse();
      expect(component.requiresMismatchAck()).toBeTrue();
      expect(component.canCommit()).toBeFalse();
      expect(text(fixture)).toContain('Импортировать несмотря на расхождения');

      component.acceptMismatches.set(true);
      expect(component.canCommit()).toBeTrue();

      component.commit();
      fixture.detectChanges();

      expect(brokerImport.commit).toHaveBeenCalledWith(jasmine.any(File), {
        assetMap: {},
        allowSkips: false,
        acceptMismatches: true,
        expectedSha256: 'a'.repeat(64),
      });
    });
  });

  it('requires skips but not mismatch acknowledgement for an unresolved adjustment', () => {
    return withPreview(ADJUSTMENT_ERROR_PREVIEW).then((fixture) => {
      const component = fixture.componentInstance;

      expect(component.requiresSkips()).toBeTrue();
      expect(component.requiresMismatchAck()).toBeFalse();
      expect(component.canCommit()).toBeFalse();

      component.allowSkips.set(true);
      expect(component.canCommit()).toBeTrue();
    });
  });

  it('marks a closed or delisted asset with zero final quantity', () => {
    return withPreview().then((fixture) => {
      const component = fixture.componentInstance;
      component.onTabChange('assets');
      fixture.detectChanges();

      const content = text(fixture);
      expect(content).toContain('DELIST');
      expect(content).toContain('Закрытая/делистингованная');
      expect(content).toContain('Финальный остаток 0 — может быть пропущена');
      expect(fixture.nativeElement.querySelector('.import__sub')).not.toBeNull();
    });
  });

  it('switches between deals, skipped, chain, assets and issues tabs', () => {
    return withPreview().then((fixture) => {
      const component = fixture.componentInstance;

      component.onTabChange('skipped');
      fixture.detectChanges();
      expect(text(fixture)).toContain('Пропущенные и проблемные сделки');
      expect(text(fixture)).toContain('Площадка TQTF не поддерживается');

      component.onTabChange('chain');
      fixture.detectChanges();
      expect(text(fixture)).toContain('Сверка остатков по ISIN');
      expect(text(fixture)).toContain('Расхождение');
      expect(text(fixture)).toContain('Остатки не сходятся');

      component.onTabChange('assets');
      fixture.detectChanges();
      expect(text(fixture)).toContain('Активы отчёта');
      expect(text(fixture)).toContain('Не сопоставлен');

      component.onTabChange('issues');
      fixture.detectChanges();
      expect(text(fixture)).toContain('Проблемы отчёта');
      expect(text(fixture)).toContain('UNEXECUTED_DEALS');
      expect(text(fixture)).toContain('CHAIN_MISMATCH');
    });
  });

  it('maps an unresolved code and repeats preview with the asset map', () => {
    return (async () => {
      brokerImport.preview.and.returnValues(of(preview()), of(RESOLVED_PREVIEW));
      const fixture = create();
      setFile(fixture);
      const component = fixture.componentInstance;

      component.previewReport();
      fixture.detectChanges();
      component.onTabChange('assets');
      fixture.detectChanges();

      expect(component.unresolvedAssets().length).toBe(1);
      component.onMappingChange('ENPG', 5);
      expect(component.hasPendingMapping()).toBeTrue();

      component.applyMapping();
      fixture.detectChanges();

      expect(brokerImport.preview.calls.count()).toBe(2);
      expect(brokerImport.preview.calls.mostRecent().args[1]).toEqual({ ENPG: 5 });
      expect(component.preview()?.assets[1].status).toBe('ALIAS');
      expect(component.unresolvedAssets().length).toBe(0);
      expect(component.appliedMappingText()).toContain('ENPG → GAZP');

      setFile(fixture, 'next-report.xlsx');

      expect(component.assetMap()).toEqual({});
      expect(component.appliedMappings()).toBe(0);
      expect(component.preview()).toBeNull();
    })();
  });

  it('enables commit only after the required flags and sends sha256', () => {
    return withPreview(RESOLVED_PREVIEW).then((fixture) => {
      const component = fixture.componentInstance;
      const file = component.selectedFile() as File;

      expect(component.requiresSkips()).toBeTrue();
      expect(component.requiresMismatchAck()).toBeTrue();
      expect(component.canCommit()).toBeFalse();

      component.allowSkips.set(true);
      expect(component.canCommit()).toBeFalse();

      component.acceptMismatches.set(true);
      expect(component.canCommit()).toBeTrue();

      component.commit();
      fixture.detectChanges();

      expect(brokerImport.commit).toHaveBeenCalledWith(file, {
        assetMap: {},
        allowSkips: true,
        acceptMismatches: true,
        expectedSha256: 'a'.repeat(64),
      });
      expect(component.result()).toEqual(RESULT);
      expect(text(fixture)).toContain('Импорт завершён');
      expect(text(fixture)).toContain('Обновить котировки');
      expect(text(fixture)).toContain('Импортировано сделок');
    });
  });

  it('requires both flags for an oversold sale', () => {
    return withPreview(OVERSOLD_PREVIEW).then((fixture) => {
      const component = fixture.componentInstance;

      expect(component.oversold()).toBeTrue();
      expect(component.requiresSkips()).toBeTrue();
      expect(component.canCommit()).toBeFalse();

      component.allowSkips.set(true);
      expect(component.canCommit()).toBeFalse();
      component.allowSkips.set(false);
      component.acceptMismatches.set(true);
      expect(component.canCommit()).toBeFalse();

      component.allowSkips.set(true);
      expect(component.canCommit()).toBeTrue();
    });
  });

  it('blocks commit and requires the skip flag for parse errors', () => {
    return withPreview(ISSUE_ERROR_PREVIEW).then((fixture) => {
      const component = fixture.componentInstance;

      expect(component.parseIssuesError()).toBe(2);
      expect(component.requiresSkips()).toBeTrue();
      expect(component.requiresMismatchAck()).toBeFalse();
      expect(component.canCommit()).toBeFalse();
      expect(text(fixture)).toContain('ошибок разбора');
      expect(text(fixture)).toContain('В отчёте есть ошибки разбора');

      component.allowSkips.set(true);
      expect(component.canCommit()).toBeTrue();

      component.commit();
      fixture.detectChanges();

      expect(brokerImport.commit).toHaveBeenCalledWith(jasmine.any(File), {
        assetMap: {},
        allowSkips: true,
        acceptMismatches: false,
        expectedSha256: 'a'.repeat(64),
      });
    });
  });

  it('requires only mismatch acknowledgement for a chain-only MISMATCH', () => {
    return withPreview(CHAIN_ONLY_PREVIEW).then((fixture) => {
      const component = fixture.componentInstance;

      expect(component.parseIssuesError()).toBe(0);
      expect(component.requiresSkips()).toBeFalse();
      expect(component.requiresMismatchAck()).toBeTrue();
      expect(component.canCommit()).toBeFalse();

      component.allowSkips.set(true);
      expect(component.canCommit()).toBeFalse();
      component.allowSkips.set(false);
      component.acceptMismatches.set(true);
      expect(component.canCommit()).toBeTrue();

      component.commit();
      fixture.detectChanges();

      expect(brokerImport.commit).toHaveBeenCalledWith(jasmine.any(File), {
        assetMap: {},
        allowSkips: false,
        acceptMismatches: true,
        expectedSha256: 'a'.repeat(64),
      });
    });
  });

  it('offers the skip flag after a MOEX 502 and retries the commit', () => {
    return withPreview(CLEAN_PREVIEW).then((fixture) => {
      const component = fixture.componentInstance;
      brokerImport.commit.and.returnValues(
        throwError(
          () =>
            new ApiError(502, 'IMPORT_ASSET_UNRESOLVED', 'MOEX недоступен для кода NEW', {}),
        ),
        of(RESULT),
      );

      expect(text(fixture)).toContain('Пропускать проблемные сделки, корректировки и активы');

      component.commit();
      fixture.detectChanges();

      expect(text(fixture)).toContain(
        'Включите «Пропускать проблемные сделки, корректировки и активы»',
      );
      expect(component.canCommit()).toBeTrue();

      component.allowSkips.set(true);
      component.commit();
      fixture.detectChanges();

      expect(brokerImport.commit.calls.count()).toBe(2);
      expect(brokerImport.commit.calls.mostRecent().args[1]?.allowSkips).toBeTrue();
      expect(component.result()).toEqual(RESULT);
    });
  });

  it('keeps tab aria references resolvable', () => {
    return withPreview(CLEAN_PREVIEW).then((fixture) => {
      const root = fixture.nativeElement as HTMLElement;
      const nodes = Array.from(
        root.querySelectorAll<HTMLElement>('[aria-controls], [aria-labelledby]'),
      );
      let checked = 0;

      for (const node of nodes) {
        for (const attribute of ['aria-controls', 'aria-labelledby']) {
          const value = node.getAttribute(attribute);
          if (!value) {
            continue;
          }

          for (const id of value.split(/\s+/)) {
            checked += 1;
            expect(root.querySelector(`#${CSS.escape(id)}`))
              .withContext(`${attribute}="${id}"`)
              .not.toBeNull();
          }
        }
      }

      expect(checked).toBeGreaterThan(0);
      expect(root.querySelectorAll('p-tab').length).toBe(6);
    });
  });

  it('ignores a stale commit response after another file is selected', () => {
    const pending = new Subject<BrokerImportResult>();
    brokerImport.preview.and.returnValue(of(CLEAN_PREVIEW));
    brokerImport.commit.and.returnValue(pending.asObservable());

    const fixture = create();
    setFile(fixture);
    const component = fixture.componentInstance;
    component.previewReport();
    fixture.detectChanges();

    component.commit();
    fixture.detectChanges();

    const input = fixture.nativeElement.querySelector(
      '#broker-report-file',
    ) as HTMLInputElement;
    expect(input.disabled).toBeTrue();

    const nextFile = setFile(fixture, 'next-report.xlsx');
    expect(component.selectedFile()).toBe(nextFile);

    pending.next(RESULT);
    pending.complete();
    fixture.detectChanges();

    expect(component.result()).toBeNull();
    expect(notifications.success).not.toHaveBeenCalled();
  });

  it('rejects a report over 20 MB before preview', () => {
    const fixture = create();
    const file = new File(['xlsx-bytes'], 'big.xlsx', {
      type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    });
    Object.defineProperty(file, 'size', { value: 20 * 1024 * 1024 + 1 });

    setFileObject(fixture, file);

    expect(fixture.componentInstance.selectedFile()).toBeNull();
    expect(brokerImport.preview).not.toHaveBeenCalled();
    expect(notifications.error).toHaveBeenCalled();
    expect(text(fixture)).toContain('Файл ещё не выбран');
  });

  it('shows a clear title for a 413 commit error', () => {
    return withPreview(CLEAN_PREVIEW).then((fixture) => {
      brokerImport.commit.and.returnValue(
        throwError(
          () =>
            new ApiError(413, 'IMPORT_FILE_TOO_LARGE', 'Файл отчёта больше 20 МБ', {}),
        ),
      );

      fixture.componentInstance.commit();
      fixture.detectChanges();

      expect(notifications.error).toHaveBeenCalledWith(
        jasmine.any(ApiError),
        'Файл слишком большой',
      );
      expect(text(fixture)).toContain('Файл отчёта больше 20 МБ');
    });
  });

  it('shows a 422 parse error from preview and keeps the selected file', () => {
    const fixture = create();
    const file = setFile(fixture);
    brokerImport.preview.and.returnValue(
      throwError(
        () =>
          new ApiError(422, 'ROW_INVALID', 'Не удалось разобрать строку отчёта', {
            row: 12,
          }),
      ),
    );

    fixture.componentInstance.previewReport();
    fixture.detectChanges();

    expect(fixture.componentInstance.selectedFile()).toBe(file);
    expect(fixture.nativeElement.querySelector('app-error-state')).toBeTruthy();
    expect(text(fixture)).toContain('Не удалось разобрать строку отчёта');
  });

  it('retries loading local assets for manual mapping', () => {
    assets.list.and.returnValues(
      throwError(() => new ApiError(0, 'NETWORK_ERROR', 'Нет связи с сервером')),
      of({ items: ASSETS }),
    );
    brokerImport.preview.and.returnValue(of(preview()));

    const fixture = create();
    setFile(fixture);
    const component = fixture.componentInstance;
    component.previewReport();
    component.onTabChange('assets');
    fixture.detectChanges();

    expect(component.assetsError()).toBeTrue();
    expect(text(fixture)).toContain('Не удалось загрузить локальные активы');

    component.loadAssets();
    fixture.detectChanges();

    expect(component.assetsError()).toBeFalse();
    expect(component.assets().length).toBe(2);
  });

  it('refreshes preview after a 409 conflict', async () => {
    brokerImport.preview.and.returnValue(of(CLEAN_PREVIEW));
    brokerImport.commit.and.returnValue(
      throwError(
        () =>
          new ApiError(409, 'IMPORT_CONFLICT', 'Файл отчёта изменился после предпросмотра', {}),
      ),
    );

    const fixture = create();
    setFile(fixture);
    const component = fixture.componentInstance;
    component.previewReport();
    fixture.detectChanges();
    const previewCalls = brokerImport.preview.calls.count();

    component.commit();
    fixture.detectChanges();

    await new Promise((resolve) => setTimeout(resolve, 0));
    fixture.detectChanges();

    expect(brokerImport.preview.calls.count()).toBe(previewCalls + 1);
    expect(component.commitError()?.status).toBe(409);
    expect(text(fixture)).toContain('Файл отчёта изменился после предпросмотра');
  });

  it('does not require flags for a report made only of duplicates', () => {
    const duplicatesOnly = preview({
      counts: {
        deals_total: 2,
        deals_importable: 0,
        deals_import: 0,
        deals_duplicate: 2,
        deals_skipped: 0,
        deals_error: 0,
        assets_total: 1,
        issues_error: 0,
        issues_warning: 0,
        parse_issues_error: 0,
        adjustments_total: 0,
        adjustments_in: 0,
        adjustments_out: 0,
        adjustments_skipped: 0,
        adjustments_duplicate: 0,
        adjustments_error: 0,
      },
      deals: [{ ...IMPORT_DEAL, status: 'DUPLICATE' }],
      assets: [RESOLVED_PREVIEW.assets[0]],
      chain: [CHAIN_MISMATCH],
      issues: [],
      chain_ok: false,
      can_commit: false,
      requires_confirmation: true,
    });

    return withPreview(duplicatesOnly).then((fixture) => {
      const component = fixture.componentInstance;

      expect(component.duplicatesOnly()).toBeTrue();
      expect(component.requiresSkips()).toBeFalse();
      expect(component.requiresMismatchAck()).toBeFalse();
      expect(component.canCommit()).toBeTrue();
    });
  });

  it('keeps the file when the commit fails and shows the API error', () => {
    return withPreview(RESOLVED_PREVIEW).then((fixture) => {
      const component = fixture.componentInstance;
      const file = component.selectedFile() as File;
      brokerImport.commit.and.returnValue(
        throwError(
          () =>
            new ApiError(409, 'IMPORT_CHAIN_MISMATCH', 'Остатки не сходятся с базой', {
              chain: [],
            }),
        ),
      );

      component.allowSkips.set(true);
      component.acceptMismatches.set(true);
      component.commit();
      fixture.detectChanges();

      expect(component.selectedFile()).toBe(file);
      expect(text(fixture)).toContain('Остатки не сходятся с базой');
      expect(notifications.error).toHaveBeenCalled();
      expect(component.result()).toBeNull();
    });
  });

  it('keeps the file and offers a retry when preview fails', () => {
    const fixture = create();
    const file = setFile(fixture);
    brokerImport.preview.and.returnValue(
      throwError(
        () =>
          new ApiError(400, 'IMPORT_FILE_INVALID', 'Не удалось прочитать файл отчёта', {}),
      ),
    );

    fixture.componentInstance.previewReport();
    fixture.detectChanges();

    expect(fixture.componentInstance.selectedFile()).toBe(file);
    expect(fixture.nativeElement.querySelector('app-error-state')).toBeTruthy();
    expect(text(fixture)).toContain('Не удалось прочитать файл отчёта');
  });

  it('renders an empty preview and keeps commit disabled', () => {
    return withPreview(
      preview({
        counts: {
          deals_total: 0,
          deals_importable: 0,
          deals_import: 0,
          deals_duplicate: 0,
          deals_skipped: 0,
          deals_error: 0,
          assets_total: 0,
          issues_error: 0,
          issues_warning: 0,
          parse_issues_error: 0,
          adjustments_total: 0,
          adjustments_in: 0,
          adjustments_out: 0,
          adjustments_skipped: 0,
          adjustments_duplicate: 0,
          adjustments_error: 0,
        },
        deals: [],
        assets: [],
        chain: [],
        issues: [],
        chain_ok: true,
        can_commit: false,
        requires_confirmation: false,
      }),
    ).then((fixture) => {
      const component = fixture.componentInstance;

      expect(component.canCommit()).toBeFalse();
      expect(text(fixture)).toContain('Сделок в отчёте нет');
      expect(text(fixture)).toContain('В отчёте нет сделок или корректировок для импорта');
    });
  });

  it('refreshes quotes from the result panel', () => {
    return withPreview(RESOLVED_PREVIEW).then((fixture) => {
      const component = fixture.componentInstance;
      component.allowSkips.set(true);
      component.acceptMismatches.set(true);
      component.commit();
      fixture.detectChanges();

      component.refreshQuotes();
      fixture.detectChanges();

      expect(quotes.refreshAll).toHaveBeenCalled();
      expect(notifications.success).toHaveBeenCalledWith('Котировки обновлены: 3.');
      expect(text(fixture)).toContain('обновлено 3');
    });
  });

  it('formats file sizes for the selected report', () => {
    expect(importFileSize(512)).toBe('512 Б');
    expect(importFileSize(2048)).toBe('2 КБ');
    expect(importFileSize(2 * 1024 * 1024)).toBe('2 МБ');
    expect(importFileSize(-1)).toBe('—');
  });
});
