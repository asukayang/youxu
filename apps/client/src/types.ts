import type { components } from "./openapi";
type Schema = components["schemas"];
export type Task = Schema["TaskOut"];
export type Status = Task["status"];
export type Slot = Schema["CalendarItem"];
export type Chat = Schema["Message"];
export type About = Schema["About"];
/** 发送对话的请求体（POST /chat/messages/stream）。 */
export type ChatRequest = Schema["Chat"];
/** 对话消息。about 与回复引用（quote）只留在本地，不随历史消息返回。 */
export type ChatMessage = Chat & { about?: About | null; quote?: string };
export type ChatEvent = Schema["ChatEvent"];
export type ChatRun = Schema["ChatRun"];
export type ChatResult = Schema["ChatResult"];
export type Notice = Schema["Notice"];
export type Pref = Schema["Preferences"];
export type Model = Schema["ModelInfo"];
export type Session = Schema["SessionInfo"];
export type Probe = Schema["ModelProbe"];
export type ModelCatalog = Schema["ModelCatalog"];
export type DiagnosticEntry = Schema["DiagnosticEntry"];
export type DiagnosticList = Schema["DiagnosticList"];
