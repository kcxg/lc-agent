import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import 'element-plus/theme-chalk/dark/css-vars.css'
import App from './App.vue'
import router from './router'
import { consumeEmbedToken } from './embedToken'
import './style.css'
import './styles/markdown-theme.css'

// 地址里带着别的系统给的短期 token 时先取走：登录态要在应用（尤其是登录态仓库）创建之前就位
consumeEmbedToken(
  window.location.hash,
  window.localStorage,
  (hash) => window.history.replaceState(null, '', window.location.pathname + window.location.search + hash),
)

const app = createApp(App)
app.use(createPinia())
app.use(router)
app.use(ElementPlus)
app.mount('#app')
