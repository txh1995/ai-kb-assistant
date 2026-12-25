<script setup lang="ts">
import AppIcon from './AppIcon.vue';

export type MenuAction =
  | 'new'
  | 'history'
  | 'ocr'
  | 'translate'
  | 'translate_page'
  | 'prompt'
  | 'image_enhance'
  | 'browser'
  | 'upload';

const { active } = defineProps<{ active: MenuAction }>();
const emit = defineEmits<{ (e: 'action', action: MenuAction): void }>();

const items: {
  action: MenuAction;
  icon:
    | 'new'
    | 'history'
    | 'ocr'
    | 'translate'
    | 'page-translate'
    | 'capture-prompt'
    | 'image-enhance'
    | 'browser'
    | 'upload';
  label: string;
}[] = [
  { action: 'new', icon: 'new', label: '新增会话任务' },
  { action: 'history', icon: 'history', label: '会话历史记录' },
  { action: 'ocr', icon: 'ocr', label: '截图提取文字' },
  { action: 'translate', icon: 'translate', label: '截图翻译文字' },
  { action: 'translate_page', icon: 'page-translate', label: '翻译整页' },
  { action: 'prompt', icon: 'capture-prompt', label: '区域截图生成提示词' },
  { action: 'image_enhance', icon: 'image-enhance', label: '图片高清修复' },
  { action: 'browser', icon: 'browser', label: '插件控制浏览器模式' },
  { action: 'upload', icon: 'upload', label: '文件上传到当前会话框' },
];

function onAction(action: MenuAction) {
  emit('action', action);
}
</script>

<template>
  <nav class="left-menu" aria-label="工具菜单">
    <button
      v-for="item in items"
      :key="item.action"
      class="icon-btn menu-item"
      :class="{ active: active === item.action }"
      v-tooltip="item.label"
      @click="onAction(item.action)"
    >
      <AppIcon :name="item.icon" :size="19" />
    </button>
  </nav>
</template>

<style scoped>
.left-menu {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  width: 44px;
  padding: 10px 0;
  background: var(--color-surface);
  border-right: 1px solid var(--color-border);
  flex-shrink: 0;
}
.menu-item {
  width: 30px;
  height: 30px;
  border-radius: 50%;
  color: #8a97a6;
}
.menu-item:hover {
  background: #f1f4f6;
  color: var(--color-text);
}
.menu-item.active {
  background: var(--color-primary-soft);
  color: var(--color-primary);
}
.menu-item.active:hover {
  color: var(--color-primary);
}
</style>
