<script setup lang="ts">
import { ref, computed, watch, onMounted, onUnmounted, nextTick } from 'vue';
import AppHeader from '../../components/AppHeader.vue';
import LeftMenu, { type MenuAction } from '../../components/LeftMenu.vue';
import MessageBubble from '../../components/MessageBubble.vue';
import ModeToggle from '../../components/ModeToggle.vue';
import HistoryList from '../../components/HistoryList.vue';
import AppIcon from '../../components/AppIcon.vue';
import OptionsPage from '../options/OptionsPage.vue';
import { api } from '../../lib/api';
import { startShortcutListener, type ShortcutBinding } from '../../lib/shortcut-listener';
import { callBackground, streamChat, type CaptureMode } from '../../lib/messaging';
import {
  clearCaptureResult,
  clearPendingSelection,
  getCaptureResult,
  getPendingSelection,
  getSettings,
  type CaptureResult,
  type PendingSelection,
} from '../../lib/storage';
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
const captureMode = ref<CaptureMode | null>(null);
const captureStarting = ref(false);
const captureProcessing = ref(false);
const captureResult = ref<CaptureResult | null>(null);
const captureError = ref('');
let captureErrorTimer: ReturnType<typeof setTimeout> | null = null;
let captureProcessingTimer: ReturnType<typeof setTimeout> | null = null;
const chatArea = ref<HTMLElement | null>(null);
const inputEl = ref<HTMLTextAreaElement | null>(null);
let lastSelectionAt = 0;
let disconnect: (() => void) | null = null;
let shortcutBindings: ShortcutBinding[] = [];

const captureTitle = computed(() =>
  captureResult.value?.mode === 'translate' ? '翻译结果' : '识别结果',
);
interface PendingFile {
  id: string;
  file: File;
}

interface Attachment {
  id: string;
  name: string;
  size: number;
  isImage: boolean;
  thumbnail?: string;
}

const IMAGE_EXTENSIONS = new Set(['PNG', 'JPG', 'JPEG', 'GIF', 'WEBP', 'BMP', 'SVG']);
const fileInput = ref<HTMLInputElement | null>(null);
const pendingFiles = ref<PendingFile[]>([]);
const attachments = ref<Attachment[]>([]);
const attachmentScroll = ref<HTMLElement | null>(null);
const canScrollLeft = ref(false);
const canScrollRight = ref(false);

const WELCOME =
  '你好，我是 AI Assistant。我可以总结当前网页、提取截图文字、翻译截图内容，并协助完成浏览器任务。有什么可以帮你？';

function openSettings() {
  disconnect?.();
  streaming.value = false;
  messages.value.forEach((m) => {
    if (m.status === 'streaming') m.status = 'stopped';
  });
  setCaptureProcessing(false);
  captureStarting.value = false;
  captureMode.value = null;
  hideCaptureError();
  activeMenu.value = 'new';
  view.value = 'settings';
}

function setCaptureProcessing(active: boolean) {
  if (captureProcessingTimer) {
    clearTimeout(captureProcessingTimer);
    captureProcessingTimer = null;
  }
  captureProcessing.value = active;
  if (active) {
    captureProcessingTimer = setTimeout(() => {
      setCaptureProcessing(false);
      showCaptureError('识别超时，请确认本地后端已启动后重试');
    }, 90000);
  }
}

function clearCaptureErrorTimer() {
  if (captureErrorTimer) {
    clearTimeout(captureErrorTimer);
    captureErrorTimer = null;
  }
}

function hideCaptureError() {
  clearCaptureErrorTimer();
  captureError.value = '';
}

function showCaptureError(message: string) {
  clearCaptureErrorTimer();
  const reason = message.replace(/^(?:OCR|TRANSLATE)_UNAVAILABLE:\s*/, '').trim();
  captureError.value =
    !reason || !/[\u4e00-\u9fa5]/.test(reason) || /未知错误|Unknown error/i.test(reason)
      ? '接口调用失败，请确认本地后端已启动后重试'
      : reason;
  captureErrorTimer = setTimeout(() => {
    void closeCaptureError();
  }, 5000);
}

