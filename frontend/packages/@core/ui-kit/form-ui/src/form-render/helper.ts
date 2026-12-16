import type { TypedSchema } from 'vee-validate';
import type { ZodIssue } from 'zod';

import { isObject } from '@vben-core/shared/utils';

import { ZodDefault, ZodOptional, ZodPipe, ZodTransform, ZodType } from 'zod';

function getInnerRule(schema: ZodType): undefined | ZodType {
  if (schema instanceof ZodPipe) {
    const input = schema.in instanceof ZodTransform ? schema.out : schema.in;
    return input instanceof ZodType ? input : undefined;
  }

  const { def } = schema;
  return 'innerType' in def && def.innerType instanceof ZodType
    ? def.innerType
    : undefined;
}

export function getBaseRules(schema: ZodType): ZodType {
  const inner = getInnerRule(schema);
  return inner ? getBaseRules(inner) : schema;
}

export function getDefaultValueInZodStack(schema: ZodType): unknown {
  if (schema instanceof ZodDefault) return schema.def.defaultValue;
  const inner = getInnerRule(schema);
  return inner && getDefaultValueInZodStack(inner);
}

export function isZodFieldRequired(schema: ZodType): boolean {
  // 读取输入标记，避免在渲染期间同步触发异步校验和默认值工厂。
  const input = schema instanceof ZodDefault ? schema.unwrap() : schema;
  return input._zod.optin === undefined;
}

function fieldMessages(issue: ZodIssue): string[] {
  if (issue.code === 'invalid_union' && issue.errors.length > 0) {
    return issue.errors.flatMap((branch) => branch.flatMap(fieldMessages));
  }
  return [issue.message];
}

export function toFieldSchema(schema: ZodType, required: boolean): TypedSchema {
  return {
    __type: 'VVTypedSchema',
    describe: () => ({ exists: true, required }),
    async parse(value) {
      // 清空必填项时检查内层规则。数组也有 unwrap，不能将数组校验替换成元素校验。
      let rule = schema;
      if (required && value === undefined) {
        while (rule instanceof ZodDefault || rule instanceof ZodOptional) {
          rule = rule.unwrap() as ZodType;
        }
      }
      const result = await rule.safeParseAsync(value);
      if (result.success) return { errors: [], value: result.data };
      const errors = result.error.issues.flatMap(fieldMessages);
      return { errors: [{ errors }] };
    },
  };
}

export function isEventObjectLike(obj: any) {
  if (!obj || !isObject(obj)) {
    return false;
  }
  return Reflect.has(obj, 'target') && Reflect.has(obj, 'stopPropagation');
}
