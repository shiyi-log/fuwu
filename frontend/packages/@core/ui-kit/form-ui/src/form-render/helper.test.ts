import { validate } from 'vee-validate';
import { describe, expect, it, vi } from 'vitest';
import { z } from 'zod';

import {
  getBaseRules,
  getDefaultValueInZodStack,
  isZodFieldRequired,
  toFieldSchema,
} from './helper';

describe('Zod 表单校验', () => {
  it('保留异步校验、输入转换和字段错误提示', async () => {
    const rule = z
      .string()
      .trim()
      .min(1, '请输入邮箱或用户名')
      .refine(async (value) => value !== 'admin', '用户名已被占用');
    const field = toFieldSchema(rule, isZodFieldRequired(rule));

    expect(await validate('  Alice ', field)).toMatchObject({
      valid: true,
      value: 'Alice',
    });
    expect((await validate(' ', field)).errors).toEqual(['请输入邮箱或用户名']);
    expect((await validate('admin', field)).errors).toEqual(['用户名已被占用']);
  });

  it('读取默认值时保留原始规则，清空必填项时不重复填入默认值', async () => {
    const makeDefault = vi.fn(() => 'stable');
    const base = z.string();
    const rule = base.default(makeDefault);
    expect(isZodFieldRequired(rule)).toBe(true);
    expect(makeDefault).not.toHaveBeenCalled();
    expect(getDefaultValueInZodStack(rule.optional())).toBe('stable');
    expect(getBaseRules(rule.optional())).toBe(base);
    expect((await validate(undefined, toFieldSchema(rule, true))).valid).toBe(
      false,
    );
  });

  it('支持动态必填且不会在渲染时运行可选字段的异步校验', async () => {
    const check = vi.fn(async () => true);
    const rule = z.string().optional().refine(check);
    expect(isZodFieldRequired(rule)).toBe(false);
    expect(check).not.toHaveBeenCalled();
    expect((await validate(undefined, toFieldSchema(rule, false))).valid).toBe(
      true,
    );
    expect((await validate(undefined, toFieldSchema(rule, true))).valid).toBe(
      false,
    );
  });

  it('两种可选默认值写法均允许省略，切换为必填后不能用默认值代填', async () => {
    for (const rule of [
      z.string().default('stable').optional(),
      z.string().optional().default('stable'),
    ]) {
      expect(isZodFieldRequired(rule)).toBe(false);
      expect(getDefaultValueInZodStack(rule)).toBe('stable');
      expect(
        await validate(undefined, toFieldSchema(rule, false)),
      ).toMatchObject({
        valid: true,
        value: 'stable',
      });
      expect((await validate(undefined, toFieldSchema(rule, true))).valid).toBe(
        false,
      );
    }
  });

  it('联合类型校验失败时保留各分支的字段提示', async () => {
    const rule = z.union([
      z.string({ error: '需要文本' }),
      z.number({ error: '需要数字' }),
    ]);
    const field = toFieldSchema(rule, true);
    expect((await validate(false, field)).errors).toEqual([
      '需要文本',
      '需要数字',
    ]);
    expect((await validate(0, field)).valid).toBe(true);
  });

  it('数组超长时只返回长度提示，长度合规时继续校验元素', async () => {
    const rule = z.array(z.string().min(1, '不能为空')).max(1, '最多一项');
    const field = toFieldSchema(rule, true);
    expect((await validate(['a'], field)).valid).toBe(true);
    expect((await validate(['', ''], field)).errors).toEqual(['最多一项']);
    expect((await validate([''], field)).errors).toEqual(['不能为空']);
  });
});