async function startCapture(mode: CaptureMode) {
  captureResult.value = null;
  captureMode.value = mode;
  hideCaptureError();
  captureStarting.value = true;
  setCaptureProcessing(false);
  await clearCaptureResult();
  try {
    await callBackground({ kind: 'captureStart', mode });
  } catch (e) {
    captureMode.value = null;
    const message = (e as Error).message;
    captureResult.value = { mode, text: '', error: message, updatedAt: Date.now() };
    showCaptureError(message);
  } finally {
    captureStarting.value = false;
  }
}

async function cancelCapture() {
  captureMode.value = null;
  captureStarting.value = false;
  setCaptureProcessing(false);
  hideCaptureError();
  activeMenu.value = 'new';
  await callBackground({ kind: 'cancelCapture' }).catch(() => undefined);
  await clearCaptureResult();
}

/** 消费划词助手写入的待处理文本：切回对话页并追加到输入框。 */
async function consumePendingSelection(pending: PendingSelection | null | undefined) {
  if (!pending?.text || pending.updatedAt <= lastSelectionAt) return;
  lastSelectionAt = pending.updatedAt;
  const text = pending.text.trim();
  if (!text) return;
  view.value = 'chat';
  activeMenu.value = 'new';
  hideCaptureError();
  const current = input.value.trim();
  input.value = current ? `${current}\n${text}` : text;
  await clearPendingSelection();
  await nextTick();
  inputEl.value?.focus();
}

function applyCaptureResult(result: CaptureResult) {
  // 只要收到任何返回（识别结果 / 错误 / 取消 / 处理中），先关闭当前 loading
  setCaptureProcessing(false);
  if (result.capturing) {
    captureMode.value = result.mode;
    captureResult.value = null;
    hideCaptureError();
    return;
  }
  if (result.processing) {
    captureResult.value = null;
    hideCaptureError();
    setCaptureProcessing(true);
    return;
  }
  captureMode.value = null;
  activeMenu.value = 'new';
  if (result.cancelled) {
    captureResult.value = null;
    hideCaptureError();
    return;
  }
  if (result.error) {
    captureResult.value = result;
    showCaptureError(result.error);
    return;
  }
  hideCaptureError();
  captureResult.value = result;
  if (result.text) {
    const current = input.value.trim();
    input.value = current ? `${current}\n${result.text}` : result.text;
  }
}

async function closeCaptureResult() {
  captureResult.value = null;
  hideCaptureError();
  await clearCaptureResult();
}

async function closeCaptureError() {
  hideCaptureError();
  captureResult.value = null;
  await clearCaptureResult();
}

