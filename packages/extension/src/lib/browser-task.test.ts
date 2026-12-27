import { describe, expect, it, vi } from 'vitest';
import type {
  BrowserPageSnapshot,
  BrowserPlan,
  BrowserStep,
  BrowserStepResult,
} from './browser-agent';
import {
  BrowserTaskController,
  isSensitiveStep,
  type BrowserTaskDeps,
  type BrowserTaskState,
} from './browser-task';

const SNAPSHOT: BrowserPageSnapshot = {
  url: 'https://example.com',
  title: '示例',
  text: '',
  elements: [],
};

function createDeps(overrides: Partial<BrowserTaskDeps> = {}) {
  const states: (BrowserTaskState | null)[] = [];
  const deps: BrowserTaskDeps = {
    getActiveTabInfo: async () => ({ tabId: 1, url: SNAPSHOT.url }),
    snapshotActiveTab: async () => ({ tabId: 1, snapshot: SNAPSHOT }),
    snapshotTab: async () => SNAPSHOT,
    executeBrowserStep: async (): Promise<BrowserStepResult> => ({
      ok: true,
      message: '完成',
    }),
    abortBrowserStep: async () => undefined,
    clearPageMarks: async () => undefined,
    waitForTabNavigation: async (_tabId: number, url: string) => ({
      navigated: false,
      url,
    }),
    waitForTabReady: async (_tabId: number, url = SNAPSHOT.url) => ({ url }),
    plan: async (): Promise<BrowserPlan> => ({ summary: '计划', steps: [] }),
    cancelPlan: () => undefined,
    onState: (state) => {
      states.push(state);
    },
    ...overrides,
  };
  return { deps, states };
}

async function waitFor(predicate: () => boolean): Promise<void> {
  for (let i = 0; i < 50; i += 1) {
    if (predicate()) return;
    await new Promise((resolve) => setTimeout(resolve, 0));
  }
  throw new Error('waitFor timeout');
}

