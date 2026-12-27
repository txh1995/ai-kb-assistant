<script setup lang="ts">
import { ref, computed, watch, onMounted, onUnmounted, nextTick, reactive } from 'vue';
import AppHeader from '../../components/AppHeader.vue';
import LeftMenu, { type MenuAction } from '../../components/LeftMenu.vue';
import MessageBubble from '../../components/MessageBubble.vue';
import ModeToggle from '../../components/ModeToggle.vue';
import HistoryList from '../../components/HistoryList.vue';
import AppIcon from '../../components/AppIcon.vue';
import AppErrorAlert from '../../components/AppErrorAlert.vue';
import OptionsPage from '../options/OptionsPage.vue';
import { api } from '../../lib/api';
import { startShortcutListener, type ShortcutBinding } from '../../lib/shortcut-listener';
import { callBackground, streamChat, type CaptureMode } from '../../lib/messaging';
import {
  abortBrowserStep,
  executeBrowserStep,
  getActiveTabInfo,
  snapshotActiveTab,
  snapshotTab,
  startImagePicker,
  waitForTabNavigation,
  waitForTabReady,
  type BrowserStep,
} from '../../lib/browser-agent';
import { parseBrowserInstructions } from '../../lib/browser-instructions';
import {
  clearBrowserModeRequest,
  clearCaptureResult,
  clearPageTranslateRequest,
  clearPendingSelection,
  getBrowserModeRequest,
  getCaptureResult,
  getPageTranslateRequest,
  getPendingSelection,
  getSettings,
  type CaptureResult,
  type PendingSelection,
} from '../../lib/storage';
import type { Message, StreamEvent, Session, ProviderType, Settings } from '@ai-kb-assistant/shared';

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
const browserError = ref('');
const imageEnhanceError = ref('');
let captureProcessingTimer: ReturnType<typeof setTimeout> | null = null;
const chatArea = ref<HTMLElement | null>(null);
const inputEl = ref<HTMLTextAreaElement | null>(null);
const activeCaptureOrigin = ref<'capture' | 'page'>('capture');
let lastSelectionAt = 0;
let lastBrowserModeRequestAt = 0;
let lastPageTranslateAt = 0;
let disconnect: (() => void) | null = null;
let shortcutBindings: ShortcutBinding[] = [];

const captureTitle = computed(() => {
  const origin = captureResult.value?.origin ?? activeCaptureOrigin.value;
  if (origin === 'page') return '翻译整页';
  if (captureResult.value?.mode === 'translate') return '翻译结果';
  if (captureResult.value?.mode === 'prompt') return '提示词';
  return '识别结果';
});
const captureErrorTitle = computed(() => {
  const origin = captureResult.value?.origin ?? activeCaptureOrigin.value;
  if (origin === 'page') return '翻译整页失败';
  const mode = captureResult.value?.mode ?? captureMode.value;
  if (mode === 'translate') return '截图翻译失败';
  if (mode === 'prompt') return '生成提示词失败';
  return '截图提取文字失败';
});
const captureLoadingText = computed(() => {
  if (captureMode.value === 'translate') return '正在翻译…';
  if (captureMode.value === 'prompt') return '正在生成提示词…';
  return '正在识别文字…';
});

type BrowserStepStatus = 'pending' | 'running' | 'confirm' | 'done' | 'failed' | 'skipped';
type BrowserTaskStatus = 'planning' | 'running' | 'confirm' | 'done' | 'cancelled';
interface BrowserTaskStep extends BrowserStep {
  status: BrowserStepStatus;
  message: string;
}
interface BrowserTask {
  summary: string;
  steps: BrowserTaskStep[];
  status: BrowserTaskStatus;
  message: string;
}
const browserTask = ref<BrowserTask | null>(null);
const browserMode = computed(() => activeMenu.value === 'browser' && view.value === 'chat');
const activeModel = ref('');
const activeProvider = ref<ProviderType | undefined>(undefined);
let sendToken = 0;
const browserTaskRunning = computed(() => {
  const status = browserTask.value?.status;
  return status === 'planning' || status === 'running' || status === 'confirm';
});
const browserTaskStatusText = computed(() => {
  const map: Record<BrowserTaskStatus, string> = {
    planning: '规划中',
    running: '执行中',
    confirm: '等待确认',
    done: '已完成',
    cancelled: '已取消',
  };
  return browserTask.value ? map[browserTask.value.status] : '';
});
let browserTaskToken = 0;
let browserActiveTabId: number | null = null;
let browserTaskOriginal = '';
const browserCanResume = ref(false);
let browserConfirmResolve: ((approved: boolean) => void) | null = null;
const SENSITIVE_WORDS = [
  '支付',
  '付款',
  '转账',
  '购买',
  '下单',
  '提交',
  '删除',
  '清空',
  '发送',
  '确认',
  '登录',
  '注册',
  '注销',
  '保存',
  '修改密码',
  '取消订单',
  '同意',
  '授权',
  '密码',
  '银行卡',
  '身份证',
  '验证码',
  '手机号',
  '绑定',
  '支付密码',
];
interface Attachment {
  id: string;
  name: string;
  size: number;
  isImage: boolean;
  thumbnail?: string;
  dataUrl?: string;
  content?: string;
  reading?: boolean;
  readError?: string;
}
const attachmentTasks = new Map<string, Promise<void>>();

