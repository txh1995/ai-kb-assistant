<script setup lang="ts">
import { ref, onMounted } from 'vue';
import AppIcon from '../../components/AppIcon.vue';
import { api } from '../../lib/api';
import { getSettings, saveSettings, resetSettings } from '../../lib/storage';
import { applyTheme } from '../../lib/theme';
import type { Settings, BillingSummary, ProviderConfig } from '@ai-kb-assistant/shared';

type Section = 'general' | 'model' | 'billing' | 'shortcuts' | 'about';
const sections: {
  key: Section;
  label: string;
  icon: 'settings' | 'model' | 'browser' | 'ocr' | 'at';
}[] = [
  { key: 'general', label: '通用设置', icon: 'settings' },
  { key: 'model', label: '模型设置', icon: 'model' },
  { key: 'billing', label: '账单', icon: 'browser' },
  { key: 'shortcuts', label: '快捷键', icon: 'ocr' },
  { key: 'about', label: '关于', icon: 'at' },
];

const active = ref<Section>('general');
const settings = ref<Settings | null>(null);
const billing = ref<BillingSummary | null>(null);
const showKey = ref(false);
const saved = ref(false);
const capturing = ref<string | null>(null);

onMounted(async () => {
  settings.value = await getSettings();
  try {
    billing.value = await api.billing();
  } catch {
    billing.value = null;
  }
});

async function save() {
  if (!settings.value) return;
  await saveSettings(settings.value);
  applyTheme(settings.value.theme);
  saved.value = true;
  setTimeout(() => (saved.value = false), 1500);
}

async function reset() {
  settings.value = await resetSettings(active.value === 'general' ? undefined : undefined);
  applyTheme(settings.value.theme);
}

function addProvider() {
  if (!settings.value) return;
  const p: ProviderConfig = {
    id: crypto.randomUUID(),
    type: 'official',
    name: 'DeepSeek 官方 API',
    baseUrl: 'https://api.deepseek.com',
    model: 'deepseek-chat',
    apiKeyMasked: '',
  };
  settings.value.general.providers.push(p);
}

function removeProvider(id: string) {
  if (!settings.value) return;
  settings.value.general.providers = settings.value.general.providers.filter((p) => p.id !== id);
}

function startCapture(action: string) {
  capturing.value = action;
  const handler = (e: KeyboardEvent) => {
    e.preventDefault();
    if (settings.value && capturing.value) {
      const item = settings.value.shortcuts.find((s) => s.action === capturing.value);
      if (item) item.binding = formatKey(e);
    }
    capturing.value = null;
    window.removeEventListener('keydown', handler, true);
  };
  window.addEventListener('keydown', handler, true);
}

function formatKey(e: KeyboardEvent): string {
  const parts: string[] = [];
  if (e.ctrlKey) parts.push('Ctrl');
  if (e.shiftKey) parts.push('Shift');
  if (e.altKey) parts.push('Alt');
  if (e.metaKey) parts.push('Meta');
  const key = e.key.length === 1 ? e.key.toUpperCase() : e.key;
  parts.push(key);
  return parts.join(' + ');
}

function closePage() {
  window.close();
}

const shortcutLabels: Record<string, string> = {
  capture_ocr: '区域截图提取文字',
  capture_translate: '区域截图翻译',
  control_browser: '插件控制浏览器模式',
};
</script>

