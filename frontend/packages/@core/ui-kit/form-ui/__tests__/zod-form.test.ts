import type { ExtendedFormApi } from '../src/types';

import { createApp, h, nextTick, reactive } from 'vue';

import { expect, it, vi } from 'vitest';

import { useVbenForm, z } from '../src';

it('表单从只读状态提取默认值，依赖字段变化后重新应用动态规则', async () => {
  let api!: ExtendedFormApi;
  const app = createApp({
    setup() {
      const [Form, formApi] = useVbenForm({
        schema: [
          {
            component: 'VbenInput',
            fieldName: 'source',
            rules: z.string().default('stable'),
          },
          {
            component: 'VbenInput',
            dependencies: {
              rules: ({ source }) =>
                reactive(
                  z.string().refine((value) => value === source, '不匹配'),
                ),
              triggerFields: ['source'],
            },
            fieldName: 'confirmation',
          },
        ],
        showDefaultActions: false,
      });
      api = formApi;
      return () => h(Form);
    },
  });
  const host = document.createElement('div');
  try {
    app.mount(host);
    await nextTick();
    expect(host.querySelector('input')?.value).toBe('stable');
    await api.setFieldValue('confirmation', 'stable');
    expect((await api.validateField('confirmation')).valid).toBe(true);
    await api.setFieldValue('source', 'beta');
    await vi.waitFor(() => {
      expect(host.textContent).toContain('不匹配');
    });
    await api.setFieldValue('confirmation', 'beta');
    expect((await api.validateField('confirmation')).valid).toBe(true);
  } finally {
    app.unmount();
  }
});
