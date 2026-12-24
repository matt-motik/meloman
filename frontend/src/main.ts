import './assets/main.css'

import { createApp } from 'vue'
import { createPinia } from 'pinia'

import App from './App.vue'
import router from './router'
import { setSignedOutHandler } from './api/client'
import { useAuthStore } from './stores/auth'

const app = createApp(App)

app.use(createPinia())
app.use(router)

// Если токены не обновились, открывается экран входа, а текущий адрес запоминается.
// При первой навигации (у маршрута нет имени) вход открывает router-guard.
setSignedOutHandler(() => {
  useAuthStore().reset()
  const route = router.currentRoute.value
  if (route.name && route.name !== 'login') {
    router.push({ name: 'login', query: { next: route.fullPath } })
  }
})

app.mount('#app')
