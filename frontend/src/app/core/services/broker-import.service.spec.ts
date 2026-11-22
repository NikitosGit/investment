import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { BrokerImportService } from './broker-import.service';

describe('BrokerImportService', () => {
  let service: BrokerImportService;
  let http: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), BrokerImportService],
    });

    service = TestBed.inject(BrokerImportService);
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => http.verify());

  function file(): File {
    return new File(['xlsx-bytes'], 'broker-report.xlsx', {
      type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    });
  }

  function bodyOf(request: ReturnType<HttpTestingController['expectOne']>): FormData {
    expect(request.request.body instanceof FormData).toBeTrue();
    return request.request.body as FormData;
  }

  it('sends the file and the asset map to preview', () => {
    const report = file();
    service.preview(report, { SBER: 1, OLD: 2 }).subscribe();

    const request = http.expectOne('/api/imports/broker/preview');
    expect(request.request.method).toBe('POST');
    expect(request.request.headers.has('Content-Type')).toBeFalse();

    const body = bodyOf(request);
    expect(body.get('file')).toBe(report);
    expect(body.get('asset_map')).toBe('{"SBER":1,"OLD":2}');
    request.flush({});
  });

  it('omits asset_map when the map is absent or empty', () => {
    const report = file();
    service.preview(report).subscribe();
    service.preview(report, {}).subscribe();

    const requests = http.match('/api/imports/broker/preview');
    expect(requests.length).toBe(2);

    for (const request of requests) {
      const body = bodyOf(request);
      expect(body.has('asset_map')).toBeFalse();
      request.flush({});
    }
  });

  it('sends commit flags, asset map and expected hash', () => {
    const report = file();
    service
      .commit(report, {
        assetMap: { OLD: 7 },
        allowSkips: true,
        acceptMismatches: true,
        expectedSha256: 'abc123',
      })
      .subscribe();

    const request = http.expectOne('/api/imports/broker/commit');
    expect(request.request.method).toBe('POST');
    expect(request.request.headers.has('Content-Type')).toBeFalse();

    const body = bodyOf(request);
    expect(body.get('file')).toBe(report);
    expect(body.get('asset_map')).toBe('{"OLD":7}');
    expect(body.get('allow_skips')).toBe('true');
    expect(body.get('accept_mismatches')).toBe('true');
    expect(body.get('expected_sha256')).toBe('abc123');
    request.flush({});
  });

  it('always sends explicit false flags and skips optional fields', () => {
    service.commit(file()).subscribe();

    const request = http.expectOne('/api/imports/broker/commit');
    const body = bodyOf(request);
    expect(body.get('allow_skips')).toBe('false');
    expect(body.get('accept_mismatches')).toBe('false');
    expect(body.has('asset_map')).toBeFalse();
    expect(body.has('expected_sha256')).toBeFalse();
    request.flush({});
  });
});
