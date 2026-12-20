<script setup lang="ts">
import AppHeader from '../../components/AppHeader.vue';
import LeftMenu from '../../components/LeftMenu.vue';
import HistoryList from '../../components/HistoryList.vue';
import { browser } from 'wxt/browser';
import type { Session } from '@ai-kb-assistant/shared';

async function openSession(session: Session) {
  await browser.storage.local.set({ pendingSessionId: session.id });
  const tabs = await browser.tabs.query({ active: true, currentWindow: true });
  if (tabs[0]?.id != null) {
    await browser.sidePanel.open({ tabId: tabs[0].id }).catch(() => undefined);
  }
  window.close();
}

function openOptionsPage() {
  void browser.tabs.create({ url: browser.runtime.getURL('/options.html') });
}
</script>

<template>
  <div class="history-page">
    <AppHeader @open-settings="openOptionsPage" />
    <div class="body">
      <LeftMenu :active="'history'" @action="() => undefined" />
      <main class="main">
        <div class="page-title">历史会话页</div>
        <HistoryList @select="openSession" />
      </main>
    </div>
  </div>
</template>

<style scoped>
.history-page {
  display: flex;
  flex-direction: column;
  height: 100vh;
  background: var(--color-surface);
}
.body {
  display: flex;
  flex: 1;
  min-height: 0;
}
.main {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-width: 0;
  min-height: 0;
}
.page-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--color-text);
  padding: 12px 14px 0;
}
</style>
