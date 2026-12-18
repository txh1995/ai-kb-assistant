// 协议类型统一出口。
// server 启动后执行 `pnpm protocol`，从 FastAPI 的 /openapi.json 生成 src/protocol.ts，
// 然后取消下面的注释，extension 一律从这里导入请求/响应类型，不手写：
//
// export type { paths, components, operations } from './protocol';

export {};
