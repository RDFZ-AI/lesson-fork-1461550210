// 静态课件不加载此文件。未来增加服务端业务请求时，在该请求内调用。
export async function completeLessonMessages(runtimeServices, messages, options = {}) {
  const result = await runtimeServices.chatCompletion({
    messages,
    maxTokens: options.maxTokens,
    timeoutMs: options.timeoutMs,
    signal: options.signal
  });
  return result.content;
}