<template>
  <div class="options-page">
    <header class="brand-bar">
      <button class="icon-btn" title="返回" @click="closePage"><AppIcon name="back" /></button>
      <span class="brand">DeepSeek Assistant</span>
    </header>
    <div v-if="!settings" class="loading">加载中…</div>
    <div v-else class="layout">
      <nav class="side-nav">
        <button
          v-for="s in sections"
          :key="s.key"
          :class="{ active: active === s.key }"
          @click="active = s.key"
        >
          <AppIcon :name="s.icon" :size="16" />
          <span>{{ s.label }}</span>
        </button>
      </nav>

      <main class="panel">
        <!-- 通用设置 -->
        <template v-if="active === 'general'">
          <h2>通用设置</h2>
          <section class="card">
            <div class="card-head">
              <h3>API 接入</h3>
              <button class="icon-btn" title="新增接入" @click="addProvider">
                <AppIcon name="plus" :size="16" />
              </button>
            </div>
            <p class="hint">支持本地 Ollama 与官方 DeepSeek API 双模式，可在对话时切换。</p>

            <div v-for="p in settings.general.providers" :key="p.id" class="provider">
              <div class="provider-head">
                <span class="badge" :class="p.type">{{
                  p.type === 'local' ? '本地模型' : '官方 API'
                }}</span>
                <button class="icon-btn" title="移除" @click="removeProvider(p.id)">×</button>
              </div>
              <label
                >提供方
                <input
                  :value="p.name"
                  @input="p.name = ($event.target as HTMLInputElement).value"
                />
              </label>
              <label
                >API 地址
                <input
                  :value="p.baseUrl"
                  @input="p.baseUrl = ($event.target as HTMLInputElement).value"
                />
              </label>
              <label v-if="p.type === 'official'">
                API Key
                <div class="key-row">
                  <input
                    :type="showKey ? 'text' : 'password'"
                    :value="p.apiKeyMasked"
                    placeholder="密钥仅保存在本地后端，前端只显示掩码"
                    @input="p.apiKeyMasked = ($event.target as HTMLInputElement).value"
                  />
                  <button
                    class="icon-btn"
                    :title="showKey ? '隐藏' : '显示'"
                    @click="showKey = !showKey"
                  >
                    👁
                  </button>
                </div>
              </label>
              <label
                >模型
                <input
                  :value="p.model"
                  @input="p.model = ($event.target as HTMLInputElement).value"
                />
              </label>
            </div>
          </section>

          <section class="card">
            <h3>功能开关</h3>
            <label class="switch-row">
              <span>划词助手<small>选中文本后出现快捷操作菜单</small></span>
              <input type="checkbox" v-model="settings.general.wordSelectionAssistant" />
            </label>
          </section>

          <section class="card">
            <h3>本地接入令牌</h3>
            <label
              >API Token
              <input
                v-model="settings.apiToken"
                type="password"
                placeholder="与本地后端 .env 中 API_TOKEN 一致"
              />
            </label>
            <p class="hint">用于校验 X-API-Token，防止本机其它网页误触本地接口。</p>
          </section>
        </template>

        <!-- 模型设置 -->
        <template v-else-if="active === 'model'">
          <h2>模型设置</h2>
          <section class="card">
            <h3>模型配置</h3>
            <label
              >默认模型
              <input v-model="settings.model.model" />
            </label>
            <label
              >推理档位
              <select v-model="settings.model.reasoningLevel">
                <option>标准推理</option>
                <option>深度推理</option>
              </select>
            </label>
            <p class="hint">不同模型在速度和效果上有所差异，请按需使用哦。</p>
          </section>
        </template>

        <!-- 账单 -->
        <template v-else-if="active === 'billing'">
          <h2>账单</h2>
          <div class="balance-card">
            <span>当前余额</span>
            <strong>{{ billing?.available ? `¥ ${billing.balance.toFixed(2)}` : '—' }}</strong>
            <small v-if="!billing?.available">本地模式无计费数据；切换官方 API 后显示</small>
          </div>
          <div class="stat-grid">
            <div class="stat">
              <span>当月消耗</span><strong>{{ billing?.monthTokens ?? '—' }}</strong>
            </div>
            <div class="stat">
              <span>今日消耗</span><strong>{{ billing?.todayTokens ?? '—' }}</strong>
            </div>
            <div class="stat">
              <span>今日使用金额</span
              ><strong>{{
                billing?.available ? `¥ ${billing.todayAmount.toFixed(2)}` : '—'
              }}</strong>
            </div>
            <div class="stat">
              <span>本月使用金额</span
              ><strong>{{
                billing?.available ? `¥ ${billing.monthAmount.toFixed(2)}` : '—'
              }}</strong>
            </div>
          </div>
        </template>

        <!-- 快捷键 -->
        <template v-else-if="active === 'shortcuts'">
          <h2>快捷键</h2>
          <section class="card">
            <div v-for="s in settings.shortcuts" :key="s.action" class="shortcut-row">
              <span>{{ shortcutLabels[s.action] ?? s.action }}</span>
              <button
                class="shortcut-key"
                :class="{ capturing: capturing === s.action }"
                @click="startCapture(s.action)"
              >
                {{ capturing === s.action ? '请按键…' : s.binding }}
              </button>
            </div>
            <p class="hint">点击快捷键可自定义修改，按 Esc 取消录入。</p>
          </section>
        </template>

        <!-- 关于 -->
        <template v-else>
          <h2>关于</h2>
          <section class="card about">
            <div class="about-logo">AI</div>
            <h3>DeepSeek Assistant</h3>
            <p>基于 DeepSeek 大模型的浏览器智能助手</p>
            <p>当前版本 v1.2.0 <button class="primary-btn" @click="undefined">检查更新</button></p>
            <p class="muted">更新地址：https://update.deepseek.com/</p>
            <p class="muted">开发者：DeepSeek Team</p>
            <p class="muted">项目主页：github.com/deepseek</p>
            <p class="muted">© 2024 DeepSeek. All rights reserved.</p>
          </section>
        </template>

        <footer class="panel-footer">
          <button class="ghost-btn" @click="reset">恢复默认</button>
          <button class="primary-btn" @click="save">{{ saved ? '已保存' : '保存设置' }}</button>
        </footer>
      </main>
    </div>
  </div>
