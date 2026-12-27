import { existsSync, readFileSync } from 'node:fs';
import { defineConfig } from 'wxt';
import vue from '@vitejs/plugin-vue';

const packageJson = JSON.parse(
  readFileSync(new URL('./package.json', import.meta.url), 'utf-8'),
) as { version: string };

// 文档规格：Manifest V3；权限精确声明，本地后端只绑 127.0.0.1。
// 官方 API 一律由本地后端代理，扩展不直连公网、不暴露密钥。
// 显式指向标准 Chrome 路径，避免 web-ext 自动探测失败导致 CDP 提前断开。
const WINDOWS_CHROME = 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
const chromeBinary =
  process.env.WEB_EXT_CHROMIUM_BINARY || (existsSync(WINDOWS_CHROME) ? WINDOWS_CHROME : undefined);

export default defineConfig({
  srcDir: 'src',
  ...(chromeBinary ? { webExt: { binaries: { chrome: chromeBinary } } } : {}),
  vite: () => ({
    plugins: [vue()],
  }),
  hooks: {
    // history/ 是 WXT 的保留入口名，默认会生成 chrome_url_overrides.history。
    // 本项目只把历史会话作为普通扩展页面打开，因此移除该覆盖，避免劫持浏览器历史页。
    'build:manifestGenerated': (_wxt, manifest) => {
      if (manifest.chrome_url_overrides?.history) {
        delete manifest.chrome_url_overrides.history;
        if (Object.keys(manifest.chrome_url_overrides).length === 0) {
          delete manifest.chrome_url_overrides;
        }
      }
    },
  },
  manifest: {
    name: 'AI Assistant',
    description:
      '侧边栏 AI 助手：网页总结、截图取字/翻译、浏览器操控（支持本地模型与官方 API 双模式）',
    version: packageJson.version,
    permissions: [
      'sidePanel',
      'activeTab',
      'scripting',
      'storage',
      'commands',
      'tabs',
      'contextMenus',
      'downloads',
    ],
    host_permissions: ['http://127.0.0.1:8000/*', '<all_urls>'],
    action: { default_title: '打开 AI Assistant' },
    // 默认组合键由 Chrome 原生命令处理；设置页自定义的其它组合键由内容脚本监听。
    commands: {
      capture_ocr: {
        suggested_key: { default: 'Alt+Shift+S' },
        description: '区域截图提取文字',
      },
      capture_translate: {
        suggested_key: { default: 'Alt+Shift+T' },
        description: '区域截图翻译',
      },
      capture_prompt: {
        suggested_key: { default: 'Alt+Shift+G' },
        description: '区域截图生成提示词',
      },
      control_browser: {
        suggested_key: { default: 'Alt+Shift+B' },
        description: '插件控制浏览器模式',
      },
    },
  },
});
