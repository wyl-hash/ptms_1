/* 个人待办事项管理系统 · 手机端脚本
   1) 注册 Service Worker（离线缓存 + 接收推送）
   2) 安装到手机桌面（PWA）
   3) 开启到期闹钟（通知权限 + Web Push 订阅）
   4) 应用内到期提醒：每 60 秒轮询，弹窗 + 800Hz 蜂鸣（与桌面版一致）
*/
(function () {
  "use strict";

  function $(id) {
    return document.getElementById(id);
  }

  /* ---------------- Service Worker ---------------- */
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", function () {
      navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(function () {});
    });
  }

  /* ---------------- 安装到手机桌面 ---------------- */
  var installEvent = null;
  var installBtn = $("btn-install");

  window.addEventListener("beforeinstallprompt", function (event) {
    event.preventDefault();
    installEvent = event;
    if (installBtn) installBtn.hidden = false;
  });

  window.addEventListener("appinstalled", function () {
    if (installBtn) installBtn.hidden = true;
  });

  if (installBtn) {
    installBtn.addEventListener("click", function () {
      if (!installEvent) return;
      installEvent.prompt();
      installEvent.userChoice.then(function () {
        installEvent = null;
        installBtn.hidden = true;
      });
    });
  }

  /* ---------------- 通知权限 + 推送订阅 ---------------- */
  var enableBtn = $("btn-enable-alarm");
  var testBtn = $("btn-test-push");
  var stateEl = $("alarm-state");

  function setState(text) {
    if (stateEl) stateEl.textContent = text || "";
  }

  function urlBase64ToUint8Array(base64String) {
    var padding = "=".repeat((4 - (base64String.length % 4)) % 4);
    var base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
    var raw = window.atob(base64);
    var out = new Uint8Array(raw.length);
    for (var i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
    return out;
  }

  function subscribePush() {
    return navigator.serviceWorker.ready
      .then(function (reg) {
        return fetch("/api/push/public-key")
          .then(function (r) { return r.json(); })
          .then(function (data) {
            return reg.pushManager.getSubscription().then(function (sub) {
              if (sub) return sub;
              return reg.pushManager.subscribe({
                userVisibleOnly: true,
                applicationServerKey: urlBase64ToUint8Array(data.key)
              });
            });
          });
      })
      .then(function (sub) {
        var json = sub.toJSON();
        return fetch("/api/push/subscribe", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ endpoint: json.endpoint, keys: json.keys })
        });
      });
  }

  function requestPermission(handler) {
    try {
      var result = Notification.requestPermission(handler);
      if (result && typeof result.then === "function") {
        result.then(handler);
      }
    } catch (e) {
      /* 老浏览器走回调形式 */
    }
  }

  function initAlarmUI() {
    if (!enableBtn) return;
    if (!("Notification" in window)) {
      setState("当前浏览器不支持系统通知，仅支持应用内弹窗提醒");
      return;
    }
    if (Notification.permission === "granted") {
      setState("到期闹钟已开启");
      if (testBtn) testBtn.hidden = false;
      if ("serviceWorker" in navigator && "PushManager" in window) {
        subscribePush().catch(function () {});
      }
    } else if (Notification.permission === "denied") {
      setState("通知权限已被禁用，请在浏览器设置里打开");
    } else {
      enableBtn.hidden = false;
    }
  }

  if (enableBtn) {
    enableBtn.addEventListener("click", function () {
      requestPermission(function (perm) {
        if (perm !== "granted") {
          setState("未获得通知权限");
          return;
        }
        var supportsPush = "serviceWorker" in navigator && "PushManager" in window;
        if (!supportsPush) {
          setState("已开启：应用打开时弹窗提醒");
          enableBtn.hidden = true;
          return;
        }
        subscribePush()
          .then(function () {
            setState("到期闹钟已开启（关闭应用也会推送）");
            enableBtn.hidden = true;
            if (testBtn) testBtn.hidden = false;
          })
          .catch(function (err) {
            setState("推送订阅失败：" + ((err && err.message) || err));
          });
      });
    });
  }

  if (testBtn) {
    testBtn.addEventListener("click", function () {
      testBtn.disabled = true;
      fetch("/api/push/test", { method: "POST" })
        .then(function (r) { return r.json(); })
        .then(function (data) {
          if (data.ok) {
            alert("测试通知已发送，请查看手机通知栏（可能需要几秒）");
          } else {
            alert("发送失败：" + (data.error || (data.errors || []).join(" / ") || "未知原因"));
          }
        })
        .catch(function (e) { alert("请求失败：" + e.message); })
        .then(function () { testBtn.disabled = false; });
    });
  }

  initAlarmUI();

  /* ---------------- 应用内到期提醒 ---------------- */
  var mask = $("reminder-mask");
  if (!mask) return;

  var body = $("reminder-body");
  var okBtn = $("reminder-ok");
  var seen = {};
  var queue = [];
  var showing = false;

  /* 800Hz 蜂鸣 600ms，对应桌面版 winsound.Beep(800, 600) */
  function playBeep() {
    try {
      var Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx) return;
      var ctx = new Ctx();
      var osc = ctx.createOscillator();
      var gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.value = 800;
      gain.gain.value = 0.14;
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start();
      osc.stop(ctx.currentTime + 0.6);
      setTimeout(function () {
        try { ctx.close(); } catch (e) { /* ignore */ }
      }, 1200);
    } catch (e) {
      /* 浏览器可能限制自动播放，忽略 */
    }
  }

  function notifySystem(text) {
    if (!("Notification" in window) || Notification.permission !== "granted") return;
    if (!("serviceWorker" in navigator)) return;
    navigator.serviceWorker.ready
      .then(function (reg) {
        reg.showNotification("任务到期提醒", {
          body: text,
          icon: "/static/icons/icon-192.png",
          badge: "/static/icons/icon-192.png",
          tag: "ptms-inapp",
          vibrate: [300, 120, 300]
        });
      })
      .catch(function () {});
  }

  function showNext() {
    if (showing || queue.length === 0) return;
    var task = queue.shift();
    showing = true;
    var text = "【到期提醒】任务：" + task.title + "\n截止日期：" + task.deadline;
    body.textContent = text;
    mask.hidden = false;
    playBeep();
    if (document.hidden) notifySystem(text);
  }

  function closeModal() {
    mask.hidden = true;
    showing = false;
    showNext();
  }

  okBtn.addEventListener("click", closeModal);
  mask.addEventListener("click", function (event) {
    if (event.target === mask) closeModal();
  });
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && !mask.hidden) closeModal();
  });

  function poll() {
    fetch("/api/reminders", { headers: { Accept: "application/json" } })
      .then(function (res) { return res.ok ? res.json() : null; })
      .then(function (data) {
        if (!data || !data.tasks) return;
        data.tasks.forEach(function (task) {
          var key = String(task.id);
          if (seen[key]) return;
          seen[key] = true;
          queue.push(task);
        });
        showNext();
      })
      .catch(function () { /* 网络异常忽略，下次再试 */ });
  }

  poll();
  setInterval(poll, 60000);
})();
