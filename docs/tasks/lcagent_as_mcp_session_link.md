# lcagent_as_mcp：回传会话 id 与嵌入登录态

让调用方（当前是 alarm_agent 告警分析网关）能回到 MCP 调用在 lc-agent 里产生的那次会话，
并把会话页面嵌进自己的系统继续对话。承接 [lcagent_as_mcp.md](lcagent_as_mcp.md)。

## 1. tools/call 回传会话 id

`invoke_lca_agent` 成功时，结果里带这次运行的会话 id：

```json
{
  "content": [{"type": "text", "text": "……"}],
  "_meta": {"lc_session_id": "<会话 id>"}
}
```

- 一次 `tools/call` = 一个新会话（§3.6 非目标不变），会话先建后跑，所以 id 一定有。
- 只有成功才回传。失败的运行、参数错误、agent 不存在、未知工具仍是普通文本结果，不带 `_meta`。
- `_meta` 是 MCP `CallToolResult` 的标准字段，不认识它的客户端会直接忽略。
- 会话页面地址是 `<前端基址>/#/c/<会话 id>`，由调用方自己拼。

## 2. 短期 token：`POST /api/auth/embed-token`

会话接口要 Bearer 登录态，而嵌入页面跑在调用方的页面里、由调用方的服务器代为登录。
做法是调用方服务器用自己的 lc-agent 账号登录，再把一个**短期 token** 交到浏览器：

- 请求带登录 token（`Authorization: Bearer <登录 token>`），返回
  `{"token": "<短期 token>", "expires_in": 7200}`。
- 短期 token 与登录 token 同一个账号、同样的权限，有效期 2 小时
  （`EMBED_TOKEN_EXPIRE_HOURS`），payload 里带 `scope: "embed"`。
- **短期 token 不能再换 token**（返回 403）。否则拿着它在到期前不断续换，
  「2 小时」就名存实亡。登录 token（7 天）不出调用方的服务器。
- 未登录返回 401。

## 3. 前端取走地址里的 token

调用方给的页面地址形如 `/#/c/<会话 id>?token=<短期 token>`：token 放在 `#` 之后，
不会随请求发给 lc-agent 服务器，也不进服务端访问日志。前端在创建应用之前（`src/main.ts`）
调用 `src/embedToken.ts` 的 `consumeEmbedToken`：

- 把 token 写进 `localStorage`（与登录后存的是同一个键），之后的请求照常带上它；
- 用 `history.replaceState` 把地址换成去掉 token 的地址——刷新不再带着它，复制链接也不会带出去。

地址里带了 token 就以它为准，会覆盖该浏览器已有的登录态；2 小时后到期，页面回到登录页。

网关打开的地址还会带 `embed=1`（嵌入抽屉、企业微信点开的跳转）：左右面板按收起起步，
把空间留给对话本身。只是本次视图的初始状态，不写使用者的偏好，直接打开本系统时不受影响。

## 4. MCP 会话的可见性

「会话按账号隔离，admin 也不例外」保持不变，例外只有一条：**MCP 服务用户名下的会话对所有
登录用户开放只读与续聊**（消息、traces、文件变更、SSE 对话、sidebar 按 `include_session_id`
的指名水合）。改名、删除、压缩仍然只限本人。

这些会话是每次 MCP 调用机器产生的，没有真人主人；告警分析网关把这类会话嵌入自己的控制台、
经链接分享给群成员，进入的人都用自己（或网关配置的）SRE 账号，如果仍按主人隔离，任何真实
账号读 MCP 会话都是 403，嵌入与续聊都走不通。
