import { defineConfig } from 'wxt';
import vue from '@vitejs/plugin-vue';

// 文档规格：Manifest V3；权限精确声明，本地后端只绑 127.0.0.1。
// 官方 API 一律由本地后端代理，扩展不直连公网、不暴露密钥。
export default defineConfig({
  srcDir: 'src',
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
    name: 'DeepSeek Assistant',
    description: '侧边栏 AI 助手：网页总结、截图取字/翻译、浏览器操控（支持本地模型与官方 API 双模式）',
    version: '1.2.0',
    permissions: ['sidePanel', 'activeTab', 'scripting', 'storage', 'commands', 'tabs'],
    host_permissions: ['http://127.0.0.1:8000/*'],
    action: { default_title: '打开 DeepSeek Assistant' },
    commands: {
      capture_ocr: {
        suggested_key: { default: 'Alt+Shift+S' },
        description: '区域截图提取文字',
      },
      capture_translate: {
        suggested_key: { default: 'Alt+Shift+T' },
        description: '区域截图翻译',
      },
      control_browser: {
        suggested_key: { default: 'Alt+Shift+B' },
        description: '插件控制浏览器模式',
      },
    },
  },
});
