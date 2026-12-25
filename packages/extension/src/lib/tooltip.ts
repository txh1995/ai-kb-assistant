import type { App } from 'vue';
import FloatingVue from 'floating-vue';
import 'floating-vue/dist/style.css';

/** 注册全局 v-tooltip 指令（floating-vue），统一替代原生 title 提示。 */
export function installTooltips(app: App) {
  app.use(FloatingVue, {
    themes: {
      tooltip: {
        delay: { show: 200, hide: 0 },
        distance: 8,
      },
    },
  });
}
