<!-- RDFZ lesson integration -->
# 智慧食堂课件接入说明

本仓库采用 `web/` 中已提交的多页面静态成品：`web/index.html` 是总控大屏入口，`web/nutrition/index.html` 是营养子页。发布 `web/` 中的页面、所需脚本和样式以及配方列出的 JSON 数据即可，无需运行 Vite 或 Python。首页生成的营养页链接为 `nutrition/index.html?role=admin`，子页返回 `../index.html`；两者均以实际 HTML 文件位置解析。

当前教学流程使用随站演示数据。营养页的一卡通号与演示密码只切换浏览器里的样例视图，本机记录不会同步到平台，也不能作为真实学生授权依据。此版本没有按宿主身份提交的业务、教师后台或在线模型请求，因此保留原演示交互，页面加载和记录本机状态时不会打开宿主登录框。

供未来身份业务调用的函数位于 `web/assets/js/lesson-identity.js`，首页与营养子页均已加载。用户主动执行需要身份的操作时可写 `const student = window.RDFZLessonIdentity.requireStudent(); if (!student) return;`；该函数在身份未确认时派发一次宿主登录事件并停止本次操作。`currentStudent()` 读取当前快照，`refresh()` 可通过当前课件挂载根下的 `/_identity` 重新确认。监听器先于初始读取安装，身份切换或退出会使旧读取结果失效。未来新增按身份提交的业务须由服务端对每个请求的宿主身份重新鉴权，不能信任浏览器快照或演示卡号。

本仓库没有在线模型业务。`server/rdfz-model.js` 提供未来服务端桥接的调用示例：在有效业务请求中调用 `await completeLessonMessages(runtimeServices, messages, { maxTokens: 800 })`，返回值即模型结果文本。启用时需增加服务端桥接，并把该请求收到的 `runtimeServices` 与消息传入；此静态版本不会发布或加载该文件。
