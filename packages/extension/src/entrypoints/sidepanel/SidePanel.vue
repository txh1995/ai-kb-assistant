<script setup lang="ts">
import { ref, onMounted, nextTick } from 'vue';
import AppHeader from '../../components/AppHeader.vue';
import LeftMenu, { type MenuAction } from '../../components/LeftMenu.vue';
import MessageBubble from '../../components/MessageBubble.vue';
import ModeToggle from '../../components/ModeToggle.vue';
import HistoryList from '../../components/HistoryList.vue';
import AppIcon from '../../components/AppIcon.vue';
import OptionsPage from '../options/OptionsPage.vue';
import { api } from '../../lib/api';
import { callBackground, streamChat } from '../../lib/messaging';
import { getSettings } from '../../lib/storage';
import type { Message, StreamEvent, Session } from '@ai-kb-assistant/shared';

const messages = ref<Message[]>([]);
const input = ref('');
const deepThinking = ref(false);
const webSearch = ref(false);
const streaming = ref(false);
const view = ref<'chat' | 'history' | 'settings'>('chat');
const activeMenu = ref<MenuAction>('new');
const currentSession = ref<Session | null>(null);
const error = ref('');
const ocrLoading = ref(false);
const ocrResult = ref('');
const ocrError = ref('');
const chatArea = ref<HTMLElement | null>(null);
let disconnect: (() => void) | null = null;

const WELCOME =
  '你好，我是 DeepSeek Assistant。我可以总结当前网页、提取截图文字、翻译截图内容，并协助完成浏览器任务。有什么可以帮你？';

function openSettings() {
  disconnect?.();
  streaming.value = false;
  messages.value.forEach((m) => {
    if (m.status === 'streaming') m.status = 'stopped';
  });
  activeMenu.value = 'new';
  view.value = 'settings';
}

async function startCapture(mode: 'ocr' | 'translate') {
  ocrLoading.value = true;
  ocrError.value = '';
  ocrResult.value = '';
  try {
    const result = await callBackground<{ text: string }>({ kind: 'capture', mode });
    ocrResult.value = result.text || '未识别到文字';
  } catch (e) {
    ocrError.value = (e as Error).message;
  } finally {
    ocrLoading.value = false;
  }
}

async function copyOcr() {
  try {
    await navigator.clipboard.writeText(ocrResult.value);
  } catch {
    ocrError.value = '复制失败';
  }
}

async function openHistorySession(session: Session) {
  disconnect?.();
  currentSession.value = session;
  error.value = '';
  streaming.value = false;
  try {
    const detail = await api.getSession(session.id);
    currentSession.value = detail.session;
    messages.value = detail.messages;
  } catch {
    messages.value = [];
  }
  view.value = 'chat';
  activeMenu.value = 'new';
  await scrollToBottom();
}

onMounted(async () => {
  const settings = await getSettings();
  deepThinking.value = settings.model.reasoningLevel !== '标准推理';
  messages.value = [];

  const stored = await browser.storage.local.get('lastOcrResult');
  if (typeof stored.lastOcrResult === 'string') ocrResult.value = stored.lastOcrResult;
  browser.storage.onChanged.addListener((changes) => {
    const value = changes.lastOcrResult?.newValue;
    if (typeof value === 'string') ocrResult.value = value;
  });
});

async function scrollToBottom() {
  await nextTick();
  chatArea.value?.scrollTo({ top: chatArea.value.scrollHeight, behavior: 'smooth' });
}

function newSession() {
  disconnect?.();
  currentSession.value = null;
  messages.value = [];
  error.value = '';
  streaming.value = false;
}

async function ensureSession(): Promise<string> {
  if (currentSession.value) return currentSession.value.id;
  const settings = await getSettings();
  const session = await api.createSession(undefined, settings.model.model);
  currentSession.value = session;
  return session.id;
}

