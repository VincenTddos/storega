// RESTful API：讓其他系統（手機、Excel、別組的程式）不用懂 MQTT 也能用 HTTP GET 拿到資料。
//   GET /api/state    整店狀態（和 sga/system/state 同一份，Node-RED 每秒更新）
//   GET /api/history  過去最多 30 天的每日摘要
// 狀態來源：flow 的 sgaApiState，由「記下最新狀態」節點從 sga/system/state 存進來。
msg.headers = { 'Content-Type': 'application/json; charset=utf-8', 'Access-Control-Allow-Origin': '*' };
const path = (msg.req && msg.req.path) || '';
if (path.endsWith('/history')) {
  msg.payload = { days: flow.get('sgaHistory') || [], ts: Date.now() };
  return msg;
}
const s = flow.get('sgaApiState');
if (!s) {
  msg.statusCode = 503;
  msg.payload = { error: '還沒有整店狀態：請確認入口板子已連上，或稍等一秒再試' };
  return msg;
}
msg.payload = s;
return msg;
