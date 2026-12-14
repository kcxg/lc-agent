import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import 'element-plus/theme-chalk/dark/css-vars.css'
import App from './App.vue'
import { consumeEmbedToken } from './embedToken'
import './style.css'
import './styles/markdown-theme.css'

// 地址里带着别的系统给的短期 token 时先取走，再加载路由：router 模块在创建时就把当前地址
// 记成初始路由（createWebHashHistory），静态 import 会把这一步提到取 token 之前，初始导航
// 随即把带 token 的地址写回地址栏。所以取走 token 必须先发生，router 用动态 import
consumeEmbedToken(
  window.location.hash,
  window.localStorage,
  (hash) => window.history.replaceState(null, '', window.location.pathname + window.location.search + hash),
)

const [{ default: router }] = await Promise.all([import('./router')])
const app = createApp(App)
app.use(createPinia())
app.use(router)
app.use(ElementPlus)
app.mount('#app')
