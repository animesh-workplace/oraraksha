import { proxyRequest } from 'h3'

export default defineEventHandler((event) => {
  const origin = (process.env.API_INTERNAL_ORIGIN || 'http://127.0.0.1:8000').replace(/\/+$/, '')
  const target = `${origin}${event.path}`
  return proxyRequest(event, target)
})