describe('BrowserTaskController', () => {
  it('直接指令在页面跳转后继续执行，不调用模型规划', async () => {
    const plan = vi.fn(async (): Promise<BrowserPlan> => ({ summary: '', steps: [] }));
    const executed: string[] = [];
    const { deps, states } = createDeps({
      plan,
      executeBrowserStep: async (_tabId: number, step: BrowserStep): Promise<BrowserStepResult> => {
        executed.push(step.action);
        return step.action === 'navigate'
          ? { ok: true, message: '正在打开', navigated: true }
          : { ok: true, message: '已点击' };
      },
      waitForTabReady: async () => ({ url: 'https://example.com/next' }),
    });
    const controller = new BrowserTaskController(deps);
    await controller.start('打开 https://example.com\n点击 搜索');
    expect(plan).not.toHaveBeenCalled();
    expect(executed).toEqual(['navigate', 'click']);
    const last = states.at(-1)!;
    expect(last.status).toBe('done');
    expect(last.steps.every((step) => step.status === 'done')).toBe(true);
  });

  it('取消任务会结束待确认步骤并标记后续步骤跳过', async () => {
    const { deps, states } = createDeps();
    const controller = new BrowserTaskController(deps);
    const running = controller.start('点击 提交');
    await waitFor(() => states.at(-1)?.status === 'confirm');
    controller.cancel();
    await running;
    const last = states.at(-1)!;
    expect(last.status).toBe('cancelled');
    expect(last.steps[0].status).toBe('skipped');
  });

  it('步骤失败时保留任务并标记失败步骤', async () => {
    const { deps, states } = createDeps({
      executeBrowserStep: async () => ({ ok: false, error: '未找到要点击的元素' }),
    });
    const controller = new BrowserTaskController(deps);
    await controller.start('点击 搜索');
    const last = states.at(-1)!;
    expect(last.status).toBe('failed');
    expect(last.steps[0].status).toBe('failed');
    expect(last.error).toContain('第 1 步执行失败');
  });

  it('模型计划页面跳转后带已完成步骤重新规划剩余步骤', async () => {
    const planCalls: string[] = [];
    const { deps, states } = createDeps({
      plan: async (task: string): Promise<BrowserPlan> => {
        planCalls.push(task);
        if (planCalls.length === 1) {
          return {
            summary: '初次计划',
            steps: [
              { action: 'navigate', url: 'https://a.example.com', reason: '打开页面' },
              { action: 'click', text: '下一步', reason: '点击下一步' },
            ],
          };
        }
        return {
          summary: '剩余计划',
          steps: [{ action: 'click', text: '完成', reason: '点击完成' }],
        };
      },
      executeBrowserStep: async (_tabId: number, step: BrowserStep): Promise<BrowserStepResult> =>
        step.action === 'navigate'
          ? { ok: true, message: '正在打开', navigated: true }
          : { ok: true, message: '已点击' },
      waitForTabReady: async () => ({ url: 'https://a.example.com' }),
    });
    const controller = new BrowserTaskController(deps);
    await controller.start('帮我打开并继续操作');
    expect(planCalls).toHaveLength(2);
    expect(planCalls[1]).toContain('已完成步骤');
    expect(planCalls[1]).toContain('打开页面');
    expect(planCalls[1]).toContain('正在打开');
    const last = states.at(-1)!;
    expect(last.status).toBe('done');
    expect(last.steps.map((step) => step.reason)).toEqual(['打开页面', '点击完成']);
  });

  it('点击后 URL 变化按 SPA 跳转处理且不再等待导航监听', async () => {
    const waitNavigation = vi.fn(async (_tabId: number, url: string) => ({
      navigated: false,
      url,
    }));
    let planCount = 0;
    const { deps } = createDeps({
      waitForTabNavigation: waitNavigation,
      plan: async (): Promise<BrowserPlan> => {
        planCount += 1;
        if (planCount === 1) {
          return {
            summary: '初次计划',
            steps: [
              { action: 'click', text: '进入', reason: '点击进入' },
              { action: 'click', text: '下一步', reason: '点击下一步' },
            ],
          };
        }
        return { summary: '剩余计划', steps: [] };
      },
      executeBrowserStep: async (_tabId: number, step: BrowserStep): Promise<BrowserStepResult> =>
        step.text === '进入'
          ? { ok: true, message: '已点击', url: 'https://example.com/next' }
          : { ok: true, message: '已点击' },
      waitForTabReady: async () => ({ url: 'https://example.com/next' }),
    });
    const controller = new BrowserTaskController(deps);
    await controller.start('模拟任务');
    expect(waitNavigation).not.toHaveBeenCalled();
    expect(planCount).toBe(2);
  });

  it('确认后的敏感步骤执行时携带 sensitive 标记', async () => {
    const executed: BrowserStep[] = [];
    const { deps, states } = createDeps({
      executeBrowserStep: async (_tabId: number, step: BrowserStep): Promise<BrowserStepResult> => {
        executed.push(step);
        return { ok: true, message: '已填入' };
      },
    });
    const controller = new BrowserTaskController(deps);
    const running = controller.start('在密码框输入 abc');
    await waitFor(() => states.at(-1)?.status === 'confirm');
    controller.confirm(true);
    await running;
    expect(executed).toHaveLength(1);
    expect(executed[0]?.sensitive).toBe(true);
    expect(states.at(-1)?.status).toBe('done');
  });

  it('执行抛出异常时正在执行的步骤标记为失败', async () => {
    const { deps, states } = createDeps({
      executeBrowserStep: async () => {
        throw new Error('消息通道异常');
      },
    });
    const controller = new BrowserTaskController(deps);
    await controller.start('点击 搜索');
    const last = states.at(-1)!;
    expect(last.status).toBe('failed');
    expect(last.steps[0].status).toBe('failed');
    expect(last.error).toContain('消息通道异常');
  });

  it('直接指令步骤失败后会重试一次并成功', async () => {
    let attempts = 0;
    const { deps, states } = createDeps({
      executeBrowserStep: async (): Promise<BrowserStepResult> => {
        attempts += 1;
        return attempts === 1
          ? { ok: false, error: '未找到要点击的元素' }
          : { ok: true, message: '已点击' };
      },
    });
    const controller = new BrowserTaskController(deps);
    await controller.start('点击 搜索');
    expect(attempts).toBe(2);
    expect(states.at(-1)?.status).toBe('done');
  });

  it('模型步骤失败后会重新取快照并重新规划', async () => {
    const planCalls: string[] = [];
    let attempts = 0;
    const { deps, states } = createDeps({
      plan: async (task: string): Promise<BrowserPlan> => {
        planCalls.push(task);
        if (planCalls.length === 1) {
          return {
            summary: '初次计划',
            steps: [{ action: 'click', text: '下一步', reason: '点击下一步' }],
          };
        }
        return {
          summary: '恢复计划',
          steps: [{ action: 'click', text: '完成', reason: '点击完成' }],
        };
      },
      executeBrowserStep: async (): Promise<BrowserStepResult> => {
        attempts += 1;
        return attempts === 1
          ? { ok: false, error: '未找到要点击的元素（下一步）' }
          : { ok: true, message: '已点击' };
      },
    });
    const controller = new BrowserTaskController(deps);
    await controller.start('帮我操作页面上的流程');
    expect(planCalls).toHaveLength(2);
    expect(planCalls[1]).toContain('当前步骤执行失败');
    expect(planCalls[1]).toContain('（失败）');
    const last = states.at(-1)!;
    expect(last.status).toBe('done');
    expect(last.steps.map((step) => step.status)).toEqual(['failed', 'done']);
  });

  it('任务结束后清理页面快照标记', async () => {
    const clearMarks = vi.fn(async () => undefined);
    const { deps } = createDeps({
      clearPageMarks: clearMarks,
    });
    const controller = new BrowserTaskController(deps);
    await controller.start('点击 搜索');
    expect(clearMarks).toHaveBeenCalledWith(1);
  });

  it('pressing Enter confirms except right after a search box input', () => {
    expect(
      isSensitiveStep(
        { action: 'press', value: 'Enter', reason: '按下回车键' },
        { action: 'input', text: '搜索框', value: '报名', reason: '在「搜索」输入：报名' },
      ),
    ).toBe(false);
    expect(
      isSensitiveStep(
        { action: 'press', value: 'Enter', reason: '按下回车键' },
        { action: 'input', text: '密码框', value: 'x', reason: '在「密码」输入：x' },
      ),
    ).toBe(true);
  });
});