</template>

<style scoped>
.options-page {
  min-height: 100vh;
  background: var(--color-bg);
}
.brand-bar {
  display: flex;
  align-items: center;
  gap: var(--sp-sm);
  height: 48px;
  padding: 0 var(--sp-lg);
  background: var(--color-surface);
  border-bottom: 1px solid var(--color-border);
}
.brand {
  font-weight: 700;
  color: var(--color-primary-dark);
}
.layout {
  display: flex;
  min-height: calc(100vh - 48px);
}
.side-nav {
  width: 180px;
  flex-shrink: 0;
  padding: var(--sp-md);
  background: var(--color-surface);
  border-right: 1px solid var(--color-border);
}
.side-nav button {
  display: flex;
  align-items: center;
  gap: var(--sp-sm);
  width: 100%;
  padding: 10px 12px;
  margin-bottom: 4px;
  border: none;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--color-text);
  text-align: left;
}
.side-nav button.active {
  background: var(--color-primary-soft);
  color: var(--color-primary);
  font-weight: 600;
}
.panel {
  flex: 1;
  padding: var(--sp-xl);
  max-width: 760px;
}
.panel h2 {
  color: var(--color-text);
  margin-top: 0;
}
.panel .card {
  margin-bottom: var(--sp-lg);
}
.card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.card h3 {
  margin: 0 0 var(--sp-md);
  font-size: var(--fs-body);
}
.hint {
  color: var(--color-muted);
  font-size: var(--fs-small);
}
label {
  display: block;
  margin-bottom: var(--sp-md);
  font-size: var(--fs-small);
  color: var(--color-text);
}
label input,
label select {
  display: block;
  width: 100%;
  margin-top: 4px;
  padding: 8px 10px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  background: var(--color-bg);
  color: var(--color-text);
  font-size: var(--fs-body);
  outline: none;
}
label input:focus,
label select:focus {
  border-color: var(--color-primary);
}
.key-row {
  display: flex;
  gap: var(--sp-sm);
  align-items: center;
}
.key-row input {
  flex: 1;
}
.provider {
  padding: var(--sp-md);
  margin-bottom: var(--sp-md);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
}
.provider-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.badge {
  font-size: var(--fs-small);
  padding: 2px 8px;
  border-radius: 10px;
  background: var(--color-surface-alt);
}
.badge.local {
  color: var(--color-primary);
  background: var(--color-primary-soft);
}
.switch-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.switch-row small {
  display: block;
  color: var(--color-muted);
}
.balance-card {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: var(--sp-lg);
  border-radius: var(--radius);
  background: var(--color-primary);
  color: #fff;
  margin-bottom: var(--sp-lg);
}
.balance-card strong {
  font-size: 26pt;
}
.balance-card small {
  opacity: 0.85;
}
.stat-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--sp-md);
}
.stat {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: var(--sp-lg);
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius);
}
.stat span {
  color: var(--color-muted);
  font-size: var(--fs-small);
}
.stat strong {
  font-size: var(--fs-h3);
}
.shortcut-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: var(--sp-sm) 0;
  border-bottom: 1px solid var(--color-border);
}
.shortcut-key {
  min-width: 100px;
  padding: 6px 12px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  background: var(--color-bg);
  color: var(--color-text);
}
.shortcut-key.capturing {
  border-color: var(--color-primary);
  color: var(--color-primary);
}
.about {
  text-align: center;
}
.about-logo {
  width: 56px;
  height: 56px;
  margin: 0 auto var(--sp-md);
  border-radius: 50%;
  display: grid;
  place-items: center;
  background: var(--color-primary-soft);
  color: var(--color-primary);
  font-weight: 700;
  font-size: 18pt;
}
.about .primary-btn {
  margin-left: 8px;
  padding: 4px 12px;
}
.panel-footer {
  display: flex;
  justify-content: flex-end;
  gap: var(--sp-sm);
  margin-top: var(--sp-xl);
  padding-top: var(--sp-lg);
  border-top: 1px solid var(--color-border);
}
.loading {
  padding: var(--sp-xl);
  color: var(--color-muted);
}
</style>