async function send() {
  const content = input.value.trim();
  if (!content || streaming.value) return;
  error.value = '';
  input.value = '';

  const userMsg: Message = {
    id: crypto.randomUUID(),
    sessionId: currentSession.value?.id ?? '',
    role: 'user',
    content,
    status: 'done',
    createdAt: new Date().toISOString(),
  };
  messages.value.push(userMsg);

  const aiId = crypto.randomUUID();
  const aiMsg: Message = {
    id: aiId,
    sessionId: currentSession.value?.id ?? '',
    role: 'assistant',
    content: '',
    reasoning: '',
    status: 'streaming',
    createdAt: new Date().toISOString(),
  };
  messages.value.push(aiMsg);
  streaming.value = true;
  await scrollToBottom();

  try {
    const sessionId = await ensureSession();
    userMsg.sessionId = sessionId;
    aiMsg.sessionId = sessionId;
    const settings = await getSettings();

    disconnect = streamChat(
      {
        kind: 'chat',
        sessionId,
        content,
        deepThinking: deepThinking.value,
        webSearch: webSearch.value,
        model: settings.model.model,
        provider: settings.general.providers[0]?.type,
      },
      (event: StreamEvent) => {
        switch (event.type) {
          case 'delta':
            aiMsg.content += event.text;
            break;
          case 'reasoning':
            aiMsg.reasoning = (aiMsg.reasoning ?? '') + event.text;
            break;
          case 'error':
            error.value = event.message;
            aiMsg.status = 'error';
            aiMsg.content = aiMsg.content || `生成失败：${event.message}`;
            streaming.value = false;
            break;
          case 'done':
            aiMsg.status = 'done';
            streaming.value = false;
            break;
        }
        void scrollToBottom();
      },
      (err) => {
        error.value = err.message;
        aiMsg.status = 'error';
        streaming.value = false;
      },
    );
  } catch (e) {
    error.value = (e as Error).message;
    aiMsg.status = 'error';
    aiMsg.content = `请求失败：${error.value}`;
    streaming.value = false;
  }
}

async function stop() {
  if (currentSession.value) {
    try {
      await api.stop(currentSession.value.id);
    } catch {
      /* ignore */
    }
  }
  disconnect?.();
  streaming.value = false;
  messages.value.forEach((m) => {
    if (m.status === 'streaming') m.status = 'stopped';
  });
}

async function onMenu(action: MenuAction) {
  activeMenu.value = action;
  switch (action) {
    case 'new':
      newSession();
      view.value = 'chat';
      break;
    case 'history':
      view.value = 'history';
      break;
    case 'ocr':
    case 'translate':
      await startCapture(action);
      break;
    case 'browser':
      break;
    case 'upload':
      // 文件上传入口：交由后端 /tools/upload 处理，UI 预留
      break;
  }
}

function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Enter' && !event.shiftKey) {
    event.preventDefault();
    void send();
  }
}
</script>

<template>
  <div class="sidepanel">
    <template v-if="view === 'settings'">
      <OptionsPage embedded @back="view = 'chat'" />
    </template>
    <template v-else>
      <AppHeader @open-settings="openSettings" />
      <div class="body">
        <LeftMenu :active="activeMenu" @action="onMenu" />
        <div class="content">
          <HistoryList v-if="view === 'history'" @select="openHistorySession" />
          <template v-else>
          <div ref="chatArea" class="chat-area">
            <template v-if="!messages.length">
              <div class="welcome">
                <div class="welcome-logo">AI</div>
                <h2>DeepSeek Assistant</h2>
                <p>{{ WELCOME }}</p>
              </div>
            </template>
            <MessageBubble v-for="m in messages" :key="m.id" :message="m" />
            <div v-if="error" class="error-banner">
              {{ error }}<button @click="error = ''">关闭</button>
            </div>
          </div>

          <div class="composer">
            <div class="composer-box">
              <textarea
                v-model="input"
                rows="2"
                placeholder="向 DeepSeek 提问…"
                @keydown="onKeydown"
              />
              <div class="composer-tools">
                <ModeToggle
                  label="深度思考"
                  icon="bulb"
                  :active="deepThinking"
                  @toggle="deepThinking = !deepThinking"
                />
                <ModeToggle
                  label="智能搜索"
                  icon="search"
                  :active="webSearch"
                  @toggle="webSearch = !webSearch"
                />
                <div class="composer-actions">
                  <button v-if="streaming" class="send-btn stop-btn" title="停止生成" @click="stop">
                    <AppIcon name="stop" :size="12" />
                  </button>
                  <button
                    v-else
                    class="send-btn"
                    title="发送"
                    :disabled="!input.trim()"
                    @click="send"
                  >
                    <AppIcon name="send" :size="13" />
                  </button>
                </div>
              </div>
            </div>
          </div>
          </template>
        </div>
      </div>
    </template>

    <div v-if="ocrLoading" class="capture-hint">请在页面上拖拽选择要识别的区域…</div>

    <div v-if="ocrResult || ocrError" class="ocr-result">
      <div class="ocr-result-head">
        <span>识别结果</span>
        <div class="ocr-result-actions">
          <button v-if="ocrResult" @click="copyOcr">复制</button>
          <button
            @click="
              ocrResult = '';
              ocrError = '';
            "
          >
            关闭
          </button>
        </div>
      </div>
      <div v-if="ocrError" class="ocr-error">{{ ocrError }}</div>
      <pre v-else>{{ ocrResult }}</pre>
    </div>
  </div>
