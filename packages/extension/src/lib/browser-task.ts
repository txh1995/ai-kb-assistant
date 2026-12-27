import type {
  BrowserPageSnapshot,
  BrowserPlan,
  BrowserStep,
  BrowserStepResult,
} from './browser-agent';
import { parseBrowserInstructions } from './browser-instructions';

export type BrowserStepStatus = 'pending' | 'running' | 'confirm' | 'done' | 'failed' | 'skipped';
export type BrowserTaskStatus = 'planning' | 'running' | 'confirm' | 'done' | 'cancelled' | 'failed';

export interface BrowserTaskStep extends BrowserStep {
  status: BrowserStepStatus;
  message: string;
}

export interface BrowserTaskState {
  summary: string;
  steps: BrowserTaskStep[];
  status: BrowserTaskStatus;
  message: string;
  error: string;
  canResume: boolean;
}

export interface BrowserTaskDeps {
  getActiveTabInfo(): Promise<{ tabId: number; url: string }>;
  snapshotActiveTab(): Promise<{ tabId: number; snapshot: BrowserPageSnapshot }>;
  snapshotTab(tabId: number): Promise<BrowserPageSnapshot>;
  executeBrowserStep(tabId: number, step: BrowserStep): Promise<BrowserStepResult>;
  abortBrowserStep(tabId: number): Promise<void>;
  clearPageMarks(tabId: number): Promise<void>;
  waitForTabNavigation(
    tabId: number,
    previousUrl: string,
  ): Promise<{ navigated: boolean; url: string }>;
  waitForTabReady(tabId: number, previousUrl?: string): Promise<{ url: string }>;
  plan(task: string, snapshot: BrowserPageSnapshot): Promise<BrowserPlan>;
  cancelPlan(): void;
  onState(state: BrowserTaskState | null): void;
}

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

function stepLabel(step: BrowserStep): string {
  if (step.reason) return step.reason;
  switch (step.action) {
    case 'click':
      return `点击：${step.text ?? '页面元素'}`;
    case 'input':
      return `输入：${step.value ?? ''}`;
    case 'select':
      return `选择：${step.value ?? ''}`;
    case 'hover':
      return `悬停：${step.text ?? ''}`;
    case 'press':
      return `按键：${step.value ?? ''}`;
    case 'scroll':
      return `滚动页面：${step.text ?? ''}`;
    case 'navigate':
      return `打开：${step.url ?? ''}`;
    case 'back':
      return '返回上一页';
    case 'wait':
      return `等待 ${step.text ?? ''} 毫秒`;
    case 'extract':
      return '提取页面文本';
    default:
      return step.action;
  }
}

const STEP_STATUS_LABELS: Record<BrowserStepStatus, string> = {
  pending: '未执行',
  running: '执行中',
  confirm: '待确认',
  done: '已完成',
  failed: '失败',
  skipped: '已跳过',
};

function formatCompletedSteps(steps: BrowserTaskStep[]): string {
  return steps
    .map((step, index) => {
      const status = STEP_STATUS_LABELS[step.status] ?? step.status;
      const detail = step.message ? ` - ${step.message.slice(0, 120)}` : '';
      return `${index + 1}. ${stepLabel(step)}（${status}）${detail}`;
    })
    .join('\n');
}

/** 判断步骤是否需要用户确认：敏感关键词，或可能提交表单的回车。 */
export function isSensitiveStep(step: BrowserStep, prevStep?: BrowserStep): boolean {
  if (step.sensitive) return true;
  if (step.action === 'press' && /^(?:Enter|回车)$/i.test((step.value ?? '').trim())) {
    const context = `${prevStep?.target ?? ''} ${prevStep?.text ?? ''} ${prevStep?.reason ?? ''}`;
    return !/搜索|查找|查询|search/i.test(context);
  }
  const text = `${step.reason ?? ''} ${step.text ?? ''} ${step.value ?? ''} ${step.url ?? ''}`;
  return SENSITIVE_WORDS.some((word) => text.includes(word));
}

function emptyState(): BrowserTaskState {
  return {
    summary: '',
    steps: [],
    status: 'planning',
    message: '',
    error: '',
    canResume: false,
  };
}

const ACTIVE_STATUSES: BrowserTaskStatus[] = ['planning', 'running', 'confirm'];
const MAX_REPLANS = 2;
const MAX_RECOVERIES = 2;
const DIRECT_RETRY_DELAY_MS = 300;

/**
 * 浏览器控制任务的单一状态机：集中管理任务代次（取消）、确认、步骤执行、导航检测与跨页重规划。
 * 所有外部能力通过 deps 注入，便于在真实扩展和单元测试中复用。
 */
