import type { UserInfo } from '@vben/types';

import { requestClient } from '#/api/request';

export type FuwuUserInfo = Omit<UserInfo, 'token'> & {
  permissions?: string[];
};

/**
 * 获取用户信息
 */
export async function getUserInfoApi() {
  return requestClient.get<FuwuUserInfo>('/user/info');
}
