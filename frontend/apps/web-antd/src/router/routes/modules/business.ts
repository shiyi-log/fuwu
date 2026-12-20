import type { RouteRecordRaw } from 'vue-router';
import { Activity, ArrowUpToLine, Grid, LockKeyhole, RotateCw, Settings, UserRoundPen } from '@vben/icons';

const routes: RouteRecordRaw[] = [
  {
    name: 'Projects', path: '/projects',
    component: () => import('#/views/projects/index.vue'),
    meta: { title: '项目列表', icon: Grid, order: -100 },
  },
  {
    name: 'Deployments', path: '/deployments',
    component: () => import('#/views/deployments/index.vue'),
    meta: { title: '服务器部署', icon: ArrowUpToLine, order: 990, fullPathKey: false },
  },
  {
    name: 'AwsAccounts', path: '/aws-accounts',
    component: () => import('#/views/aws-accounts/index.vue'),
    meta: { title: 'AWS 账号', icon: LockKeyhole, order: 995, keepAlive: false },
  },
  {
    name: 'Users', path: '/users',
    component: () => import('#/views/users/index.vue'),
    meta: { title: '账号管理', icon: UserRoundPen, order: 1000 },
  },
  {
    name: 'SystemUpdate', path: '/system-update',
    component: () => import('#/views/system-update/index.vue'),
    meta: { title: '系统更新', icon: RotateCw, order: 1005, keepAlive: false },
  },
  {
    name: 'RuntimeStatus', path: '/runtime-status',
    component: () => import('#/views/runtime-status/index.vue'),
    meta: { title: '运行状态', icon: Activity, order: 1007 },
  },
  {
    name: 'Settings', path: '/settings',
    component: () => import('#/views/settings/index.vue'),
    meta: { title: '系统设置', icon: Settings, order: 1010 },
  },
  {
    name: 'Profile', path: '/profile',
    component: () => import('#/views/_core/profile/index.vue'),
    meta: { title: '个人资料', icon: UserRoundPen, order: 1020 },
  },
];

export default routes;
