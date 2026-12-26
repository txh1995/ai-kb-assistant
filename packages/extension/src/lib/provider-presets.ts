import type { ProviderType } from '@ai-kb-assistant/shared';

/** 常用模型供应商与本地部署运行器预设，用于「通用设置 → API 接入」下拉选择。 */
export interface ProviderPreset {
  name: string;
  type: ProviderType;
  baseUrl: string;
  model: string;
  /** 供 ModelIcon 按品牌匹配图标；留空则回退通用 AI 图标。 */
  iconKey?: string;
}

export const LOCAL_PROVIDER_PRESETS: ProviderPreset[] = [
  {
    name: 'Ollama',
    type: 'local',
    baseUrl: 'http://127.0.0.1:11434/v1',
    model: 'deepseek-chat',
    iconKey: 'ollama',
  },
  {
    name: 'LM Studio',
    type: 'local',
    baseUrl: 'http://127.0.0.1:1234/v1',
    model: 'local-model',
  },
  {
    name: 'vLLM',
    type: 'local',
    baseUrl: 'http://127.0.0.1:8000/v1',
    model: 'local-model',
  },
  {
    name: 'llama.cpp',
    type: 'local',
    baseUrl: 'http://127.0.0.1:8080/v1',
    model: 'local-model',
    iconKey: 'llama',
  },
];

export const CLOUD_PROVIDER_PRESETS: ProviderPreset[] = [
  {
    name: 'DeepSeek',
    type: 'official',
    baseUrl: 'https://api.deepseek.com',
    model: 'deepseek-flash',
    iconKey: 'deepseek',
  },
  {
    name: 'OpenAI',
    type: 'official',
    baseUrl: 'https://api.openai.com/v1',
    model: 'gpt-4o-mini',
    iconKey: 'openai',
  },
  {
    name: 'Anthropic Claude',
    type: 'official',
    baseUrl: 'https://api.anthropic.com/v1',
    model: 'claude-3-5-sonnet-latest',
    iconKey: 'claude',
  },
  {
    name: 'Google Gemini',
    type: 'official',
    baseUrl: 'https://generativelanguage.googleapis.com/v1beta/openai',
    model: 'gemini-2.0-flash',
    iconKey: 'gemini',
  },
  {
    name: '通义千问 Qwen',
    type: 'official',
    baseUrl: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
    model: 'qwen-plus',
    iconKey: 'qwen',
  },
  {
    name: 'Kimi (Moonshot)',
    type: 'official',
    baseUrl: 'https://api.moonshot.cn/v1',
    model: 'moonshot-v1-8k',
    iconKey: 'kimi',
  },
  {
    name: '智谱 GLM',
    type: 'official',
    baseUrl: 'https://open.bigmodel.cn/api/paas/v4',
    model: 'glm-4-plus',
  },
  {
    name: 'MiniMax',
    type: 'official',
    baseUrl: 'https://api.minimax.cn/v1',
    model: 'MiniMax-M4',
    iconKey: 'minimax',
  },
  {
    name: '腾讯混元',
    type: 'official',
    baseUrl: 'https://api.hunyuan.cloud.tencent.com/v1',
    model: 'hunyuan-turbo',
  },
  {
    name: '豆包 (火山方舟)',
    type: 'official',
    baseUrl: 'https://ark.cn-beijing.volces.com/api/v3',
    model: 'doubao-1-5-pro-32k-250115',
  },
  {
    name: 'xAI Grok',
    type: 'official',
    baseUrl: 'https://api.x.ai/v1',
    model: 'grok-3-mini',
    iconKey: 'xai',
  },
  {
    name: 'Mistral AI',
    type: 'official',
    baseUrl: 'https://api.mistral.ai/v1',
    model: 'mistral-small-latest',
    iconKey: 'mistral',
  },
  {
    name: 'OpenRouter',
    type: 'official',
    baseUrl: 'https://openrouter.ai/api/v1',
    model: 'deepseek/deepseek-chat',
  },
];

const PROVIDER_PRESETS = [...LOCAL_PROVIDER_PRESETS, ...CLOUD_PROVIDER_PRESETS];

export function findProviderPreset(name: string): ProviderPreset | undefined {
  return PROVIDER_PRESETS.find((preset) => preset.name === name);
}
