/// <reference types="wxt/client" />

import type { vTooltip } from 'floating-vue';

declare module 'vue' {
  interface GlobalDirectives {
    vTooltip: typeof vTooltip;
  }
}

declare module '*.vue' {
  import type { DefineComponent } from 'vue';
  const component: DefineComponent<Record<string, unknown>, Record<string, unknown>, unknown>;
  export default component;
}