async function copyCaptureText() {
  if (!captureResult.value?.text) return;
  try {
    await navigator.clipboard.writeText(captureResult.value.text);
  } catch {
    captureResult.value = {
      ...captureResult.value,
      error: '复制失败',
    };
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

function onSessionDeleted(sessionId: string) {
  if (currentSession.value?.id === sessionId) {
    disconnect?.();
    currentSession.value = null;
    messages.value = [];
    streaming.value = false;
  }
}

watch(view, (next) => {
  if (next === 'chat') {
    void getSettings().then((settings) => {
      deepThinking.value =
        Boolean(settings.model.reasoningLevel) &&
        settings.model.reasoningLevel !== '关闭' &&
        settings.model.reasoningLevel !== '标准推理';
    });
  }
});

onMounted(async () => {
  const settings = await getSettings();
  shortcutBindings = settings.shortcuts;
  startShortcutListener(() => (view.value === 'settings' ? [] : shortcutBindings));
  deepThinking.value =
    Boolean(settings.model.reasoningLevel) &&
    settings.model.reasoningLevel !== '关闭' &&
    settings.model.reasoningLevel !== '标准推理';
  messages.value = [];

  browser.storage.onChanged.addListener((changes, area) => {
    if (area !== 'local') return;
    if (changes.captureResult) {
      // 任何返回都先关闭 loading，再处理结果 / 错误 / 取消
      setCaptureProcessing(false);
      const value = changes.captureResult.newValue as CaptureResult | undefined;
      if (value) applyCaptureResult(value);
    }
    if (changes.pendingSelection) {
      void consumePendingSelection(
        changes.pendingSelection.newValue as PendingSelection | undefined,
      );
    }
    const updated = changes.settings?.newValue as { shortcuts?: ShortcutBinding[] } | undefined;
    if (updated?.shortcuts) shortcutBindings = updated.shortcuts;
  });

  const stored = await getCaptureResult();
  if (stored?.processing) {
    setCaptureProcessing(false);
    await clearCaptureResult();
  } else if (stored) {
    applyCaptureResult(stored);
  }
  await consumePendingSelection(await getPendingSelection());
});

onUnmounted(() => {
  clearCaptureErrorTimer();
  setCaptureProcessing(false);
  void cancelCapture();
});

async function scrollToBottom() {
  await nextTick();
  chatArea.value?.scrollTo({ top: chatArea.value.scrollHeight, behavior: 'smooth' });
}

function getFileExtension(name: string): string {
  return name.includes('.') ? (name.split('.').pop()?.toUpperCase() ?? 'FILE') : 'FILE';
}

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes}B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(2)}KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)}MB`;
}

function readAsDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result ?? ''));
    reader.onerror = () => reject(reader.error ?? new Error('读取图片失败'));
    reader.readAsDataURL(file);
  });
}

function openFilePicker() {
  fileInput.value?.click();
}

function onFilesPicked(event: Event) {
  const target = event.target as HTMLInputElement;
  const files = Array.from(target.files ?? []);
  target.value = '';
  if (!files.length) return;
  pendingFiles.value = files.map((file) => ({ id: crypto.randomUUID(), file }));
}

function removePendingFile(id: string) {
  pendingFiles.value = pendingFiles.value.filter((item) => item.id !== id);
}

function cancelPendingFiles() {
  pendingFiles.value = [];
}

function confirmPendingFiles() {
  const files = pendingFiles.value.map((item) => item.file);
  pendingFiles.value = [];
  activeMenu.value = 'new';
  for (const file of files) void addAttachment(file);
}

async function addAttachment(file: File) {
  const isImage = IMAGE_EXTENSIONS.has(getFileExtension(file.name));
  const item: Attachment = {
    id: crypto.randomUUID(),
    name: file.name,
    size: file.size,
    isImage,
  };
  attachments.value.push(item);
  void scrollAttachmentsToEnd();

  if (isImage) {
    try {
      item.thumbnail = await readAsDataUrl(file);
    } catch {
      item.thumbnail = '';
    }
  }
}

function removeAttachment(id: string) {
  attachments.value = attachments.value.filter((item) => item.id !== id);
  void nextTick(updateAttachmentScroll);
}

function updateAttachmentScroll() {
  const el = attachmentScroll.value;
  if (!el) return;
  canScrollLeft.value = el.scrollLeft > 1;
  canScrollRight.value = el.scrollLeft + el.clientWidth < el.scrollWidth - 1;
}

async function scrollAttachmentsToEnd() {
  await nextTick();
  const el = attachmentScroll.value;
  if (el) el.scrollLeft = el.scrollWidth;
  updateAttachmentScroll();
}

function scrollAttachments(direction: -1 | 1) {
  attachmentScroll.value?.scrollBy({ left: direction * 200, behavior: 'smooth' });
}

function newSession() {
  disconnect?.();
  currentSession.value = null;
  messages.value = [];
  error.value = '';
  streaming.value = false;
}

async function ensureSession(firstMessage?: string): Promise<string> {
  if (currentSession.value) return currentSession.value.id;
  const settings = await getSettings();
  const title = firstMessage ? firstMessage.slice(0, 40) : undefined;
  const session = await api.createSession(title, settings.model.model);
  currentSession.value = session;
  return session.id;
}

async function send() {
  const content = input.value.trim();
  if (!content || streaming.value) return;
  error.value = '';
  input.value = '';
  attachments.value = [];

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
    const sessionId = await ensureSession(content);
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
      openFilePicker();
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
          <HistoryList
            v-if="view === 'history'"
            @select="openHistorySession"
            @deleted="onSessionDeleted"
          />
          <template v-else>
            <div v-if="captureError" class="capture-error-popup" role="alert">
              <div class="capture-error-head">
                <strong>{{
                  captureResult?.mode === 'translate' ? '截图翻译失败' : '截图提取文字失败'
                }}</strong>
                <button type="button" v-tooltip="'关闭'" @click="closeCaptureError">
                  <AppIcon name="close" :size="12" />
                </button>
              </div>
              <div class="capture-error-text">{{ captureError }}</div>
            </div>
            <div ref="chatArea" class="chat-area">
              <template v-if="!messages.length">
                <div class="welcome">
                  <div class="welcome-logo">AI</div>
                  <h2>AI Assistant</h2>
                  <p>{{ WELCOME }}</p>
                </div>
              </template>
              <MessageBubble v-for="m in messages" :key="m.id" :message="m" />
              <div v-if="error" class="error-banner">
                {{ error }}<button @click="error = ''">关闭</button>
              </div>
            </div>

            <div v-if="captureResult && !captureResult.error" class="ocr-result">
              <div class="ocr-result-head">
                <span>{{ captureTitle }}</span>
                <div class="ocr-result-actions">
                  <button v-if="captureResult.text" @click="copyCaptureText">复制</button>
                  <button @click="closeCaptureResult">关闭</button>
                </div>
              </div>
              <details v-if="captureResult.sourceText" class="ocr-source">
                <summary>识别原文</summary>
                <pre>{{ captureResult.sourceText }}</pre>
              </details>
              <pre>{{ captureResult.text }}</pre>
            </div>

            <div class="composer">
              <div class="composer-box">
                <input
                  ref="fileInput"
                  type="file"
                  multiple
                  class="hidden-file-input"
                  @change="onFilesPicked"
                />
                <div v-if="attachments.length" class="attachment-strip">
                  <button
                    type="button"
                    class="strip-arrow"
                    v-tooltip="'向左滚动'"
                    :disabled="!canScrollLeft"
                    @click="scrollAttachments(-1)"
                  >
                    <AppIcon name="back" :size="14" />
                  </button>
                  <div
                    ref="attachmentScroll"
                    class="attachment-scroll"
                    @scroll="updateAttachmentScroll"
                  >
                    <div
                      v-for="item in attachments"
                      :key="item.id"
                      class="attachment-card"
                      :class="{ image: item.isImage }"
                      v-tooltip="item.name"
                    >
                      <span v-if="item.isImage" class="attachment-thumb">
                        <img
                          v-if="item.thumbnail"
                          class="thumb-image"
                          :src="item.thumbnail"
                          :alt="item.name"
                        />
                        <AppIcon v-else name="file" :size="18" />
                      </span>
                      <template v-else>
                        <span class="attachment-icon"><AppIcon name="file" :size="18" /></span>
                        <div class="attachment-text">
                          <div class="attachment-name">{{ item.name }}</div>
                          <div class="attachment-meta">
                            {{ getFileExtension(item.name) }} {{ formatFileSize(item.size) }}
                          </div>
                        </div>
                      </template>
                      <button
                        type="button"
                        class="attachment-remove"
                        v-tooltip="`移除 ${item.name}`"
                        @click="removeAttachment(item.id)"
                      >
                        <AppIcon name="close" :size="10" />
                      </button>
                    </div>
                  </div>
                  <button
                    type="button"
                    class="strip-arrow"
                    v-tooltip="'向右滚动'"
                    :disabled="!canScrollRight"
                    @click="scrollAttachments(1)"
                  >
                    <AppIcon name="back" :size="14" class="flip" />
                  </button>
                </div>
                <textarea
                  ref="inputEl"
                  v-model="input"
                  rows="2"
                  placeholder="向 AI 提问…"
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
                    <button
                      v-if="streaming"
                      class="send-btn stop-btn"
                      v-tooltip="'停止生成'"
                      @click="stop"
                    >
                      <AppIcon name="stop" :size="12" />
                    </button>
                    <button
                      v-else
                      class="send-btn"
                      v-tooltip="'发送'"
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

    <div v-if="captureStarting" class="capture-hint loading" role="status" aria-live="polite">
      <span class="loading-spinner small light" aria-hidden="true" />
      <span>正在启动截图…</span>
    </div>

    <div
      v-if="captureProcessing && view !== 'settings'"
      class="capture-loading-tip"
      role="status"
      aria-live="polite"
    >
      <span class="loading-spinner light" aria-hidden="true" />
      <span>{{ captureMode === 'translate' ? '正在翻译…' : '正在识别文字…' }}</span>
    </div>

    <div v-if="pendingFiles.length" class="confirm-overlay" @click.self="cancelPendingFiles">
      <div class="confirm-dialog" role="dialog" aria-modal="true" aria-label="确认添加文件">
        <div class="confirm-head">
          <strong>确认添加文件</strong>
          <button type="button" class="confirm-close" v-tooltip="'取消'" @click="cancelPendingFiles">
            <AppIcon name="close" :size="13" />
          </button>
        </div>
        <p class="confirm-tip">已选择 {{ pendingFiles.length }} 个文件，确认后将加入输入框上方。</p>
        <div class="confirm-list">
          <div v-for="item in pendingFiles" :key="item.id" class="confirm-item">
            <span class="attachment-icon"><AppIcon name="file" :size="16" /></span>
            <div class="confirm-item-text">
              <div class="attachment-name">{{ item.file.name }}</div>
              <div class="attachment-meta">
                {{ getFileExtension(item.file.name) }} {{ formatFileSize(item.file.size) }}
              </div>
            </div>
            <button
              type="button"
              class="confirm-item-remove"
              v-tooltip="'移除'"
              @click="removePendingFile(item.id)"
            >
              <AppIcon name="close" :size="11" />
            </button>
          </div>
        </div>
        <div class="confirm-actions">
          <button type="button" class="confirm-cancel" @click="cancelPendingFiles">取消</button>
          <button type="button" class="confirm-ok" @click="confirmPendingFiles">确认添加</button>
        </div>
      </div>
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
.hidden-file-input {
  display: none;
}
.attachment-strip {
  display: flex;
  align-items: center;
  gap: 4px;
  margin-bottom: 8px;
}
.strip-arrow {
  width: 18px;
  height: 44px;
  padding: 0;
  border: none;
  border-radius: 4px;
  display: grid;
  place-items: center;
  background: transparent;
  color: var(--color-muted);
  flex-shrink: 0;
}
.strip-arrow:hover:not(:disabled) {
  background: var(--color-surface-alt);
  color: var(--color-text);
}
.strip-arrow:disabled {
  opacity: 0.35;
  cursor: default;
}
.strip-arrow .flip {
  transform: rotate(180deg);
}
.attachment-scroll {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: 1;
  min-width: 0;
  overflow-x: auto;
  padding: 2px 0;
  scrollbar-width: none;
}
.attachment-scroll::-webkit-scrollbar {
  display: none;
}
.attachment-card {
  position: relative;
  width: 185px;
  flex: 0 0 185px;
  height: 52px;
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 0 22px 0 8px;
  border: 1px solid var(--color-border);
  border-radius: 8px;
  background: var(--color-surface);
}
.attachment-card.image {
  width: 52px;
  flex: 0 0 52px;
  padding: 0;
}
.attachment-icon {
  width: 26px;
  height: 26px;
  border-radius: 6px;
  display: grid;
  place-items: center;
  background: #e9f2ff;
  color: #3b82f6;
  flex-shrink: 0;
}
.attachment-thumb {
  width: 100%;
  height: 100%;
  border-radius: 7px;
  display: grid;
  place-items: center;
  background: var(--color-surface-alt);
  color: var(--color-muted);
  overflow: hidden;
  flex-shrink: 0;
}
.thumb-image {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.attachment-text {
  min-width: 0;
  flex: 1;
}
.attachment-name {
  display: block;
  width: 100%;
  font-size: 12px;
  font-weight: 600;
  color: var(--color-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.attachment-meta {
  margin-top: 2px;
  font-size: 10px;
  color: var(--color-muted);
  white-space: nowrap;
}
.attachment-remove {
  position: absolute;
  top: 4px;
  right: 4px;
  width: 16px;
  height: 16px;
  padding: 0;
  border: none;
  border-radius: 50%;
  display: grid;
  place-items: center;
  background: var(--color-muted);
  color: #fff;
  opacity: 0;
  transition:
    opacity 0.15s,
    background 0.15s;
}
.attachment-card:hover .attachment-remove,
.attachment-card:focus-within .attachment-remove {
  opacity: 1;
}
.attachment-remove:hover {
  filter: brightness(0.92);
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
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  padding: 8px 12px;
  background: rgba(17, 24, 39, 0.88);
  color: #fff;
  font-size: 12px;
  text-align: center;
}
.capture-hint button {
  border: 1px solid rgba(255, 255, 255, 0.4);
  border-radius: 10px;
  padding: 1px 8px;
  background: transparent;
  color: #fff;
  font-size: 11px;
}
.capture-hint button:hover {
  background: rgba(255, 255, 255, 0.16);
}
.capture-hint.loading {
  background: rgba(17, 24, 39, 0.94);
}
.capture-loading-tip {
  position: absolute;
  inset: 0;
  z-index: 30;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  padding: 44px 0 0 44px;
  background: rgba(17, 24, 39, 0.45);
  color: #fff;
  font-size: 12px;
  font-weight: 500;
  cursor: wait;
}
.ocr-result {
  flex-shrink: 0;
  max-height: 45%;
  display: flex;
  flex-direction: column;
  margin: 0 10px 6px;
  padding: 10px 12px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  background: var(--color-surface);
  box-shadow: 0 -2px 10px rgba(0, 0, 0, 0.08);
  overflow-y: auto;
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
.ocr-source {
  margin-bottom: 6px;
  font-size: 11px;
  color: var(--color-muted);
}
.ocr-source summary {
  cursor: pointer;
  user-select: none;
}
.ocr-source pre {
  margin-top: 4px;
  padding: 6px 8px;
  border-radius: 6px;
  background: var(--color-bg);
  font-size: 11px;
  line-height: 1.5;
  color: var(--color-muted);
}
.capture-error-popup {
  flex-shrink: 0;
  margin: 10px 10px 0;
  padding: 10px;
  border: 1px solid var(--color-danger);
  border-radius: var(--radius-sm);
  background: var(--color-surface);
  color: var(--color-danger);
  box-shadow: 0 2px 10px rgba(0, 0, 0, 0.06);
}
.capture-error-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 4px;
  font-size: 12px;
  font-weight: 600;
}
.capture-error-head button {
  border: none;
  background: transparent;
  color: inherit;
  font-size: 11px;
  cursor: pointer;
}
.capture-error-text {
  font-size: 12px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
}
.confirm-overlay {
  position: absolute;
  inset: 0;
  z-index: 40;
  display: grid;
  place-items: center;
  padding: 16px;
  background: rgba(17, 24, 39, 0.35);
}
.confirm-dialog {
  width: 100%;
  max-width: 340px;
  max-height: 80%;
  display: flex;
  flex-direction: column;
  padding: 14px;
  border-radius: 10px;
  background: var(--color-surface);
  box-shadow: 0 12px 32px rgba(0, 0, 0, 0.18);
}
.confirm-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 13px;
  color: var(--color-text);
}
.confirm-close {
  border: none;
  background: transparent;
  color: var(--color-muted);
  padding: 2px;
}
.confirm-tip {
  margin: 6px 0 10px;
  font-size: 11px;
  color: var(--color-muted);
}
.confirm-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: 200px;
  overflow-y: auto;
}
.confirm-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 8px;
  border: 1px solid var(--color-border);
  border-radius: 6px;
  background: var(--color-bg);
}
.confirm-item-text {
  flex: 1;
  min-width: 0;
}
.confirm-item-remove {
  border: none;
  background: transparent;
  color: var(--color-muted);
  padding: 2px;
}
.confirm-item-remove:hover {
  color: var(--color-danger);
}
.confirm-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 14px;
}
.confirm-cancel,
.confirm-ok {
  padding: 5px 12px;
  border-radius: 14px;
  font-size: 11px;
}
.confirm-cancel {
  border: 1px solid var(--color-border);
  background: var(--color-surface);
  color: var(--color-text);
}
.confirm-ok {
  border: none;
  background: var(--color-primary);
  color: #fff;
}
.confirm-ok:hover {
  background: var(--color-primary-dark);
}
</style>
