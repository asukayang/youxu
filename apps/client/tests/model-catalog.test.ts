import { describe, expect, it, vi } from 'vitest';
import { ref } from 'vue';
import * as catalog from '../src/modelCatalog';

describe('model catalog draft', () => {
  it('reads without picking or saving; changing address discards late responses', async () => {
    const address = ref('https://api.deepseek.com');
    const secret = ref('');
    let resolve!: (r: {models:string[]}) => void;
    const request = vi.fn(() => new Promise<{models:string[]}>(r => resolve = r));
    const view = catalog.useModelCatalog(() => address.value, secret, request);
    const old = view.fetchModels();
    expect(request).toHaveBeenCalledWith('/settings/model/models','POST',{base_url:address.value});
    address.value += '/v1';
    resolve({models:['stale']}); await old;
    expect(view.models.value).toEqual([]);
    secret.value = 'fixture';
    const current = view.fetchModels();
    expect(request).toHaveBeenLastCalledWith('/settings/model/models','POST',{base_url:address.value,api_key:'fixture'});
    resolve({models:['a','b']}); await current;
    expect(view.models.value).toEqual(['a','b']);
    expect(request).toHaveBeenCalledTimes(2);
    secret.value = 'changed';
    expect(view.models.value).toEqual([]);
  });
});
