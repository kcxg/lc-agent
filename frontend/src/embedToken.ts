/**
 * 嵌入自动登录：别的系统把本页面嵌进去时，在地址的 # 之后带一个短期 token
 * （例：#/c/<会话 id>?token=<短期 token>）。应用启动前把它取走：
 * - 写进 localStorage，之后的请求照常带上它；
 * - 从地址栏抹掉——刷新页面不再带着它，复制链接也不会把它带出去。
 * 地址里带了 token 就以它为准，覆盖这个浏览器上已有的登录态；短期 token 到期后
 * 页面回到登录页，由使用者自己登录。
 */
export const TOKEN_KEY = 'token'

/** 从 hash 里取出 token，并给出去掉它之后的 hash；没带 token 时返回 null。 */
export function takeEmbedToken(hash: string): { token: string; rest: string } | null {
  const mark = hash.indexOf('?')
  if (mark < 0) {
    return null
  }
  const params = new URLSearchParams(hash.slice(mark + 1))
  const token = params.get(TOKEN_KEY)
  if (!token) {
    return null
  }
  params.delete(TOKEN_KEY)
  const query = params.toString()
  return { token, rest: hash.slice(0, mark) + (query ? `?${query}` : '') }
}

/**
 * 取走地址里的 token：写入本地存储，并把地址栏换成去掉 token 之后的地址。返回取到的 token。
 * 先换地址再写存储：浏览器不让这个页面写本地存储时，按未登录启动，token 也不会留在地址栏里。
 */
export function consumeEmbedToken(
  hash: string,
  storage: Pick<Storage, 'setItem'>,
  replace: (hash: string) => void,
): string | null {
  const taken = takeEmbedToken(hash)
  if (!taken) {
    return null
  }
  replace(taken.rest)
  try {
    storage.setItem(TOKEN_KEY, taken.token)
  } catch {
    // 写不进去就是未登录：页面照常启动
  }
  return taken.token
}

/**
 * 这次是不是别的系统打开的会话视图（地址 hash 查询串里带 embed=1，例：
 * #/c/<会话 id>?token=…&embed=1）。网关的嵌入抽屉与企业微信点开的跳转都带它：
 * 左右面板按收起起步，把空间留给对话本身。只当本次视图的初始状态用——
 * 不写本地存储，使用者在界面上的展开 / 收起照常生效并按原有方式记住。
 */
export function isEmbedView(hash: string = window.location.hash): boolean {
  const mark = hash.indexOf('?')
  if (mark < 0) {
    return false
  }
  return new URLSearchParams(hash.slice(mark + 1)).get('embed') === '1'
}
