import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const root = dirname(dirname(fileURLToPath(import.meta.url)))
const read = path => readFileSync(join(root, path), 'utf8')

const files = {
  main: read('src/main.ts'),
  embedToken: read('src/embedToken.ts'),
  authStore: read('src/stores/auth.ts'),
  app: read('src/App.vue'),
}

const failures = []
function expectIncludes(name, content, expected) {
  if (!content.includes(expected)) failures.push(`${name} 缺少: ${expected}`)
}
function expectMatch(name, content, pattern, message) {
  if (!pattern.test(content)) failures.push(`${name} ${message}`)
}
function expectNotMatch(name, content, pattern, message) {
  if (pattern.test(content)) failures.push(`${name} ${message}`)
}
function expectEqual(name, actual, expected) {
  if (JSON.stringify(actual) !== JSON.stringify(expected)) {
    failures.push(`${name}: 期望 ${JSON.stringify(expected)}，实际 ${JSON.stringify(actual)}`)
  }
}

// 结构：先取走地址里的 token（replaceState 换地址，不触发路由跳转），再加载路由模块——
// router 静态 import 会被提升到取 token 之前，其初始导航又把带 token 的地址写回地址栏
// （2026-12-14 生产实测发现），所以 router 必须在取走 token 之后动态 import
expectIncludes('main.ts', files.main, "import { consumeEmbedToken } from './embedToken'")
expectMatch(
  'main.ts',
  files.main,
  /consumeEmbedToken\([\s\S]*?\n\)\n\s*\nconst \[\{ default: router \}\] = await Promise\.all\(\[import\('\.\/router'\)\]\)/,
  '应在取走 token 之后动态加载 router',
)
expectNotMatch('main.ts', files.main, /^import router from ['"]\.\/router['"]/m, 'router 不能静态 import（会被提升到取 token 之前）')
expectIncludes('main.ts', files.main, 'window.history.replaceState(')
expectIncludes('main.ts', files.main, 'window.location.hash')
expectIncludes('main.ts', files.main, 'window.localStorage')
// 存储的键要与登录态读取的是同一个，否则取走的 token 没人用
expectIncludes('embedToken.ts', files.embedToken, "export const TOKEN_KEY = 'token'")
expectIncludes('auth.ts', files.authStore, "localStorage.getItem('token')")

// 嵌入视图（embed=1）：左右面板按收起起步，且不把这次的不是使用者所选写进偏好
expectIncludes('embedToken.ts', files.embedToken, 'export function isEmbedView(')
expectIncludes('embedToken.ts', files.embedToken, "get('embed') === '1'")
expectIncludes('App.vue', files.app, 'const sidebarCollapsed = ref(isEmbedView())')
expectIncludes('App.vue', files.app, 'rightCollapsed.value = isEmbedView() || loadRightCollapsed()')
expectMatch(
  'App.vue',
  files.app,
  /watch\(rightCollapsed, \(v\) => \{\s*if \(isEmbedView\(\)\) return/,
  '嵌入视图里不应把面板初始收起写进使用者偏好',
)

// 直接执行取 token 的逻辑，确认各种地址形态都处理对
let embedToken
try {
  embedToken = await import(pathToFileURL(join(root, 'src/embedToken.ts')).href)
} catch (e) {
  failures.push(`embedToken.ts 无法执行: ${e.message}`)
}

if (embedToken) {
  const run = (hash, { writable = true } = {}) => {
    const calls = { stored: [], replacedWith: [] }
    const storage = {
      setItem(key, value) {
        if (!writable) throw new Error('SecurityError')
        calls.stored.push([key, value])
      },
    }
    const token = embedToken.consumeEmbedToken(hash, storage, next => calls.replacedWith.push(next))
    return { token, ...calls }
  }

  // 常规：#/c/<会话 id>?token=<短期 token>
  expectEqual('常规地址', run('#/c/s-1?token=t1'), {
    token: 't1', stored: [['token', 't1']], replacedWith: ['#/c/s-1'],
  })

  // token 不在末尾、前后还有别的参数：其余参数原样保留，顺序不变
  expectEqual('token 在最前', run('#/c/s-1?token=t1&x=1').replacedWith, ['#/c/s-1?x=1'])
  expectEqual('token 在最后', run('#/c/s-1?x=1&token=t1').replacedWith, ['#/c/s-1?x=1'])
  expectEqual('token 在中间', run('#/c/s-1?x=1&token=t1&y=2').replacedWith, ['#/c/s-1?x=1&y=2'])

  // 没带 token 的地址一动不动：不写存储，也不换地址
  for (const hash of ['', '#/', '#/c/s-1', '#/c/s-1?x=1', '#/c/s-1?tokens=t1', '#/c/s-1?token=']) {
    expectEqual(`不带 token 的地址 ${JSON.stringify(hash)}`, run(hash), {
      token: null, stored: [], replacedWith: [],
    })
  }

  // 浏览器不让写本地存储：照样取走并换掉地址，不抛错（按未登录启动）
  expectEqual('本地存储不可写', run('#/c/s-1?token=t1', { writable: false }), {
    token: 't1', stored: [], replacedWith: ['#/c/s-1'],
  })

  // 取出的 token 是解码后的值
  expectEqual('URL 编码的 token', run('#/c/s-1?token=a%2Bb').token, 'a+b')

  // embed=1 标记：带它才是嵌入视图；token 取走后它留在地址里（isEmbedView 靠它识别）
  expectEqual('embed=1 识别为嵌入视图', embedToken.isEmbedView('#/c/s-1?token=t&embed=1'), true)
  expectEqual('embed=0 不是嵌入视图', embedToken.isEmbedView('#/c/s-1?embed=0'), false)
  expectEqual('没有 embed 参数', embedToken.isEmbedView('#/c/s-1?token=t'), false)
  expectEqual('没有查询串', embedToken.isEmbedView('#/c/s-1'), false)
  expectEqual('embed=1 的地址取走 token 后仍是嵌入视图',
    (() => {
      let rest = ''
      embedToken.consumeEmbedToken('#/c/s-1?token=t&embed=1', { setItem: () => {} }, (next) => { rest = next })
      return embedToken.isEmbedView(rest)
    })(),
    true,
  )
}

if (failures.length > 0) {
  console.error('嵌入登录态前端契约测试失败:')
  for (const failure of failures) console.error(`- ${failure}`)
  process.exit(1)
}
console.log('嵌入登录态前端契约测试通过')
