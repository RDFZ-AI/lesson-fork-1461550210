/* 宿主身份入口：仅供未来需要身份的用户操作显式调用。 */
(function (global) {
  'use strict';

  const scriptUrl = document.currentScript && document.currentScript.src;
  const identityUrl = scriptUrl ? new URL('../../_identity', scriptUrl) : null;
  let student = null;
  let revision = 0;

  function currentStudent() {
    return student;
  }

  function openLogin() {
    if (global.frameElement) {
      global.frameElement.dispatchEvent(new CustomEvent('rdfz:lesson-identity'));
    }
  }

  function requireStudent() {
    if (student) return student;
    openLogin();
    return null;
  }

  async function refresh() {
    if (!identityUrl || !/^https?:$/.test(global.location.protocol)) return null;
    const requestedAt = ++revision;
    try {
      const response = await fetch(identityUrl.href, { credentials: 'same-origin', cache: 'no-store' });
      if (!response.ok) return currentStudent();
      const payload = await response.json();
      if (requestedAt === revision) {
        student = payload && Object.prototype.hasOwnProperty.call(payload, 'student')
          ? payload.student : payload;
      }
    } catch (error) {
      // 独立浏览时可能没有宿主身份接口；演示页面仍可使用。
    }
    return currentStudent();
  }

  global.addEventListener('message', function (event) {
    if (event.source !== global.parent || event.origin !== global.location.origin) return;
    if (!event.data || event.data.type !== 'rdfz:lesson-identity-changed') return;
    revision += 1;
    student = event.data.student || null;
  });

  global.RDFZLessonIdentity = { currentStudent, openLogin, requireStudent, refresh };
  void refresh();
})(window);