const IMAGE_EXTENSIONS = new Set(['PNG', 'JPG', 'JPEG', 'GIF', 'WEBP', 'BMP', 'SVG']);
const TEXT_EXTENSIONS = new Set([
  'TXT',
  'MD',
  'MARKDOWN',
  'JSON',
  'CSV',
  'TSV',
  'LOG',
  'XML',
  'YAML',
  'YML',
  'HTML',
  'HTM',
  'CSS',
  'JS',
  'TS',
  'JSX',
  'TSX',
  'PY',
  'JAVA',
  'C',
  'CPP',
  'CS',
  'GO',
  'RS',
  'SH',
  'SQL',
  'INI',
  'TOML',
  'ENV',
]);
const DOCUMENT_EXTENSIONS = new Set([
  'PDF',
  'DOC',
  'DOCX',
  'XLS',
  'XLSX',
  'XLSM',
  'PPT',
  'PPTX',
  'RTF',
  'ODT',
]);
const MAX_TEXT_ATTACHMENT_CHARS = 60000;
const MAX_IMAGE_ATTACHMENT_BYTES = 4 * 1024 * 1024;
const MAX_DOCUMENT_ATTACHMENT_BYTES = 10 * 1024 * 1024;
const fileInput = ref<HTMLInputElement | null>(null);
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
  if (activeMenu.value === 'browser' || browserTask.value) closeBrowserTask();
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
    }, 200000);
  }
}

function hideCaptureError() {
  captureError.value = '';
}

function showCaptureError(message: string) {
  const reason = message.replace(/^(?:OCR|TRANSLATE)_UNAVAILABLE:\s*/, '').trim();
  captureError.value =
    !reason || !/[\u4e00-\u9fa5]/.test(reason) || /未知错误|Unknown error/i.test(reason)
      ? '接口调用失败，请确认本地后端已启动后重试'
      : reason;
}

