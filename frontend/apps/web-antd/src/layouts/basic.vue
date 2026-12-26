<script lang="ts" setup>
import { computed, ref } from 'vue';
import { useRouter } from 'vue-router';

import { AuthenticationLoginExpiredModal } from '@vben/common-ui';
import { BasicLayout, UserDropdown } from '@vben/layouts';
import { MoonStar, Sun, UserRoundPen } from '@vben/icons';
import { preferences, updatePreferences, usePreferences } from '@vben/preferences';
import { useAccessStore, useUserStore } from '@vben/stores';

import { useAuthStore } from '#/store';
import LoginForm from '#/views/_core/authentication/login.vue';

const router = useRouter();
const { isDark } = usePreferences();
const themeLabel = computed(() => isDark.value ? '切换到浅色主题' : '切换到深色主题');
const projectMenuPreferenceKey = `fuwu-project-menu-open-${import.meta.env.VITE_APP_VERSION || 'dev'}`;
function readProjectMenuPreference(): boolean | undefined {
  try {
    const value = window.localStorage.getItem(projectMenuPreferenceKey);
    return value === null ? undefined : value === '1';
  } catch {
    return undefined;
  }
}
const projectMenuOpen = ref<boolean | undefined>(readProjectMenuPreference());
const projectMenuDefaultOpeneds = computed(() =>
  projectMenuOpen.value === true ? ['/projects'] : [],
);
const projectMenuAutoExpandActive = computed(
  () => projectMenuOpen.value === undefined,
);
function rememberProjectMenu(path: string, open: boolean) {
  if (path !== '/projects') return;
  projectMenuOpen.value = open;
  try {
    window.localStorage.setItem(projectMenuPreferenceKey, open ? '1' : '0');
  } catch {
    // 存储受限时保持当前会话状态即可。
  }
}
function handleSidebarMenuOpen(path: string, _parents: string[]) {
  rememberProjectMenu(path, true);
}
function handleSidebarMenuClose(path: string, _parents: string[]) {
  rememberProjectMenu(path, false);
}
const userStore = useUserStore();
const authStore = useAuthStore();
const accessStore = useAccessStore();
const avatar = computed(() => userStore.userInfo?.avatar || preferences.app.defaultAvatar);
const menus = [{ icon: UserRoundPen, text: '个人资料与密码', handler: () => router.push('/profile') }];
const handleLogout = () => authStore.logout(false);
</script>

<template>
  <BasicLayout
    :sidebar-menu-auto-expand-active="projectMenuAutoExpandActive"
    :sidebar-menu-default-openeds="projectMenuDefaultOpeneds"
    @clear-preferences-and-logout="handleLogout"
    @sidebar-menu-close="handleSidebarMenuClose"
    @sidebar-menu-open="handleSidebarMenuOpen"
  >
    <template #header-right-120>
      <button
        type="button" class="flex size-9 items-center justify-center rounded-full hover:bg-accent"
        :aria-label="themeLabel" :title="themeLabel"
        @click="updatePreferences({ theme: { mode: isDark ? 'light' : 'dark' } })"
      >
        <component :is="isDark ? Sun : MoonStar" class="size-5" aria-hidden="true" />
      </button>
    </template>
    <template #user-dropdown>
      <UserDropdown :avatar :menus :text="userStore.userInfo?.realName" :description="userStore.userInfo?.username" @logout="handleLogout" @clear-preferences-and-logout="handleLogout" />
    </template>
    <template #extra>
      <AuthenticationLoginExpiredModal v-model:open="accessStore.loginExpired" :avatar><LoginForm /></AuthenticationLoginExpiredModal>
    </template>
  </BasicLayout>
</template>
