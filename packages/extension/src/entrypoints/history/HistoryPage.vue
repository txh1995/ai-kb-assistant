<script setup lang="ts">
import { ref, computed, onMounted } from 'vue';
import AppHeader from '../../components/AppHeader.vue';
import LeftMenu from '../../components/LeftMenu.vue';
import AppIcon from '../../components/AppIcon.vue';
import { api } from '../../lib/api';
import { browser } from 'wxt/browser';
import type { Session } from '@ai-kb-assistant/shared';

const sessions = ref<Session[]>([]);
const keyword = ref('');
const loading = ref(true);

const groups = computed(() => {
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const yesterday = today - 86400000;
  const result: { label: string; items: Session[] }[] = [
    { label: '今天', items: [] },
    { label: '昨天', items: [] },
    { label: '更早', items: [] },
  ];
  const kw = keyword.value.trim().toLowerCase();
  const sorted = [...sessions.value].sort((a, b) => b.updatedAt.localeCompare(a.updatedAt));
  for (const s of sorted) {
    if (kw && !(s.title.toLowerCase().includes(kw) || (s.summary ?? '').toLowerCase().includes(kw)))
      continue;
    const t = new Date(s.updatedAt).getTime();
    if (t >= today) result[0].items.push(s);
    else if (t >= yesterday) result[1].items.push(s);
    else result[2].items.push(s);
  }
  return result.filter((g) => g.items.length);
});

onMounted(async () => {
  try {
    sessions.value = await api.listSessions();
  } catch {
    sessions.value = [];
  }
  loading.value = false;
});

function formatTime(iso: string): string {
  const d = new Date(iso);
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const yesterday = today - 86400000;
  const hhmm = d.toTimeString().slice(0, 5);
  if (d.getTime() >= today) return hhmm;
  if (d.getTime() >= yesterday) return `昨天 ${hhmm}`;
  return `${d.getMonth() + 1}月${d.getDate()}日`;
}

/** 点击列表项：把会话 id 记入共享存储，然后回到侧边栏主界面加载该会话。 */
async function openSession(session: Session) {
  await browser.storage.local.set({ pendingSessionId: session.id });
  const tabs = await browser.tabs.query({ active: true, currentWindow: true });
  if (tabs[0]?.id != null) {
    await browser.sidePanel.open({ tabId: tabs[0].id }).catch(() => undefined);
  }
  window.close();
}
</script>

<template>
  <div class="history-page">
    <AppHeader
      @open-settings="browser.tabs.create({ url: browser.runtime.getURL('/options.html') })"
    />
    <div class="body">
      <LeftMenu @action="() => undefined" />
      <main class="main">
        <div class="page-title">历史会话页</div>
        <div class="search-box">
          <AppIcon name="search" :size="15" />
          <input v-model="keyword" placeholder="搜索历史会话" />
        </div>
        <div v-if="loading" class="empty">加载中…</div>
        <div v-else-if="!groups.length" class="empty">暂无历史会话</div>
        <section v-for="group in groups" :key="group.label" class="group">
          <h3 class="group-title">{{ group.label }}</h3>
          <button v-for="s in group.items" :key="s.id" class="session-item" @click="openSession(s)">
            <span class="session-title">{{ s.title }}</span>
            <span class="session-summary">{{ s.summary ?? '暂无摘要' }}</span>
            <span class="session-time">{{ formatTime(s.updatedAt) }}</span>
          </button>
        </section>
      </main>
    </div>
  </div>
</template>

<style scoped>
.history-page {
  display: flex;
  flex-direction: column;
  height: 100vh;
  background: var(--color-bg);
}
.body {
  display: flex;
  flex: 1;
  min-height: 0;
}
.main {
  flex: 1;
  min-width: 0;
  overflow-y: auto;
  padding: var(--sp-lg);
}
.page-title {
  font-size: var(--fs-h3);
  font-weight: 600;
  color: var(--color-text);
  margin-bottom: var(--sp-md);
}
.search-box {
  display: flex;
  align-items: center;
  gap: var(--sp-sm);
  padding: 6px 10px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  background: var(--color-surface);
  color: var(--color-muted);
}
.search-box input {
  flex: 1;
  border: none;
  outline: none;
  background: transparent;
  color: var(--color-text);
  font-size: var(--fs-body);
}
.group {
  margin-top: var(--sp-lg);
}
.group-title {
  font-size: var(--fs-small);
  color: var(--color-muted);
  margin: 0 0 var(--sp-sm);
}
.session-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
  width: 100%;
  padding: var(--sp-md);
  margin-bottom: var(--sp-sm);
  text-align: left;
  border: 1px solid var(--color-border);
  border-radius: var(--radius);
  background: var(--color-surface);
  color: var(--color-text);
  position: relative;
}
.session-item:hover {
  border-color: var(--color-primary);
}
.session-title {
  font-weight: 600;
  font-size: var(--fs-body);
  padding-right: 60px;
}
.session-summary {
  color: var(--color-muted);
  font-size: var(--fs-small);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  padding-right: 60px;
}
.session-time {
  position: absolute;
  right: var(--sp-md);
  top: var(--sp-md);
  color: var(--color-muted);
  font-size: var(--fs-small);
}
.empty {
  text-align: center;
  color: var(--color-muted);
  padding: 40px 0;
}
</style>
