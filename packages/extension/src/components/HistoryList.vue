<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import AppIcon from './AppIcon.vue';
import AppErrorAlert from './AppErrorAlert.vue';
import { api } from '../lib/api';
import type { Session } from '@ai-kb-assistant/shared';

const emit = defineEmits<{
  (e: 'select', session: Session): void;
  (e: 'deleted', sessionId: string): void;
  (e: 'updated', session: Session): void;
}>();

const sessions = ref<Session[]>([]);
const keyword = ref('');
const loading = ref(true);
const error = ref('');
const editingId = ref('');
const editingTitle = ref('');
const busyId = ref('');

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

async function reload() {
  loading.value = true;
  error.value = '';
  try {
    sessions.value = await api.listSessions();
  } catch (e) {
    sessions.value = [];
    error.value = (e as Error).message;
  } finally {
    loading.value = false;
  }
}

onMounted(reload);

defineExpose({ reload });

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

function startRename(session: Session) {
  editingId.value = session.id;
  editingTitle.value = session.title;
}

async function commitRename(session: Session) {
  const title = editingTitle.value.trim();
  editingId.value = '';
  if (!title || title === session.title) return;
  busyId.value = session.id;
  try {
    const updated = await api.updateSession(session.id, { title });
    session.title = updated.title;
    session.updatedAt = updated.updatedAt;
    emit('updated', session);
  } catch (e) {
    error.value = `重命名失败：${(e as Error).message}`;
  } finally {
    busyId.value = '';
  }
}

function cancelRename() {
  editingId.value = '';
}

async function removeSession(session: Session) {
  if (busyId.value) return;
  busyId.value = session.id;
  try {
    await api.deleteSession(session.id);
    sessions.value = sessions.value.filter((item) => item.id !== session.id);
    emit('deleted', session.id);
  } catch (e) {
    error.value = `删除失败：${(e as Error).message}`;
  } finally {
    busyId.value = '';
  }
}
</script>

<template>
  <div class="history-list">
    <div class="search-box">
      <AppIcon name="search" :size="15" />
      <input v-model="keyword" placeholder="搜索历史会话" />
    </div>

    <AppErrorAlert
      v-if="error"
      class="history-error-alert"
      title="操作失败"
      :message="error"
      @close="error = ''"
    />
    <div v-if="loading" class="empty loading-inline" role="status" aria-live="polite">
      <span class="loading-spinner small" aria-hidden="true" />
      <span>加载中…</span>
    </div>
    <div v-else-if="!groups.length" class="empty">暂无历史会话</div>

    <section v-for="group in groups" :key="group.label" class="group">
      <h3 class="group-title">{{ group.label }}</h3>
      <div v-for="s in group.items" :key="s.id" class="session-item">
        <template v-if="editingId === s.id">
          <input
            v-model="editingTitle"
            class="rename-input"
            aria-label="会话标题"
            autofocus
            @click.stop
            @keydown.enter.prevent="commitRename(s)"
            @keydown.esc.prevent="cancelRename"
            @blur="commitRename(s)"
          />
        </template>
        <template v-else>
          <button class="session-main" @click="emit('select', s)">
            <span class="session-title">{{ s.title }}</span>
            <span class="session-summary">{{ s.summary ?? '暂无摘要' }}</span>
          </button>
          <span class="session-time">{{ formatTime(s.updatedAt) }}</span>
          <div class="session-actions">
            <button
              type="button"
              class="session-action"
              v-tooltip="'重命名'"
              :disabled="busyId === s.id"
              @click.stop="startRename(s)"
            >
              <AppIcon name="edit" :size="12" />
            </button>
            <button
              type="button"
              class="session-action danger"
              v-tooltip="'删除会话'"
              :disabled="busyId === s.id"
              @click.stop="removeSession(s)"
            >
              <AppIcon name="close" :size="12" />
            </button>
          </div>
        </template>
      </div>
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
  background: var(--color-bg);
  color: var(--color-muted);
  flex-shrink: 0;
}
.search-box input {
  flex: 1;
  min-width: 0;
  border: none;
  outline: none;
  background: transparent;
  color: var(--color-text);
  font-size: 13px;
}
.search-box input::placeholder {
  color: var(--color-muted);
}
.history-error-alert {
  margin: 8px 0 0;
}
.group {
  margin-top: 16px;
}
.group-title {
  font-size: 11px;
  color: var(--color-muted);
  margin: 0 0 8px;
  font-weight: 400;
}
.session-item {
  position: relative;
  display: flex;
  flex-direction: column;
  margin-bottom: 8px;
  border: 1px solid var(--color-border);
  border-radius: 8px;
  background: var(--color-surface-alt);
  color: var(--color-text);
}
.session-item:hover {
  border-color: var(--color-primary);
  background: var(--color-surface);
}
.session-main {
  display: flex;
  flex-direction: column;
  gap: 4px;
  width: 100%;
  padding: 10px 12px;
  border: none;
  background: transparent;
  color: inherit;
  text-align: left;
}
.session-title {
  font-size: 13px;
  font-weight: 600;
  padding-right: 76px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.session-summary {
  color: var(--color-muted);
  font-size: 11px;
  line-height: 1.5;
  padding-right: 12px;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.session-time {
  position: absolute;
  right: 12px;
  top: 10px;
  color: var(--color-muted);
  font-size: 11px;
}
.session-actions {
  position: absolute;
  right: 8px;
  bottom: 8px;
  display: flex;
  gap: 4px;
  opacity: 0;
  transition: opacity 0.15s;
}
.session-item:hover .session-actions,
.session-item:focus-within .session-actions {
  opacity: 1;
}
.session-action {
  width: 22px;
  height: 22px;
  display: grid;
  place-items: center;
  border: 1px solid var(--color-border);
  border-radius: 4px;
  background: var(--color-surface);
  color: var(--color-muted);
}
.session-action:hover {
  color: var(--color-primary);
  border-color: var(--color-primary);
}
.session-action.danger:hover {
  color: var(--color-danger);
  border-color: var(--color-danger);
}
.session-action:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}
.rename-input {
  width: 100%;
  height: 34px;
  padding: 0 10px;
  border: none;
  outline: none;
  background: transparent;
  color: var(--color-text);
  font-size: 13px;
}
.empty {
  text-align: center;
  color: var(--color-muted);
  font-size: 12px;
  padding: 40px 0;
}
.empty.loading-inline {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
}
</style>
