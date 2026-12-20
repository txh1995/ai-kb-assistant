<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import AppIcon from './AppIcon.vue';
import { api } from '../lib/api';
import type { Session } from '@ai-kb-assistant/shared';

const emit = defineEmits<{ (e: 'select', session: Session): void }>();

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
</script>

<template>
  <div class="history-list">
    <div class="search-box">
      <AppIcon name="search" :size="15" />
      <input v-model="keyword" placeholder="搜索历史会话" />
    </div>

    <div v-if="loading" class="empty">加载中…</div>
    <div v-else-if="!groups.length" class="empty">暂无历史会话</div>

    <section v-for="group in groups" :key="group.label" class="group">
      <h3 class="group-title">{{ group.label }}</h3>
      <button v-for="s in group.items" :key="s.id" class="session-item" @click="emit('select', s)">
        <span class="session-title">{{ s.title }}</span>
        <span class="session-summary">{{ s.summary ?? '暂无摘要' }}</span>
        <span class="session-time">{{ formatTime(s.updatedAt) }}</span>
      </button>
    </section>
  </div>
</template>

<style scoped>
.history-list {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 12px 14px 16px;
}
.search-box {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 10px;
  border-radius: 8px;
  background: #f1f4f6;
  color: #8a97a6;
  flex-shrink: 0;
}
.search-box input {
  flex: 1;
  border: none;
  outline: none;
  background: transparent;
  color: var(--color-text);
  font-size: 13px;
}
.search-box input::placeholder {
  color: #9aa5b1;
}
.group {
  margin-top: 16px;
}
.group-title {
  font-size: 11px;
  color: #8a97a6;
  margin: 0 0 8px;
  font-weight: 400;
}
.session-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
  width: 100%;
  padding: 10px 12px;
  margin-bottom: 8px;
  text-align: left;
  border: 1px solid #eef1f4;
  border-radius: 8px;
  background: #f6f8fa;
  color: var(--color-text);
  position: relative;
}
.session-item:hover {
  border-color: var(--color-primary);
  background: var(--color-surface);
}
.session-title {
  font-size: 13px;
  font-weight: 600;
  padding-right: 56px;
}
.session-summary {
  color: #8a97a6;
  font-size: 11px;
  line-height: 1.5;
  padding-right: 56px;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.session-time {
  position: absolute;
  right: 12px;
  top: 10px;
  color: #9aa5b1;
  font-size: 11px;
}
.empty {
  text-align: center;
  color: #8a97a6;
  font-size: 12px;
  padding: 40px 0;
}
</style>