export class BrowserTaskController {
  private epoch = 0;
  private activeTabId: number | null = null;
  private original = '';
  private extracted = '';
  private confirmResolve: ((approved: boolean) => void) | null = null;
  private state: BrowserTaskState | null = null;

  constructor(private readonly deps: BrowserTaskDeps) {}

  isRunning(): boolean {
    return Boolean(this.state && ACTIVE_STATUSES.includes(this.state.status));
  }

  async start(
    input: string,
    resumeContext?: { steps: BrowserTaskStep[]; extracted: string },
  ): Promise<void> {
    const content = input.trim();
    if (!content || this.isRunning()) return;
    this.original = content;
    this.extracted = resumeContext?.extracted ?? '';
    const epoch = ++this.epoch;
    this.activeTabId = null;
    this.publish({
      summary: '',
      steps: [],
      status: 'planning',
      message: '正在读取当前页面并规划操作步骤…',
      error: '',
      canResume: false,
    });
    try {
      const directSteps = resumeContext ? null : parseBrowserInstructions(content);
      const isDirect = Boolean(directSteps);
      let steps: BrowserStep[];
      let summary: string;
      let tabId: number;
      let pageUrl: string;
      if (directSteps) {
        const info = await this.deps.getActiveTabInfo();
        if (epoch !== this.epoch) return;
        tabId = info.tabId;
        pageUrl = info.url;
        steps = directSteps;
        summary = `已按输入步骤直接执行（共 ${directSteps.length} 步）`;
      } else {
        const snap = await this.deps.snapshotActiveTab();
        if (epoch !== this.epoch) return;
        tabId = snap.tabId;
        pageUrl = snap.snapshot.url;
        const planTask = resumeContext ? this.buildResumePrompt(content, resumeContext) : content;
        const plan = await this.deps.plan(planTask, snap.snapshot);
        if (epoch !== this.epoch) return;
        steps = plan.steps ?? [];
        summary = plan.summary || '';
      }
      this.activeTabId = tabId;
      const initialSteps: BrowserTaskStep[] = steps.map((step) => ({
        ...step,
        status: 'pending',
        message: '',
      }));
      this.patch({ summary, steps: initialSteps });
      if (!initialSteps.length) {
        this.patch({
          status: 'done',
          message: summary || '模型未返回可执行步骤，请补充更具体的任务描述',
        });
        this.releaseTab();
        return;
      }
      this.patch({ status: 'running', message: `共 ${initialSteps.length} 步，开始执行` });
      await this.executeLoop(epoch, tabId, content, pageUrl, isDirect);
    } catch (e) {
      if (epoch !== this.epoch) return;
      this.fail((e as Error).message || '浏览器任务执行失败，请稍后重试');
    }
  }

  confirm(approved: boolean): void {
    const resolve = this.confirmResolve;
    this.confirmResolve = null;
    resolve?.(approved);
  }

  /** 停止当前任务：使旧流程失效，中止在途步骤与规划请求，并取消待确认步骤。 */
  cancel(): void {
    this.epoch += 1;
    const tabId = this.activeTabId;
    this.activeTabId = null;
    this.deps.cancelPlan();
    if (tabId != null) {
      void this.deps.abortBrowserStep(tabId);
      void this.deps.clearPageMarks(tabId).catch(() => undefined);
    }
    const resolve = this.confirmResolve;
    this.confirmResolve = null;
    resolve?.(false);
    if (!this.state || !ACTIVE_STATUSES.includes(this.state.status)) {
      if (this.state) this.patch({ canResume: false });
      return;
    }
    const steps = this.state.steps.map((step) =>
      step.status === 'pending' || step.status === 'confirm' || step.status === 'running'
        ? { ...step, status: 'skipped' as const, message: step.message || '已停止' }
        : step,
    );
    this.patch({ steps, status: 'cancelled', message: '已停止执行浏览器任务', canResume: false });
  }

  /** 重规划次数用尽后，带上已完成步骤与提取内容，从当前页面重新规划并继续。 */
  resume(): void {
    if (!this.original || this.isRunning() || !this.state) return;
    const doneSteps = this.state.steps.filter((step) => step.status === 'done');
    void this.start(this.original, { steps: doneSteps, extracted: this.extracted });
  }

  close(): void {
    this.cancel();
    this.original = '';
    this.extracted = '';
    this.activeTabId = null;
    this.epoch += 1;
    this.state = null;
    this.deps.onState(null);
  }

  private publish(state: BrowserTaskState): void {
    this.state = state;
    this.deps.onState(state);
  }

