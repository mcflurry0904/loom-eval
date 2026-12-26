"use strict";
const params = new URLSearchParams(location.search);
const slot = params.get("slot") || "phone_01";
const canvas = document.querySelector("canvas");
const ctx = canvas.getContext("2d");
const statusLine = document.querySelector("output");
const dpr = devicePixelRatio || 1;
let width = +params.get("w") || Math.round(innerWidth * dpr);
let height = +params.get("h") || Math.round(innerHeight * dpr);
let ready = false, native = !!window.LOOM_USE_NATIVE;
let targets = null;
const now = () => performance.timeOrigin + performance.now();
const ws = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") +
  location.host + "/ws/target/" + encodeURIComponent(slot));
function send(data) {
  if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(data));
}
const active = new Map();
function reset() {
  canvas.width = width;
  canvas.height = height;
  const size = width / 54;
  ctx.lineWidth = Math.max(width / 540, 1);
  ctx.strokeStyle = "#9CA3AF";
  const points = targets || [.15,.5,.85].flatMap(y => [.15,.5,.85].map(x => [x*width,y*height]));
  for (const [x,y] of points) {
    ctx.beginPath();
    ctx.moveTo(x-size,y); ctx.lineTo(x+size,y);
    ctx.moveTo(x,y-size); ctx.lineTo(x,y+size);
    ctx.stroke();
  }
}
reset();
ws.onopen = () => send({type:"hello", slot_id:slot, screen_px:[width,height],
  viewport_css:[innerWidth,innerHeight], device_pixel_ratio:dpr, user_agent:navigator.userAgent,
  native_bridge:native});
ws.onmessage = ({data}) => {
  const t2 = now(), msg = JSON.parse(data);
  switch (msg.type) {
    case "hello_ack":
      [width,height] = msg.screen_px;
      statusLine.textContent = slot + "  /  正在同步";
      reset(); break;
    case "sync_ping":
      send({...msg,type:"sync_pong",t2_client_ms:t2,t3_client_ms:now()}); break;
    case "sync_ready":
      ready = true;
      statusLine.textContent = slot + "  /  " + width + " × " + height + "  /  已同步"; break;
    case "show_targets": targets = msg.points_px; reset(); break;
    case "clear_canvas": reset(); break;
  }
};
ws.onclose = () => {
  ready = false;
  active.clear();
  statusLine.textContent = slot + "  /  已断开，请检查服务后刷新";
};
function submit(events) {
  if (!ready || !events.length) return;
  send({type:"touch_batch",slot_id:slot,events,native_bridge:native});
  for (const e of events) {
    ctx.beginPath();
    ctx.fillStyle = e.action === "down" ? "#2563EB" : "#0D9488";
    ctx.arc(e.x_px,e.y_px,width / (e.action === "down" ? 105 : 220),0,Math.PI*2);
    ctx.fill();
  }
}
const radii = new Map();
for (const type of ["touchstart","touchmove","touchend","touchcancel"]) {
  canvas.addEventListener(type, e => {
    for (const touch of e.changedTouches) {
      if (type === "touchstart" || type === "touchmove") radii.set(touch.identifier,touch);
      else radii.delete(touch.identifier);
    }
  }, {passive:true});
}
for (const action of ["down","move","up","cancel"]) {
  canvas.addEventListener("pointer"+action, e => {
    if (!ready || native) return;
    if (action === "down") {
      // Only use event timestamps for elapsed time within this pointer's stroke.
      active.set(e.pointerId, {anchor: now(), downStamp: e.timeStamp});
      canvas.setPointerCapture(e.pointerId);
    }
    const stroke = active.get(e.pointerId);
    if (!stroke) return;
    const {anchor, downStamp} = stroke;
    if (action === "up" || action === "cancel") active.delete(e.pointerId);
    const samples = action === "move" ? e.getCoalescedEvents?.() : null;
    const rect = canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const sx = width / rect.width, sy = height / rect.height;
    const touch = radii.size === 1 ? radii.values().next().value : null;
    submit((samples?.length ? samples : [e]).map(p => {
      const x = (touch?.radiusX * 2 || (p.width > 1 ? p.width : 0))*sx;
      const y = (touch?.radiusY * 2 || (p.height > 1 ? p.height : 0))*sy;
      return {action, x_px:(p.clientX - rect.left) * sx, y_px:(p.clientY - rect.top) * sy,
        pointer_id:e.pointerId, t_client_ms:anchor + (p.timeStamp - downStamp), pressure:p.pressure,
        touch_major:Math.max(x,y)||null,touch_minor:Math.min(x,y)||null};
    }));
  });
}
window.__LOOM_NATIVE_TOUCH__ = input => {
  native = true;
  submit([].concat(input).map(p => ({...p,touch_major:p.touchMajor ?? p.touch_major,
    touch_minor:p.touchMinor ?? p.touch_minor,t_client_ms:p.t_client_ms ?? now()})));
};
