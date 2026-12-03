import { shallowRef, watch, type Ref } from 'vue';
import { api, errorText } from './api';
import type { ModelCatalog } from './types';

export function useModelCatalog(address: () => string, secret: Ref<string>, request = api<ModelCatalog>) {
  const models = shallowRef<string[]>([]), loading = shallowRef(false), notice = shallowRef('');
  let revision = 0;
  watch([address, secret], () => {
    revision++;
    models.value = []; notice.value = ''; loading.value = false;
  }, {flush: 'sync'});
  async function fetchModels() {
    const current = ++revision;
    models.value = []; loading.value = true; notice.value = '';
    try {
      const result = await request('/settings/model/models', 'POST', {
        base_url: address(), ...(secret.value ? {api_key: secret.value} : {}),
      });
      if (current !== revision) return;
      models.value = result.models;
      notice.value = models.value.length ? '列表已获取，选择只会修改草稿。' : '未列出模型，可手动填写模型标识。';
    } catch (error) {
      if (current === revision) notice.value = `${errorText(error)} 仍可手动填写模型标识。`;
    } finally {
      if (current === revision) loading.value = false;
    }
  }
  return { models, loading, notice, fetchModels };
}