  private patch(patch: Partial<BrowserTaskState>): void {
    if (!this.state) return;
    this.publish({ ...this.state, ...patch });
  }

  private patchStep(index: number, patch: Partial<BrowserTaskStep>): void {
    if (!this.state) return;
    this.patch({
      steps: this.state.steps.map((step, i) => (i === index ? { ...step, ...patch } : step)),
    });
  }

  private fail(message: string): void {
    const tabId = this.activeTabId;
    this.activeTabId = null;
    if (tabId != null) void this.deps.clearPageMarks(tabId).catch(() => undefined);
    if (!this.state) {
      this.publish({ ...emptyState(), status: 'failed', message, error: message });
      return;
    }
    const runningIndex = this.state.steps.findIndex((step) => step.status === 'running');
    const steps =
      runningIndex >= 0
        ? this.state.steps.map((step, index) =>
            index === runningIndex
              ? { ...step, status: 'failed' as const, message: step.message || message }
              : step,
          )
        : this.state.steps;
    this.patch({ steps, status: 'failed', message, error: message, canResume: false });
  }

  /** 释放当前绑定的标签页并清理页面上残留的快照标记。 */
  private releaseTab(): void {
    const tabId = this.activeTabId;
    this.activeTabId = null;
    if (tabId != null) void this.deps.clearPageMarks(tabId).catch(() => undefined);
  }

