import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';

import { ApiClient } from '../api/api-client.service';
import type {
  BrokerAssetMap,
  BrokerImportPreview,
  BrokerImportResult,
} from '../api/models';

/** Options accepted by a broker-import commit. */
export interface BrokerImportCommitOptions {
  assetMap?: BrokerAssetMap;
  allowSkips?: boolean;
  acceptMismatches?: boolean;
  expectedSha256?: string;
}

/**
 * Typed access to the broker-report import endpoints.
 *
 * The client only transports the file and the user's decisions; every parsing,
 * resolution and calculation stays on the backend.
 */
@Injectable({ providedIn: 'root' })
export class BrokerImportService {
  private readonly api = inject(ApiClient);

  preview(file: File, assetMap?: BrokerAssetMap): Observable<BrokerImportPreview> {
    const form = new FormData();
    form.append('file', file);
    this.appendAssetMap(form, assetMap);

    return this.api.postForm<BrokerImportPreview>('/imports/broker/preview', form);
  }

  commit(
    file: File,
    options: BrokerImportCommitOptions = {},
  ): Observable<BrokerImportResult> {
    const form = new FormData();
    form.append('file', file);
    this.appendAssetMap(form, options.assetMap);
    form.append('allow_skips', String(options.allowSkips === true));
    form.append('accept_mismatches', String(options.acceptMismatches === true));

    if (options.expectedSha256) {
      form.append('expected_sha256', options.expectedSha256);
    }

    return this.api.postForm<BrokerImportResult>('/imports/broker/commit', form);
  }

  private appendAssetMap(form: FormData, assetMap?: BrokerAssetMap): void {
    if (!assetMap || Object.keys(assetMap).length === 0) {
      return;
    }

    form.append('asset_map', JSON.stringify(assetMap));
  }
}