async function startCapture(mode: CaptureMode) {
  captureResult.value = null;
  activeCaptureOrigin.value = 'capture';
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
  translatePageToken += 1;
  captureMode.value = null;
  captureStarting.value = false;
  setCaptureProcessing(false);
  hideCaptureError();
  activeMenu.value = 'new';
  await callBackground({ kind: 'cancelCapture' }).catch(() => undefined);
  await callBackground({ kind: 'clearPageTranslations' }).catch(() => undefined);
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

function consumeBrowserModeRequest(timestamp: number | null | undefined) {
  if (!timestamp || timestamp <= lastBrowserModeRequestAt) return;
  lastBrowserModeRequestAt = timestamp;
  view.value = 'chat';
  activeMenu.value = 'browser';
  void clearBrowserModeRequest();
}

/** 翻译整页：按段提取正文，翻译后直接插入对应原文下方。 */
let translatePageToken = 0;
async function translatePage() {
  if (captureProcessing.value) return;
  const token = ++translatePageToken;
  captureResult.value = null;
  hideCaptureError();
  activeCaptureOrigin.value = 'page';
  captureMode.value = 'translate';
  setCaptureProcessing(true);
  try {
    const result = await callBackground<{ count: number; failed?: number }>(
      { kind: 'translatePageInline' },
      120000,
    );
    if (token !== translatePageToken) return;
    const failedText = result.failed ? `，另有 ${result.failed} 批翻译失败` : '';
    captureResult.value = {
      mode: 'translate',
      origin: 'page',
      text: `已在页面中插入 ${result.count} 段译文${failedText}，可点击右下角按钮或按 Esc 关闭整页译文`,
      updatedAt: Date.now(),
    };
  } catch (e) {
    if (token !== translatePageToken) return;
    const message = (e as Error).message || '翻译整页失败，请稍后重试';
    captureResult.value = {
      mode: 'translate',
      origin: 'page',
      text: '',
      error: message,
      updatedAt: Date.now(),
    };
    showCaptureError(message);
  } finally {
    if (token === translatePageToken) {
      setCaptureProcessing(false);
      captureMode.value = null;
    }
  }
}

function consumePageTranslateRequest(timestamp: number | null | undefined) {
  if (!timestamp || timestamp <= lastPageTranslateAt) return;
  lastPageTranslateAt = timestamp;
  view.value = 'chat';
  activeMenu.value = 'translate_page';
  void clearPageTranslateRequest();
  void translatePage();
}

function applyCaptureResult(result: CaptureResult) {
  // 只要收到任何返回（识别结果 / 错误 / 取消 / 处理中），先关闭当前 loading
  setCaptureProcessing(false);
  if (result.capturing) {
    captureMode.value = result.mode;
    activeCaptureOrigin.value = result.origin ?? 'capture';
    captureResult.value = null;
    hideCaptureError();
    return;
  }
  if (result.processing) {
    captureResult.value = null;
    activeCaptureOrigin.value = result.origin ?? 'capture';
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
  if (result.text && !result.origin) {
    const current = input.value.trim();
    input.value = current ? `${current}\n${result.text}` : result.text;
  }
}

async function closeCaptureResult() {
  const origin = captureResult.value?.origin;
  captureResult.value = null;
  hideCaptureError();
  await clearCaptureResult();
  if (origin === 'page') {
    await callBackground({ kind: 'clearPageTranslations' }).catch(() => undefined);
  }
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
  activeModel.value = session.model || activeModel.value;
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

/** 按当前生效的模型配置同步模型名与所属提供商类型。 */
function applyActiveSettings(settings: Settings) {
  activeModel.value = settings.model.model || '';
  const configs = settings.model.configs ?? [];
  const matched =
    configs.find(
      (item) =>
        item.model === settings.model.model &&
        (item.reasoningLevel ?? '') === (settings.model.reasoningLevel ?? ''),
    ) ?? configs.find((item) => item.model === settings.model.model);
  const providers = settings.general.providers;
  const provider =
    providers.find((item) => item.id === matched?.providerId) ?? providers[0];
  activeProvider.value = provider?.type;
}

watch(view, (next) => {
  if (next === 'chat') {
    void getSettings().then((settings) => {
      applyActiveSettings(settings);
    });
  }
});

onMounted(async () => {
  const settings = await getSettings();
  shortcutBindings = settings.shortcuts;
  applyActiveSettings(settings);
  startShortcutListener(() => (view.value === 'settings' ? [] : shortcutBindings));
  deepThinking.value = false;
  webSearch.value = false;
  messages.value = [];
  window.addEventListener('keydown', onGlobalKeydown, true);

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
    if (changes.browserModeRequest) {
      consumeBrowserModeRequest(changes.browserModeRequest.newValue as number | undefined);
    }
    if (changes.pageTranslateRequest) {
      consumePageTranslateRequest(changes.pageTranslateRequest.newValue as number | undefined);
    }
    const updated = changes.settings?.newValue as Settings | undefined;
    if (updated) {
      if (updated.shortcuts) shortcutBindings = updated.shortcuts;
      applyActiveSettings(updated);
    }
  });

  const stored = await getCaptureResult();
  if (stored?.processing) {
    // 15 秒内的处理中结果视为进行中的任务，继续展示 loading；更早的视为残留并清理
    if (Date.now() - stored.updatedAt < 15000) {
      applyCaptureResult(stored);
    } else {
      setCaptureProcessing(false);
      await clearCaptureResult();
    }
  } else if (stored) {
    applyCaptureResult(stored);
  }
  await consumePendingSelection(await getPendingSelection());
  consumeBrowserModeRequest(await getBrowserModeRequest());
  consumePageTranslateRequest(await getPageTranslateRequest());
});

onUnmounted(() => {
  window.removeEventListener('keydown', onGlobalKeydown, true);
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
  activeMenu.value = 'new';
  for (const file of files) void addAttachment(file);
}

function addAttachment(file: File): Promise<void> {
  const extension = getFileExtension(file.name);
  const isImage = IMAGE_EXTENSIONS.has(extension);
  const item: Attachment = reactive({
    id: crypto.randomUUID(),
    name: file.name,
    size: file.size,
    isImage,
    reading: true,
  });
  attachments.value.push(item);
  void scrollAttachmentsToEnd();

  const task = (async () => {
    try {
      if (isImage) {
        if (file.size > MAX_IMAGE_ATTACHMENT_BYTES) {
          item.readError = '图片过大，无法发送给模型';
        } else {
          const dataUrl = await readAsDataUrl(file);
          item.thumbnail = dataUrl;
          item.dataUrl = dataUrl;
        }
      } else if (TEXT_EXTENSIONS.has(extension) || file.type.startsWith('text/')) {
        const text = await file.text();
        item.content = text.slice(0, MAX_TEXT_ATTACHMENT_CHARS);
      } else if (DOCUMENT_EXTENSIONS.has(extension)) {
        if (file.size > MAX_DOCUMENT_ATTACHMENT_BYTES) {
          item.readError = '文件过大，无法上传给模型';
        } else {
          item.dataUrl = await readAsDataUrl(file);
        }
      } else {
        item.readError = '暂不支持读取该文件内容';
      }
    } catch {
      item.readError = '读取文件内容失败';
    } finally {
      item.reading = false;
    }
  })();
  attachmentTasks.set(item.id, task);
  void task.finally(() => attachmentTasks.delete(item.id));
  return task;
}

function removeAttachment(id: string) {
  attachmentTasks.delete(id);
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

function isSensitiveStep(step: BrowserStep, prevStep?: BrowserStep): boolean {
  if (step.sensitive) return true;
  // 回车可能提交表单，需确认；紧跟在搜索框输入后的回车可直接执行
  if (step.action === 'press' && /^(?:Enter|回车)$/i.test((step.value ?? '').trim())) {
    const context = `${prevStep?.target ?? ''} ${prevStep?.text ?? ''} ${prevStep?.reason ?? ''}`;
    return !/搜索|查找|查询|search/i.test(context);
  }
  const text = `${step.reason ?? ''} ${step.text ?? ''} ${step.value ?? ''} ${step.url ?? ''}`;
  return SENSITIVE_WORDS.some((word) => text.includes(word));
}

function browserStepLabel(step: BrowserStep): string {
  if (step.reason) return step.reason;
  switch (step.action) {
    case 'click':
      return '点击页面元素';
    case 'input':
      return step.value ? `输入内容：${step.value}` : '在输入框中输入内容';
    case 'select':
      return step.value ? `选择选项：${step.value}` : '选择下拉选项';
    case 'hover':
      return `悬停在页面元素：${step.text ?? step.target ?? ''}`;
    case 'press':
      return `按下按键：${step.value ?? step.text ?? ''}`;
    case 'scroll':
      return `滚动页面（${step.text ?? 'down'}）`;
    case 'navigate':
      return `打开页面：${step.url ?? step.text ?? ''}`;
    case 'back':
      return '返回上一页';
    case 'wait':
      return `等待 ${step.text ?? '1000'} 毫秒`;
    case 'extract':
      return '提取页面内容';
    default:
      return String(step.action);
  }
}

function confirmBrowserStep(approved: boolean) {
  const resolve = browserConfirmResolve;
  browserConfirmResolve = null;
  resolve?.(approved);
}

function failBrowserTask(message: string) {
  browserTask.value = null;
  browserError.value = message;
  browserActiveTabId = null;
  browserCanResume.value = false;
}

function closeBrowserTask() {
  stopBrowserTask();
  browserTask.value = null;
  browserError.value = '';
}

function stopBrowserTask() {
  browserTaskToken += 1;
  browserCanResume.value = false;
  const tabId = browserActiveTabId;
  browserActiveTabId = null;
  if (tabId != null) void abortBrowserStep(tabId);
  void callBackground({ kind: 'cancelBrowserPlan' }).catch(() => undefined);
  const resolve = browserConfirmResolve;
  browserConfirmResolve = null;
  resolve?.(false);
  const task = browserTask.value;
  if (!task || !['planning', 'running', 'confirm'].includes(task.status)) return;
  for (const step of task.steps) {
    if (step.status === 'pending' || step.status === 'confirm' || step.status === 'running') {
      step.status = 'skipped';
      if (!step.message) step.message = '已停止';
    }
  }
  task.status = 'cancelled';
  task.message = '已停止执行浏览器任务';
}

/** 页面跳转后重新采集任务标签页快照并规划剩余步骤，避免旧页面的元素编号失效。 */
async function replanBrowserSteps(
  originalTask: string,
  completedSteps: BrowserTaskStep[],
  tabId: number,
  extracted: string,
): Promise<{ steps: BrowserStep[]; summary: string } | null> {
  try {
    const snapshot = await snapshotTab(tabId);
    const settings = await getSettings();
    applyActiveSettings(settings);
    const doneText = completedSteps
      .map((step, index) => {
        const status = step.status === 'done' ? '已完成' : step.status;
        const detail = step.message ? ` - ${step.message.slice(0, 120)}` : '';
        return `${index + 1}. ${step.reason || browserStepLabel(step)}（${status}）${detail}`;
      })
      .join('\n');
    const extractedText = extracted ? `\n\n已提取内容：\n${extracted.slice(0, 1200)}` : '';
    const plan = await api.browserPlan({
      task: `原始任务：${originalTask}\n\n已完成步骤：\n${doneText}${extractedText}\n\n请基于当前页面继续完成剩余任务，不要重复已完成的操作，只输出剩余步骤。`,
      page: snapshot,
      model: settings.general.providers.some((p) => p.model === settings.model.model)
        ? settings.model.model
        : '',
      provider: activeProvider.value ?? settings.general.providers[0]?.type,
    });
    return { steps: plan.steps ?? [], summary: plan.summary || '' };
  } catch {
    return null;
  }
}

async function runBrowserTask(textOverride?: string) {
  const content = (textOverride ?? input.value).trim();
  if (!content || browserTaskRunning.value) return;
  browserTaskOriginal = content;
  browserCanResume.value = false;
  const token = ++browserTaskToken;
  error.value = '';
  browserError.value = '';
  if (!textOverride) input.value = '';
  const task = reactive<BrowserTask>({
    summary: '',
    steps: [],
    status: 'planning',
    message: '正在读取当前页面并规划操作步骤…',
  });
  browserTask.value = task;
  await scrollToBottom();

  try {
    const directSteps = parseBrowserInstructions(content);
    let steps: BrowserStep[];
    let summary = '';
    let tabId: number;
    let pageUrl = '';
    if (directSteps) {
      // 直接按用户输入的操作步骤执行，不依赖模型规划
      const activeInfo = await getActiveTabInfo();
      if (token !== browserTaskToken) return;
      tabId = activeInfo.tabId;
      pageUrl = activeInfo.url;
      steps = directSteps;
      summary = `已按输入步骤直接执行（共 ${directSteps.length} 步）`;
    } else {
      const snapshotResult = await snapshotActiveTab();
      tabId = snapshotResult.tabId;
      pageUrl = snapshotResult.snapshot.url;
      if (token !== browserTaskToken) return;
      const settings = await getSettings();
      applyActiveSettings(settings);
      const plan = await api.browserPlan({
        task: content,
        page: snapshotResult.snapshot,
        model: settings.general.providers.some((p) => p.model === settings.model.model)
          ? settings.model.model
          : '',
        provider: activeProvider.value ?? settings.general.providers[0]?.type,
      });
      if (token !== browserTaskToken) return;
      steps = plan.steps ?? [];
      summary = plan.summary || '';
    }
    task.summary = summary;
    task.steps = steps.map((step) => ({
      ...step,
      status: 'pending' as const,
      message: '',
    }));
    browserActiveTabId = tabId;
    if (!task.steps.length) {
      task.status = 'done';
      task.message = summary || '模型未返回可执行步骤，请补充更具体的任务描述';
      await scrollToBottom();
      return;
    }
    task.status = 'running';
    task.message = `共 ${task.steps.length} 步，开始执行`;

    let extracted = '';
    let replanCount = 0;
    for (let i = 0; i < task.steps.length; i += 1) {
      if (token !== browserTaskToken) return;
      const step = task.steps[i];
      if (isSensitiveStep(step, i > 0 ? task.steps[i - 1] : undefined)) {
        step.status = 'confirm';
        task.status = 'confirm';
        task.message = `第 ${i + 1} 步涉及敏感操作，请确认后继续`;
        await scrollToBottom();
        const approved = await new Promise<boolean>((resolve) => {
          browserConfirmResolve = resolve;
        });
        browserConfirmResolve = null;
        if (token !== browserTaskToken) return;
        if (!approved) {
          step.status = 'skipped';
          step.message = '用户已取消';
          for (let j = i + 1; j < task.steps.length; j += 1) {
            task.steps[j].status = 'skipped';
          }
          task.status = 'cancelled';
          task.message = '已取消敏感操作，任务中止';
          return;
        }
        step.sensitive = true;
      }

      step.status = 'running';
      task.status = 'running';
      task.message = `正在执行第 ${i + 1}/${task.steps.length} 步…`;
      await scrollToBottom();
      const result = await executeBrowserStep(tabId, step);
      if (token !== browserTaskToken) return;
      if (!result.ok) {
        step.message = result.error ?? '执行失败';
        failBrowserTask(`第 ${i + 1} 步执行失败：${step.message}。建议检查页面状态或刷新后重试`);
        return;
      }
      step.status = 'done';
      step.message = result.message ?? '完成';
      if (result.text) extracted = extracted ? `${extracted}\n\n${result.text}` : result.text;

      const explicitNavigation = step.action === 'navigate' || step.action === 'back';
      let isNavigation = Boolean(result.navigated) || explicitNavigation;
      let destination = result.url || '';
      if (!isNavigation && step.action === 'click' && result.maybeNavigated) {
        // 点击后等待真实的 URL 变化或整页刷新，避免把 SPA 的 preventDefault 误判成跳转
        const detection = await waitForTabNavigation(tabId, pageUrl);
        if (token !== browserTaskToken) return;
        if (detection.navigated) {
          isNavigation = true;
          destination = detection.url || destination;
        }
      }
      if (isNavigation) {
        if (token !== browserTaskToken) return;
        const ready = await waitForTabReady(tabId, pageUrl);
        if (token !== browserTaskToken) return;
        pageUrl = ready.url || destination || pageUrl;
        if (i + 1 < task.steps.length) {
          if (replanCount >= 2) {
            for (let j = i + 1; j < task.steps.length; j += 1) {
              task.steps[j].status = 'skipped';
              task.steps[j].message = '页面多次变化，已超出自动重规划次数';
            }
            task.status = 'cancelled';
            task.message = '页面多次跳转，已停止后续步骤，可点击下方按钮重新规划继续';
            browserCanResume.value = true;
            await scrollToBottom();
            return;
          }
          replanCount += 1;
          const replanned = await replanBrowserSteps(
            content,
            task.steps.slice(0, i + 1),
            tabId,
            extracted,
          );
          if (token !== browserTaskToken) return;
          if (replanned === null) {
            for (let j = i + 1; j < task.steps.length; j += 1) {
              task.steps[j].status = 'skipped';
              task.steps[j].message = '页面已变化，无法重新规划';
            }
            task.status = 'cancelled';
            task.message = '页面已变化且重新规划失败，已停止后续步骤，请重新发起任务';
            await scrollToBottom();
            return;
          }
          if (!replanned.steps.length) {
            task.steps.splice(i + 1, task.steps.length - i - 1);
            task.status = 'done';
            task.message = replanned.summary || '页面已变化，当前页面无更多可执行步骤';
            browserActiveTabId = null;
            await scrollToBottom();
            return;
          }
          task.steps.splice(
            i + 1,
            task.steps.length - i - 1,
            ...replanned.steps.map((step) => ({
              ...step,
              status: 'pending' as const,
              message: '',
            })),
          );
          task.message = `页面已变化，已重新规划剩余 ${replanned.steps.length} 步`;
          await scrollToBottom();
        }
      }
    }
    task.status = 'done';
    task.message = extracted ? `任务已完成，提取内容：\n${extracted}` : '任务已完成';
    browserActiveTabId = null;
    browserCanResume.value = false;
    await scrollToBottom();
  } catch (e) {
    if (token !== browserTaskToken) return;
    failBrowserTask((e as Error).message || '浏览器任务执行失败，请稍后重试');
  }
}

/** 重规划次数用尽后，按当前页面重新规划并继续原任务。 */
function resumeBrowserTask() {
  if (!browserTaskOriginal) return;
  browserCanResume.value = false;
  void runBrowserTask(browserTaskOriginal);
}

function handleSend() {
  if (activeMenu.value === 'browser' && view.value === 'chat') {
    void runBrowserTask();
    return;
  }
  void send();
}

/** 后台标题生成完成后延迟刷新当前会话标题。 */
function refreshCurrentSessionTitle() {
  const sessionId = currentSession.value?.id;
  if (!sessionId) return;
  window.setTimeout(() => {
    void api
      .listSessions()
      .then((sessions) => {
        const found = sessions.find((item) => item.id === sessionId);
        if (found && currentSession.value?.id === sessionId) {
          currentSession.value = { ...currentSession.value, title: found.title };
        }
      })
      .catch(() => undefined);
  }, 1500);
}

function stopCurrent() {
  if (browserTaskRunning.value) {
    stopBrowserTask();
    return;
  }
  void stop();
}

async function send() {
  const content = input.value.trim();
  if (!content || streaming.value) return;
  error.value = '';
  input.value = '';
  // 等待附件内容读取完成，避免刚选完文件就发送时内容还没读入
  const pendingReads = attachments.value
    .map((item) => attachmentTasks.get(item.id))
    .filter((task): task is Promise<void> => Boolean(task));
  if (pendingReads.length) await Promise.allSettled(pendingReads);

  const sentAttachments = attachments.value.map((item) => ({ ...item }));
  attachments.value = [];
  const attachmentNames = sentAttachments.map((item) => item.name);
  const displayContent = attachmentNames.length
    ? `${content}\n\n[附件] ${attachmentNames.join('、')}`
    : content;

  const userMsg: Message = {
    id: crypto.randomUUID(),
    sessionId: currentSession.value?.id ?? '',
    role: 'user',
    content: displayContent,
    status: 'done',
    createdAt: new Date().toISOString(),
  };
  messages.value.push(userMsg);

  const aiId = crypto.randomUUID();
  const aiMsg = reactive<Message>({
    id: aiId,
    sessionId: currentSession.value?.id ?? '',
    role: 'assistant',
    content: '',
    reasoning: '',
    status: 'streaming',
    createdAt: new Date().toISOString(),
  });
  messages.value.push(aiMsg);
  streaming.value = true;
  const token = ++sendToken;
  await scrollToBottom();

  try {
    const sessionId = await ensureSession(content);
    if (token !== sendToken) return;
    userMsg.sessionId = sessionId;
    aiMsg.sessionId = sessionId;
    const settings = await getSettings();
    applyActiveSettings(settings);
    const activeConfig =
      settings.model.configs.find(
        (item) =>
          item.model === settings.model.model &&
          (item.reasoningLevel ?? '') === (settings.model.reasoningLevel ?? ''),
      ) ?? settings.model.configs.find((item) => item.model === settings.model.model);
    const attachmentPayload = sentAttachments.map((item) => ({
      name: item.name,
      kind: item.isImage
        ? ('image' as const)
        : item.dataUrl
          ? ('file' as const)
          : ('text' as const),
      content: item.isImage
        ? (item.dataUrl ?? '')
        : item.dataUrl
          ? item.dataUrl
          : item.content && item.content.trim()
            ? item.content
            : item.readError
              ? `（${item.readError}）`
              : '（文件内容为空）',
    }));

    disconnect = streamChat(
      {
        kind: 'chat',
        sessionId,
        content,
        deepThinking: deepThinking.value,
        webSearch: webSearch.value,
        model: settings.model.model || activeModel.value,
        provider: activeProvider.value ?? settings.general.providers[0]?.type,
        reasoningLevel: settings.model.reasoningLevel || activeConfig?.reasoningLevel || '',
        contextSize: activeConfig?.contextSize,
        attachments: attachmentPayload,
      },
      (event: StreamEvent) => {
        if (token !== sendToken) return;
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
            if (event.title && currentSession.value) {
              currentSession.value = { ...currentSession.value, title: event.title };
            }
            refreshCurrentSessionTitle();
            break;
        }
        void scrollToBottom();
      },
      (err) => {
        if (token !== sendToken) return;
        error.value = err.message;
        aiMsg.status = 'error';
        streaming.value = false;
      },
    );
  } catch (e) {
    if (token !== sendToken) return;
    error.value = (e as Error).message;
    aiMsg.status = 'error';
    aiMsg.content = `请求失败：${error.value}`;
    streaming.value = false;
  }
}

async function stop() {
  sendToken += 1;
  streaming.value = false;
  const sessionId = currentSession.value?.id;
  disconnect?.();
  disconnect = null;
  messages.value.forEach((m) => {
    if (m.status === 'streaming') m.status = 'stopped';
  });
  if (sessionId) {
    try {
      await api.stop(sessionId);
    } catch {
      /* ignore */
    }
  }
}

async function onMenu(action: MenuAction) {
  if (action === 'new') {
    if (activeMenu.value === 'browser' || browserTask.value) closeBrowserTask();
    newSession();
    view.value = 'chat';
    activeMenu.value = 'new';
    return;
  }
  if (view.value === 'chat' && activeMenu.value === action) {
    // 再次点击同一个菜单项即取消/退出当前模式
    if (action === 'history') {
      view.value = 'chat';
      activeMenu.value = 'new';
      return;
    }
    if (action === 'browser') {
      exitBrowserMode();
      return;
    }
    if (action === 'ocr' || action === 'translate' || action === 'prompt') {
      await cancelCapture();
      return;
    }
    if (action === 'image_enhance') {
      await cancelImageEnhance();
      return;
    }
    if (action === 'translate_page') {
      translatePageToken += 1;
      activeMenu.value = 'new';
      captureMode.value = null;
      setCaptureProcessing(false);
      captureResult.value = null;
      await callBackground({ kind: 'clearPageTranslations' }).catch(() => undefined);
      return;
    }
    if (action === 'upload') {
      openFilePicker();
      return;
    }
  }
  if (action === 'browser') {
    view.value = 'chat';
    activeMenu.value = 'browser';
    return;
  }
  if (action === 'history' && view.value === 'history') {
    view.value = 'chat';
    activeMenu.value = 'new';
    return;
  }
  if (activeMenu.value === 'browser' || browserTask.value) closeBrowserTask();
  else if (browserTaskRunning.value) stopBrowserTask();
  activeMenu.value = action;
  switch (action) {
    case 'history':
      view.value = 'history';
      break;
    case 'ocr':
    case 'translate':
    case 'prompt':
      await startCapture(action);
      break;
    case 'image_enhance':
      view.value = 'chat';
      imageEnhanceError.value = '';
      try {
        await startImagePicker();
      } catch (e) {
        imageEnhanceError.value = (e as Error).message || '无法在当前页面选择图片，请刷新后重试';
      }
      break;
    case 'translate_page':
      view.value = 'chat';
      await translatePage();
      break;
    case 'upload':
      openFilePicker();
      break;
  }
}

function exitBrowserMode() {
  closeBrowserTask();
  activeMenu.value = 'new';
}

function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Enter' && !event.shiftKey) {
    event.preventDefault();
    handleSend();
  }
}