</template>

<style scoped>
.sidepanel {
  position: relative;
  display: flex;
  flex-direction: column;
  height: 100vh;
  border: 1px solid var(--color-border);
  overflow: hidden;
  background: transparent;
}
.body {
  display: flex;
  flex: 1;
  min-height: 0;
}
.content {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-width: 0;
}
.chat-area {
  flex: 1;
  overflow-y: auto;
  padding: 12px 14px 16px;
}
.welcome {
  text-align: center;
  padding-top: 15vh;
  color: var(--color-muted);
}
.welcome-logo {
  width: 42px;
  height: 42px;
  margin: 0 auto var(--sp-md);
  border-radius: 12px;
  display: grid;
  place-items: center;
  background: var(--color-primary);
  color: #fff;
  font-weight: 700;
}
.welcome h2 {
  color: var(--color-text);
  margin: 0 0 var(--sp-sm);
  font-size: var(--fs-h3);
}
.welcome p {
  font-size: var(--fs-small);
  line-height: 1.7;
}
.error-banner {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 8px 10px;
  margin-bottom: 10px;
  border-radius: 8px;
  background: #fdecea;
  color: var(--color-danger);
  font-size: var(--fs-small);
}
.error-banner button {
  border: none;
  background: transparent;
  color: inherit;
}
.composer {
  border-top: 1px solid var(--color-border);
  background: var(--color-surface);
  padding: 10px 12px;
}
.composer-box {
  border: 1px solid var(--color-border);
  border-radius: 12px;
  padding: 10px 11px 9px;
}
.composer-box:focus-within {
  border-color: var(--color-primary);
}
.composer-box textarea {
  width: 100%;
  min-height: 56px;
  border: none;
  outline: none;
  resize: none;
  padding: 0;
  background: transparent;
  color: var(--color-text);
  font-size: 13px;
  line-height: 1.6;
}
.composer-tools {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 6px;
}
.composer-actions {
  margin-left: auto;
  display: flex;
}
.send-btn {
  width: 28px;
  height: 28px;
  border: none;
  border-radius: 50%;
  display: grid;
  place-items: center;
  background: var(--color-primary);
  color: #fff;
}
.send-btn:hover {
  background: var(--color-primary-dark);
}
.send-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
.stop-btn {
  background: #ef4444;
}
.stop-btn:hover {
  background: #dc2626;
}
.capture-hint {
  position: absolute;
  left: 44px;
  right: 0;
  top: 44px;
  z-index: 20;
  padding: 8px 12px;
  background: rgba(17, 24, 39, 0.88);
  color: #fff;
  font-size: 12px;
  text-align: center;
}
.ocr-result {
  position: absolute;
  left: 44px;
  right: 0;
  bottom: 0;
  z-index: 21;
  max-height: 55%;
  display: flex;
  flex-direction: column;
  padding: 10px 12px;
  border-top: 1px solid var(--color-border);
  background: var(--color-surface);
  box-shadow: 0 -2px 10px rgba(0, 0, 0, 0.06);
}
.ocr-result-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 6px;
  font-size: 12px;
  font-weight: 600;
  color: var(--color-text);
}
.ocr-result-actions {
  display: flex;
  gap: 8px;
}
.ocr-result-actions button {
  border: none;
  background: transparent;
  color: var(--color-primary);
  font-size: 11px;
  padding: 2px 4px;
}
.ocr-result pre {
  margin: 0;
  overflow: auto;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: inherit;
  font-size: 12px;
  line-height: 1.6;
  color: var(--color-text);
}
.ocr-error {
  font-size: 12px;
  color: var(--color-danger);
}
</style>
