<script setup lang="ts">
// 轻量内联图标集，避免引入图标库。
const props = defineProps<{
  name:
    | 'new'
    | 'history'
    | 'ocr'
    | 'translate'
    | 'page-translate'
    | 'capture-prompt'
    | 'image-enhance'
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
    | 'minus'
    | 'bill'
    | 'target'
    | 'info'
    | 'at'
    | 'chevron'
    | 'lock'
    | 'link'
    | 'eye'
    | 'eye-off'
    | 'calendar'
    | 'coin'
    | 'wand'
    | 'file'
    | 'edit'
    | 'refresh'
    | 'close';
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
  minus: 'M5 12h14',
  bill: 'M6 3h12v18l-3-2-3 2-3-2-3 2zM9 8h6M9 12h6',
  target:
    'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 7a5 5 0 1 0 0 10 5 5 0 0 0 0-10zM12 11a1 1 0 1 0 0 2 1 1 0 0 0 0-2z',
  info: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 11v5M12 8h.01',
  send: 'M4 12l16-8-6 16-3-7-7-1z',
  stop: 'M6 6h12v12H6z',
  copy: 'M9 9h11v11H9zM5 15H4V4h11v1',
  back: 'M15 18l-6-6 6-6',
  refresh: 'M20 12a8 8 0 1 1-2.3-5.7M20 4v5h-5',
  plus: 'M12 5v14M5 12h14',
  model: 'M12 2.5 21 7.3v9.4L12 21.5 3 16.7V7.3l9-4.8zM3 7.3l9 4.8 9-4.8M12 12.1v9.4',
  ai: 'M12 3l1.8 4.2L18 9l-4.2 1.8L12 15l-1.8-4.2L6 9l4.2-1.8L12 3zM18.5 15l.8 1.7L21 17.5l-1.7.8-.8 1.7-.8-1.7-1.7-.8 1.7-.8.8-1.7z',
  at: 'M12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM16 12v1.5a2.5 2.5 0 0 0 5 0V12a9 9 0 1 0-4 7.5',
  chevron: 'M6 9l6 6 6-6',
  lock: 'M5 11h14v10H5zM8 11V7a4 4 0 0 1 8 0v4',
  link: 'M10 13a5 5 0 0 0 7.1 0l2-2A5 5 0 0 0 12 3.9l-1 1M14 11a5 5 0 0 0-7.1 0l-2 2A5 5 0 0 0 12 20.1l1-1',
  eye: 'M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6-10-6-10-6zM12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z',
  'eye-off':
    'M3 3l18 18M10.6 10.6a3 3 0 0 0 4.2 4.2M9.5 5.3A10.6 10.6 0 0 1 12 5c6.5 0 10 7 10 7a17 17 0 0 1-3 3.7M6.3 6.4C3.6 8 2 12 2 12s3.5 7 10 7c1.4 0 2.7-.3 3.8-.8',
  calendar: 'M5 5h14v16H5zM5 10h14M9 3v4M15 3v4',
  coin: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM9 8l3 4 3-4M12 12v5M9.5 13h5M9.5 15.5h5',
  wand: 'M5 19l10-10M13 7l4 4M17 3l.7 1.7L19.5 5.5l-1.8.7L17 8l-.7-1.8-1.8-.7 1.8-.7L17 3zM6 3l.4 1.1 1.1.4-1.1.4L6 6l-.4-1.1L4.5 4.5l1.1-.4L6 3z',
  file: 'M7 3h7l4 4v14H7zM14 3v5h5M10 12h5M10 16h5',
  'page-translate':
    'M6 3h8l4 4v14H6zM14 3v4h4M12 17.2a4.1 4.1 0 1 0 0-8.2 4.1 4.1 0 0 0 0 8.2zM7.9 13.1h8.2M12 9c1.2 1.1 1.2 3.1 0 4.2M12 9c-1.2 1.1-1.2 3.1 0 4.2',
  'capture-prompt':
    'M4 9V5h4M16 5h4v4M20 15v4h-4M8 19H4v-4M12 8.4l1.1 2.5 2.5 1.1-2.5 1.1L12 15.6l-1.1-2.5L8.4 12l2.5-1.1L12 8.4z',
  'image-enhance':
    'M4 6h16v13H4zM4 16l4-4 3 3 2.5-2.5L18 17M17.5 2.5l.7 1.8 1.8.7-1.8.7-.7 1.8-.7-1.8-1.8-.7 1.8-.7.7-1.8z',
  edit: 'M4 20h4L20 8l-4-4L4 16v4zM14 6l4 4',
  close: 'M6 6l12 12M18 6L6 18',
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