async function cancelImageEnhance() {
  captureResult.value = null;
  imageEnhanceError.value = '';
  if (activeMenu.value === 'image_enhance') activeMenu.value = 'new';
  await callBackground({ kind: 'cancelImagePicker' }).catch(() => undefined);
}

/** 全局 Esc：依次关闭弹窗/取消截图/退出浏览器控制/取消图片选择/关闭结果面板。 */
function onGlobalKeydown(event: KeyboardEvent) {
  if (event.key !== 'Escape' || view.value === 'settings') return;
  let handled = false;
  if (view.value === 'history') {
    view.value = 'chat';
    activeMenu.value = 'new';
    handled = true;
  } else if (captureStarting.value || captureMode.value || captureProcessing.value) {
    void cancelCapture();
    handled = true;
  } else if (activeMenu.value === 'image_enhance') {
    void cancelImageEnhance();
    handled = true;
  } else if (browserMode.value || browserTaskRunning.value || browserTask.value) {
    stopBrowserTask();
    exitBrowserMode();
    handled = true;
  } else if (captureResult.value) {
    void closeCaptureResult();
    activeMenu.value = 'new';
    handled = true;
  } else if (error.value) {
    error.value = '';
    handled = true;
  } else if (browserError.value) {
    browserError.value = '';
    handled = true;
  } else if (imageEnhanceError.value) {
    imageEnhanceError.value = '';
    handled = true;
  }
  if (activeMenu.value !== 'new') {
    activeMenu.value = 'new';
    handled = true;
  }
  if (handled) {
    event.preventDefault();
    event.stopPropagation();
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
      <div v-if="browserMode" class="browser-mode-bar" role="status">
        <span>浏览器控制模式已开启：描述任务后将自动操作当前网页</span>
        <button type="button" @click="exitBrowserMode">关闭</button>
      </div>
      <div class="body">
        <LeftMenu :active="activeMenu" @action="onMenu" />
        <div class="content">
          <HistoryList
            v-if="view === 'history'"
            @select="openHistorySession"
            @deleted="onSessionDeleted"
          />
          <template v-else>
            <AppErrorAlert
              v-if="captureError"
              :title="captureErrorTitle"
              :message="captureError"
              @close="closeCaptureError"
            />
            <AppErrorAlert
              v-if="browserError"
              title="浏览器控制失败"
              :message="browserError"
              @close="browserError = ''"
            />
            <AppErrorAlert
              v-if="imageEnhanceError"
              title="图片高清修复失败"
              :message="imageEnhanceError"
              @close="imageEnhanceError = ''"
            />
            <AppErrorAlert
              v-if="error"
              title="对话出错"
              :message="error"
              @close="error = ''"
            />
            <div ref="chatArea" class="chat-area">
              <template v-if="!messages.length">
                <div class="welcome">
                  <div class="welcome-logo">AI</div>
                  <h2>AI Assistant</h2>
                  <p>{{ WELCOME }}</p>
                </div>
              </template>
              <MessageBubble
                v-for="m in messages"
                :key="m.id"
                :message="m"
                :model="activeModel"
                :provider="activeProvider"
              />
              <div v-if="browserTask" class="browser-task-card">
                <div class="browser-task-head">
                  <strong>浏览器控制任务</strong>
                  <span class="browser-task-status" :class="browserTask.status">
                    <span
                      v-if="
                        browserTask.status === 'planning' || browserTask.status === 'running'
                      "
                      class="loading-spinner small"
                      aria-hidden="true"
                    />
                    {{ browserTaskStatusText }}
                  </span>
                </div>
                <p v-if="browserTask.summary" class="browser-task-summary">
                  {{ browserTask.summary }}
                </p>
                <ol v-if="browserTask.steps.length" class="browser-step-list">
                  <li
                    v-for="(step, index) in browserTask.steps"
                    :key="index"
                    class="browser-step"
                    :class="step.status"
                  >
                    <span class="browser-step-dot" aria-hidden="true" />
                    <div class="browser-step-body">
                      <div class="browser-step-label">
                        {{ index + 1 }}. {{ browserStepLabel(step) }}
                      </div>
                      <div v-if="step.message" class="browser-step-message">
                        {{ step.message }}
                      </div>
                    </div>
                  </li>
                </ol>
                <div v-if="browserTask.status === 'confirm'" class="browser-confirm">
                  <p>该步骤可能涉及支付、提交、删除等敏感操作，确认要继续执行吗？</p>
                  <div class="browser-confirm-actions">
                    <button type="button" class="ghost-btn" @click="confirmBrowserStep(false)">
                      取消
                    </button>
                    <button type="button" class="primary-btn" @click="confirmBrowserStep(true)">
                      确认执行
                    </button>
                  </div>
                </div>
                <p
                  v-if="browserTask.message"
                  class="browser-task-message"
                  :class="browserTask.status"
                >
                  {{ browserTask.message }}
                </p>
                <div v-if="browserCanResume && browserTask.status === 'cancelled'" class="browser-confirm-actions">
                  <button type="button" class="primary-btn" @click="resumeBrowserTask">
                    重新规划并继续
                  </button>
                </div>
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
                <summary>{{ captureResult.origin ? '原文' : '识别原文' }}</summary>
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
                            {{
                              item.reading
                                ? '读取中…'
                                : item.readError || `${getFileExtension(item.name)} ${formatFileSize(item.size)}`
                            }}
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
                  :placeholder="
                    browserMode ? '描述要在当前网页完成的任务…' : '向 AI 提问…'
                  "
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
                      v-if="streaming || browserTaskRunning"
                      class="send-btn stop-btn"
                      v-tooltip="browserTaskRunning ? '停止任务' : '停止生成'"
                      @click="stopCurrent"
                    >
                      <AppIcon name="stop" :size="12" />
                    </button>
                    <button
                      v-else
                      class="send-btn"
                      v-tooltip="browserMode ? '执行任务' : '发送'"
                      :disabled="!input.trim()"
                      @click="handleSend"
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
      <span>{{ captureLoadingText }}</span>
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
/* ---- 浏览器控制模式 ---- */
.browser-mode-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 12px;
  background: var(--color-primary-soft);
  border-bottom: 1px solid var(--color-border);
  color: var(--color-primary-dark);
  font-size: var(--fs-small);
}
.browser-mode-bar button {
  flex-shrink: 0;
  padding: 2px 8px;
  border: 1px solid currentColor;
  border-radius: 10px;
  background: transparent;
  color: inherit;
  font-size: 10px;
}
.browser-mode-bar button:hover {
  background: rgba(43, 165, 93, 0.12);
}
.browser-task-card {
  margin-top: 12px;
  padding: 10px 12px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  background: var(--color-surface-alt);
  font-size: var(--fs-small);
}
.browser-task-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  color: var(--color-text);
}
.browser-task-status {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: var(--color-muted);
  font-size: 11px;
}
.browser-task-status.done {
  color: var(--color-primary);
}
.browser-task-status.cancelled {
  color: var(--color-danger);
}
.browser-task-status.confirm {
  color: var(--color-warn);
}
.browser-task-summary {
  margin: 6px 0 0;
  color: var(--color-text);
  line-height: 1.6;
}
.browser-step-list {
  margin: 8px 0 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.browser-step {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  color: var(--color-text);
  line-height: 1.5;
}
.browser-step-dot {
  flex-shrink: 0;
  width: 8px;
  height: 8px;
  margin-top: 5px;
  border-radius: 50%;
  background: var(--color-border);
}
.browser-step.running .browser-step-dot {
  background: var(--color-primary);
  box-shadow: 0 0 0 3px var(--color-primary-soft);
}
.browser-step.confirm .browser-step-dot {
  background: var(--color-warn);
}
.browser-step.done .browser-step-dot {
  background: var(--color-primary);
}
.browser-step.failed .browser-step-dot {
  background: var(--color-danger);
}
.browser-step.skipped {
  color: var(--color-muted);
}
.browser-step.skipped .browser-step-label {
  text-decoration: line-through;
}
.browser-step-message {
  color: var(--color-muted);
  font-size: 11px;
  word-break: break-word;
}
.browser-step.failed .browser-step-message {
  color: var(--color-danger);
}
.browser-confirm {
  margin-top: 10px;
  padding: 8px 10px;
  border: 1px solid var(--color-warn);
  border-radius: var(--radius-sm);
  background: rgba(217, 119, 6, 0.08);
}
.browser-confirm p {
  margin: 0;
  color: var(--color-warn);
  line-height: 1.5;
}
.browser-confirm-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 8px;
}
.browser-confirm-actions .ghost-btn,
.browser-confirm-actions .primary-btn {
  padding: 4px 12px;
  font-size: 11px;
  border-radius: 14px;
}
.browser-task-message {
  margin: 8px 0 0;
  color: var(--color-muted);
  white-space: pre-wrap;
  word-break: break-word;
  line-height: 1.6;
}
.browser-task-message.done {
  color: var(--color-primary);
}
</style>
