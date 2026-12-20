<script setup lang="ts">
// 轻量内联图标集，避免引入图标库。
const props = defineProps<{
  name:
    | 'new'
    | 'history'
    | 'ocr'
    | 'translate'
    | 'browser'
    | 'upload'
    | 'settings'
    | 'sun'
    | 'moon'
    | 'search'
    | 'brain'
    | 'bulb'
    | 'send'
    | 'stop'
    | 'copy'
    | 'back'
    | 'plus'
    | 'model'
    | 'ai'
    | 'user'
    | 'minus-square'
    | 'at'
    | 'chevron';
  size?: number;
}>();

const paths: Record<string, string> = {
  new: 'M12 5v14M5 12h14',
  history: 'M3 12a9 9 0 1 0 3-6.7M3 4v5h5M12 7v5l3 2',
  ocr: 'M4 6h16M4 12h10M4 18h7M17 15l3 3m0-3-3 3',
  translate: 'M4 5h11M9 5v2c0 3-2 5-5 6M6 9c0 3 3 5 6 6M14 20l4-9 4 9M15.5 17h5',
  browser: 'M4 5h16v14H4zM4 9h16M8 5v4',
  upload: 'M12 16V4m0 0L8 8m4-4 4 4M5 16v3h14v-3',
  settings:
    'M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19 12a7 7 0 0 0-.1-1l2-1.6-2-3.4-2.4 1a7 7 0 0 0-1.7-1L14.5 3h-4l-.3 2.9a7 7 0 0 0-1.7 1l-2.4-1-2 3.4 2 1.6a7 7 0 0 0 0 2.2l-2 1.6 2 3.4 2.4-1a7 7 0 0 0 1.7 1l.3 2.9h4l.3-2.9a7 7 0 0 0 1.7-1l2.4 1 2-3.4-2-1.6c.1-.3.1-.7.1-1z',
  sun: 'M12 4V2m0 20v-2M4 12H2m20 0h-2M5 5 3.6 3.6M20.4 20.4 19 19M5 19l-1.4 1.4M20.4 3.6 19 5M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z',
  moon: 'M20 14.5A8 8 0 0 1 9.5 4 8 8 0 1 0 20 14.5z',
  search: 'M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16zM21 21l-4-4',
  brain:
    'M9 4a3 3 0 0 0-3 3 3 3 0 0 0-2 5 3 3 0 0 0 1 5 3 3 0 0 0 4 3V4zM15 4a3 3 0 0 1 3 3 3 3 0 0 1 2 5 3 3 0 0 1-1 5 3 3 0 0 1-4 3V4z',
  bulb: 'M9 18h6M10 21h4M12 3a6 6 0 0 0-4 10.5c.7.8 1 1.5 1 2.5h6c0-1 .3-1.7 1-2.5A6 6 0 0 0 12 3z',
  user: 'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21a8 8 0 0 1 16 0',
  'minus-square': 'M5 5h14v14H5zM9 12h6',
  send: 'M4 12l16-8-6 16-3-7-7-1z',
  stop: 'M6 6h12v12H6z',
  copy: 'M9 9h11v11H9zM5 15H4V4h11v1',
  back: 'M15 18l-6-6 6-6',
  plus: 'M12 5v14M5 12h14',
  model: 'M4 7h16M4 12h16M4 17h10',
  ai: 'M12 3l1.8 4.2L18 9l-4.2 1.8L12 15l-1.8-4.2L6 9l4.2-1.8L12 3zM18.5 15l.8 1.7L21 17.5l-1.7.8-.8 1.7-.8-1.7-1.7-.8 1.7-.8.8-1.7z',
  at: 'M12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM16 12v1.5a2.5 2.5 0 0 0 5 0V12a9 9 0 1 0-4 7.5',
  chevron: 'M6 9l6 6 6-6',
};
</script>

<template>
  <svg
    :width="size ?? 18"
    :height="size ?? 18"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    stroke-width="1.8"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
  >
    <path :d="paths[props.name]" />
  </svg>
</template>
