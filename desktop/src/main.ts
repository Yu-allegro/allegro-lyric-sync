import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import './styles/main.css'

const app = createApp(App)
const pinia = createPinia()
app.use(pinia)

if (import.meta.env.DEV && window.location.search.includes('ui_preview=')) {
  void import('./dev/uiPreview').then(({ applyUiPreviewFromLocation }) => {
    applyUiPreviewFromLocation(pinia)
    app.mount('#app')
  })
} else {
  app.mount('#app')
}
