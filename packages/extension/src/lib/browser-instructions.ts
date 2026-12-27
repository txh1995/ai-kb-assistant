import type { BrowserStep } from './browser-agent';

const SPLIT_PATTERN =
  /(?:\r?\n+|；|;|然后|接着|并且|并(?=\s*(?:点击|单击|点一下|点|按|输入|填写|填入|选择|选中|悬停|移到|回车|滚动|滑动|下滑|上滑|打开|访问|前往|返回|等待|提取|获取|读取)))/u;
const SPLIT_RE = new RegExp(SPLIT_PATTERN.source, 'gu');
const QUOTE_PAIRS: Record<string, string> = {
  '"': '"',
  "'": "'",
  '「': '」',
  '“': '”',
  '《': '》',
};
const KEY_ALIASES = new Set([
  '回车', '回车键', '换行', '确定', '空格', '空格键', '上', '下', '左', '右',
  '退格', '退格键', '删除', '删除键', '制表',
]);
const KEY_NAMES = new Set([
  'enter', 'tab', 'escape', 'esc', 'backspace', 'delete', 'space', 'home', 'end',
  'pageup', 'pagedown', 'insert', 'up', 'down', 'left', 'right', 'arrowup',
  'arrowdown', 'arrowleft', 'arrowright', 'ctrl', 'control', 'shift', 'alt', 'meta',
]);

/** 判断文本是否像单个按键，避免把「按登录按钮」误判成按键操作。 */
function isKnownKey(value: string): boolean {
  if (KEY_ALIASES.has(value)) return true;
  if (value.length === 1) return /[\w\s]/.test(value);
  const lowered = value.toLowerCase();
  return KEY_NAMES.has(lowered) || /^f(?:[1-9]|1[0-2])$/.test(lowered);
}

/** 按动作连接词切分步骤，忽略引号内的「并」「然后」等字样。 */
function splitInstructions(input: string): string[] {
  const parts: string[] = [];
  let start = 0;
  let quoteEnd = '';
  for (let i = 0; i < input.length; i += 1) {
    const ch = input[i];
    if (quoteEnd) {
      if (ch === quoteEnd) quoteEnd = '';
      continue;
    }
    if (QUOTE_PAIRS[ch]) {
      quoteEnd = QUOTE_PAIRS[ch];
      continue;
    }
    SPLIT_RE.lastIndex = i;
    const match = SPLIT_RE.exec(input);
    if (match && match.index === i) {
      const segment = input.slice(start, i);
      if (segment.trim()) parts.push(segment);
      start = i + match[0].length;
      i = start - 1;
    }
  }
  const tail = input.slice(start);
  if (tail.trim()) parts.push(tail);
  return parts;
}

function cleanSegment(value: string): string {
  return value
    .trim()
    .replace(/^[,，、。.]+|[,，、。.]+$/gu, '')
    .replace(/^(?:请|帮我|麻烦|我要|我想)\s*/u, '')
    .trim();
}

function looksLikeUrl(value: string): boolean {
  const trimmed = value.trim();
  return /^https?:\/\//i.test(trimmed) || /^www\./i.test(trimmed) || /^[\w-]+(?:\.[\w-]+)+(?:\/\S*)?$/u.test(trimmed);
}

