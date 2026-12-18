import { defineConfig } from 'wxt';

export default defineConfig({
  srcDir: 'src',
  manifest: {
    name: 'AI KB Assistant',
    description: 'AI 知识库助手侧边栏',
    permissions: ['sidePanel', 'storage'],
    // 本地服务端地址，扩展只访问 127.0.0.1
    host_permissions: ['http://127.0.0.1:8000/*'],
  },
});
