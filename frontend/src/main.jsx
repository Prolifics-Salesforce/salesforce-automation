import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './styles/app.css'
import App from './App.jsx'

// Apply the saved/OS theme before first paint to avoid a flash.
const saved = localStorage.getItem('testhub-theme')
document.documentElement.dataset.theme =
  saved || (window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light')

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