function parseSegment(raw: string): BrowserStep | null {
  const segment = cleanSegment(raw);
  if (!segment) return null;

  const backMatch = /^(?:返回上一页|回上一页|后退|返回)$/u.exec(segment);
  if (backMatch) {
    return { action: 'back', reason: '返回上一页' };
  }

  const enterMatch = /^(?:回车|按下回车|按回车|确认输入)$/u.exec(segment);
  if (enterMatch) {
    return { action: 'press', value: 'Enter', reason: '按下回车键' };
  }

  const pressMatch = /^(?:按(?:下)?|敲)\s*(.+)$/u.exec(segment);
  if (pressMatch) {
    const key = pressMatch[1]
      .trim()
      .replace(/^["'“”「」]+|["'“”「」]+$/gu, '');
    // 不是按键名时继续向下匹配「按 XXX」的点击写法
    if (key && isKnownKey(key)) {
      return { action: 'press', value: key, reason: `按下按键：${key}` };
    }
  }

  const hoverMatch = /^(?:悬停|移到|移动到|指到)(?:在|到)?\s*(.+)$/u.exec(segment);
  if (hoverMatch) {
    const target = hoverMatch[1].trim().replace(/^["'“”「」]+|["'“”「」]+$/gu, '');
    if (!target) return null;
    return { action: 'hover', text: target, reason: `悬停在：${target}` };
  }

  const selectInMatch =
    /^(?:在|向|往|把)\s*(.+?)\s*(?:下拉框|下拉菜单|下拉列表|选择框)?\s*(?:中|里|内)?\s*(?:选择|选中|下拉选择)\s*[:：]?\s*(.+)$/u.exec(
      segment,
    );
  if (selectInMatch) {
    const rawField = selectInMatch[1].trim();
    const field =
      rawField.replace(/(下拉框|下拉菜单|下拉列表|选择框)$/u, '').trim() || rawField;
    const option = selectInMatch[2].trim().replace(/^["'“”「」]+|["'“”「」]+$/gu, '');
    if (!option) return null;
    return { action: 'select', text: field, value: option, reason: `在「${field}」选择：${option}` };
  }

  const selectMatch = /^(?:选择|选中|下拉选择)\s*(.+)$/u.exec(segment);
  if (selectMatch) {
    const raw = selectMatch[1].trim().replace(/^["'“”「」]+|["'“”「」]+$/gu, '');
    if (!raw) return null;
    const parts = raw.split(/\s*(?:为|成|选项|：|:|->)\s*|\s+/u).filter(Boolean);
    if (parts.length >= 2) {
      const field = parts[0].replace(/(下拉框|下拉菜单|下拉列表|选择框)$/u, '').trim() || parts[0];
      const option = parts.slice(1).join(' ');
      return { action: 'select', text: field, value: option, reason: `在「${field}」选择：${option}` };
    }
    return { action: 'select', value: raw, reason: `选择选项：${raw}` };
  }

  const waitMatch = /^(?:等待|等)\s*(\d+(?:\.\d+)?)\s*(秒|毫秒|s|ms)?$/iu.exec(segment);
  if (waitMatch) {
    const amount = Number.parseFloat(waitMatch[1]);
    const unit = (waitMatch[2] ?? '秒').toLowerCase();
    const ms = Math.round(unit.startsWith('ms') || unit.includes('毫秒') ? amount : amount * 1000);
    return { action: 'wait', text: String(ms), reason: `等待 ${ms} 毫秒` };
  }

  if (
    /^(?:提取|获取|读取|抓取)(?:当前)?(?:页面)?(?:文字|文本|内容|正文)$/u.test(segment) ||
    /^(?:提取|获取|读取|抓取)页面$/u.test(segment)
  ) {
    return { action: 'extract', reason: '提取页面文本' };
  }

  const navigateMatch = /^(?:打开|访问|前往|进入|跳转到?|去)\s*(.+)$/u.exec(segment);
  if (navigateMatch) {
    const target = navigateMatch[1].trim().replace(/^["'“”「」]+|["'“”「」]+$/gu, '');
    if (!looksLikeUrl(target)) return null;
    return {
      action: 'navigate',
      url: /^https?:\/\//i.test(target) ? target : `https://${target}`,
      reason: `打开页面：${target}`,
    };
  }

  const scrollMatch = /^(?:把页面)?(?:向)?(上|下|左|右)?(?:滚动|滑动|滚|滑)(?:到|至)?(.*)$/u.exec(segment);
  if (scrollMatch) {
    const dirWord = `${scrollMatch[1] ?? ''}${scrollMatch[2] ?? ''}`;
    let direction = 'down';
    if (dirWord.includes('上') || dirWord.includes('顶')) {
      direction = dirWord.includes('顶') ? 'top' : 'up';
    } else if (dirWord.includes('下') || dirWord.includes('底')) {
      direction = dirWord.includes('底') ? 'bottom' : 'down';
    }
    return { action: 'scroll', text: direction, reason: `滚动页面（${direction}）` };
  }

  const inputInMatch =
    /^(?:在|向|往)?\s*(.+?)\s*(?:中|里|内)?\s*(?:输入|填写|填入)\s*[:：]?\s*(.*)$/u.exec(segment);
  if (inputInMatch && !/^(?:输入|填写|填入)/u.test(segment)) {
    const rawField = inputInMatch[1].trim();
    const field =
      rawField.replace(/(输入框|文本框|搜索框|搜索栏|框|栏)$/u, '').trim() || rawField;
    const value = inputInMatch[2].trim().replace(/^["'“”「」]+|["'“”「」]+$/gu, '');
    if (!value) return null;
    return {
      action: 'input',
      text: field,
      value,
      reason: `在「${field}」输入：${value}`,
    };
  }

  const plainInputMatch = /^(?:输入|填写|填入)\s*[:：]?\s*(.+)$/u.exec(segment);
  if (plainInputMatch) {
    const value = plainInputMatch[1].trim().replace(/^["'“”「」]+|["'“”「」]+$/gu, '');
    if (!value) return null;
    return { action: 'input', value, reason: `输入内容：${value}` };
  }

  const clickMatch = /^(?:点击|单击|点一下|点按|点|按)\s*(.+)$/u.exec(segment);
  if (clickMatch) {
    const target = clickMatch[1]
      .trim()
      .replace(/^["'“”「」]+|["'“”「」]+$/gu, '')
      .replace(/^(?:页面上的|页面中的|这个|那个)\s*/u, '')
      .trim();
    if (!target) return null;
    return { action: 'click', text: target, reason: `点击：${target}` };
  }

  return null;
}

/** 把用户输入的直接操作步骤解析为可执行动作；包含无法识别的描述时返回 null 交给模型规划。 */
export function parseBrowserInstructions(input: string): BrowserStep[] | null {
  const segments = splitInstructions(input)
    .map((item) => item.trim())
    .filter(Boolean);
  if (!segments.length || segments.length > 12) return null;
  const steps: BrowserStep[] = [];
  for (const segment of segments) {
    const step = parseSegment(segment);
    if (!step) return null;
    steps.push(step);
  }
  return steps;
}