  private sleep(ms: number): Promise<void> {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  private buildResumePrompt(
    originalTask: string,
    resumeContext: { steps: BrowserTaskStep[]; extracted: string },
    failure = '',
  ): string {
    const doneText = formatCompletedSteps(resumeContext.steps);
    const extractedText = resumeContext.extracted
      ? `\n\n已提取内容：\n${resumeContext.extracted.slice(0, 1200)}`
      : '';
    const failureText = failure
      ? `\n\n当前步骤执行失败：${failure}。请基于最新页面调整步骤，避免重复失败。`
      : '';
    return `原始任务：${originalTask}\n\n已完成步骤：\n${doneText}${extractedText}${failureText}\n\n请基于当前页面继续完成剩余任务，不要重复已完成的操作，只输出剩余步骤。`;
  }

  private async replanSteps(
    originalTask: string,
    completedSteps: BrowserTaskStep[],
    tabId: number,
    failure = '',
  ): Promise<{ steps: BrowserStep[]; summary: string } | null> {
    try {
      const snapshot = await this.deps.snapshotTab(tabId);
      const planTask = this.buildResumePrompt(
        originalTask,
        { steps: completedSteps, extracted: this.extracted },
        failure,
      );
      const plan = await this.deps.plan(planTask, snapshot);
      return { steps: plan.steps ?? [], summary: plan.summary || '' };
    } catch {
      return null;
    }
  }

  private async executeLoop(
    epoch: number,
    tabId: number,
    originalTask: string,
    initialUrl: string,
    isDirect: boolean,
  ): Promise<void> {
    let pageUrl = initialUrl;
    let replanCount = 0;
    let recoveryCount = 0;
    const directRetried = new Set<number>();
    for (let i = 0; i < this.state!.steps.length; i += 1) {
      if (epoch !== this.epoch || !this.state) return;
      const step = this.state.steps[i];
      if (isSensitiveStep(step, i > 0 ? this.state.steps[i - 1] : undefined)) {
        this.patchStep(i, { status: 'confirm' });
        this.patch({
          status: 'confirm',
          message: `第 ${i + 1} 步涉及敏感操作，请确认后继续`,
        });
        const approved = await new Promise<boolean>((resolve) => {
          this.confirmResolve = resolve;
        });
        this.confirmResolve = null;
        if (epoch !== this.epoch) return;
        if (!approved) {
          const steps = this.state.steps.map((item, index) => {
            if (index === i) return { ...item, status: 'skipped' as const, message: '用户已取消' };
            if (index > i) return { ...item, status: 'skipped' as const };
            return item;
          });
          this.patch({ steps, status: 'cancelled', message: '已取消敏感操作，任务中止' });
          this.releaseTab();
          return;
        }
        this.patchStep(i, { sensitive: true });
      }

      this.patchStep(i, { status: 'running' });
      this.patch({
        status: 'running',
        message: `正在执行第 ${i + 1}/${this.state.steps.length} 步…`,
      });
      // 确认后 state 中的步骤对象已更新（sensitive: true），必须重新读取再执行
      const executable = this.state.steps[i];
      const result = await this.deps.executeBrowserStep(tabId, executable);
      if (epoch !== this.epoch || !this.state) return;
      if (!result.ok) {
        const error = result.error ?? '执行失败';
        if (isDirect && !directRetried.has(i)) {
          // 直接指令不重新规划，等待短暂渲染后重试同一步骤一次
          directRetried.add(i);
          this.patchStep(i, { status: 'pending', message: '' });
          this.patch({ message: `第 ${i + 1} 步暂未成功（${error}），稍后重试一次…` });
          await this.sleep(DIRECT_RETRY_DELAY_MS);
          if (epoch !== this.epoch) return;
          i -= 1;
          continue;
        }
        if (!isDirect && recoveryCount < MAX_RECOVERIES) {
          recoveryCount += 1;
          this.patchStep(i, { status: 'failed', message: error });
          const replanned = await this.replanSteps(
            originalTask,
            this.state.steps.slice(0, i + 1),
            tabId,
            error,
          );
          if (epoch !== this.epoch || !this.state) return;
          if (replanned && replanned.steps.length) {
            const remaining = replanned.steps.map((item) => ({
              ...item,
              status: 'pending' as const,
              message: '',
            }));
            this.patch({
              steps: [...this.state.steps.slice(0, i + 1), ...remaining],
              status: 'running',
              message: `第 ${i + 1} 步失败，已重新规划后续 ${remaining.length} 步`,
            });
            continue;
          }
        }
        this.patchStep(i, { status: 'failed', message: error });
        this.fail(`第 ${i + 1} 步执行失败：${error}。建议检查页面状态或刷新后重试`);
        return;
      }
      this.patchStep(i, { status: 'done', message: result.message ?? '完成' });
      if (result.text) {
        this.extracted = this.extracted ? `${this.extracted}\n\n${result.text}` : result.text;
      }

      const explicitNavigation = executable.action === 'navigate' || executable.action === 'back';
      let isNavigation = Boolean(result.navigated) || explicitNavigation;
      let destination = result.url || '';
      if (!isNavigation && executable.action === 'click') {
        if (result.url && result.url !== pageUrl) {
          isNavigation = true;
          destination = result.url;
        } else if (result.maybeNavigated) {
          const detection = await this.deps.waitForTabNavigation(tabId, pageUrl);
          if (epoch !== this.epoch) return;
          if (detection.navigated) {
            isNavigation = true;
            destination = detection.url || destination;
          }
        }
      }
      if (!isNavigation) continue;
      const ready = await this.deps.waitForTabReady(tabId, pageUrl);
      if (epoch !== this.epoch || !this.state) return;
      pageUrl = ready.url || destination || pageUrl;
      if (isDirect || i + 1 >= this.state.steps.length) continue;

      if (replanCount >= MAX_REPLANS) {
        const steps = this.state.steps.map((item, index) =>
          index > i
            ? {
                ...item,
                status: 'skipped' as const,
                message: '页面多次变化，已超出自动重规划次数',
              }
            : item,
        );
        this.releaseTab();
        this.patch({
          steps,
          status: 'cancelled',
          message: '页面多次跳转，已停止后续步骤，可点击下方按钮重新规划继续',
          canResume: true,
        });
        return;
      }
      replanCount += 1;
      const replanned = await this.replanSteps(
        originalTask,
        this.state.steps.slice(0, i + 1),
        tabId,
      );
      if (epoch !== this.epoch || !this.state) return;
      if (replanned === null) {
        const steps = this.state.steps.map((item, index) =>
          index > i
            ? { ...item, status: 'skipped' as const, message: '页面已变化，无法重新规划' }
            : item,
        );
        this.releaseTab();
        this.patch({
          steps,
          status: 'cancelled',
          message: '页面已变化且重新规划失败，已停止后续步骤，请重新发起任务',
        });
        return;
      }
      const remaining = replanned.steps.map((item) => ({
        ...item,
        status: 'pending' as const,
        message: '',
      }));
      if (!remaining.length) {
        this.releaseTab();
        this.patch({
          steps: this.state.steps.slice(0, i + 1),
          status: 'done',
          message: replanned.summary || '页面已变化，当前页面无更多可执行步骤',
        });
        return;
      }
      const nextSteps = [...this.state.steps.slice(0, i + 1), ...remaining];
      this.patch({
        steps: nextSteps,
        message: `页面已变化，已重新规划剩余 ${remaining.length} 步`,
      });
    }
    if (epoch !== this.epoch || !this.state) return;
    this.releaseTab();
    this.patch({
      status: 'done',
      message: this.extracted ? `任务已完成，提取内容：\n${this.extracted}` : '任务已完成',
      canResume: false,
    });
  }
}
