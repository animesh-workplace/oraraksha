export interface AuthUser {
  id: number
  username: string
  role: 'researcher' | 'admin'
  is_active: boolean
}

export function useAuth() {
  const user = useState<AuthUser | null>('oraraksha_user', () => null)
  const token = useAuthToken()

  async function refreshUser(): Promise<AuthUser | null> {
    try {
      const me = await apiFetch<AuthUser>('/auth/me')
      user.value = me
      return me
    } catch {
      user.value = null
      return null
    }
  }

  async function login(username: string, password: string): Promise<AuthUser> {
    const res = await apiFetch<{ user: AuthUser; access_token: string }>('/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    })
    user.value = res.user
    token.value = res.access_token
    if (import.meta.client && useRuntimeConfig().public.desktopMode) {
      localStorage.setItem('oraraksha_bearer', res.access_token)
    }
    return res.user
  }

  async function register(username: string, password: string): Promise<AuthUser> {
    return await apiFetch<AuthUser>('/auth/register', {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    })
  }

  async function logout(): Promise<void> {
    try {
      await apiFetch('/auth/logout', { method: 'POST' })
    } finally {
      user.value = null
      token.value = null
      if (import.meta.client) {
        localStorage.removeItem('oraraksha_bearer')
      }
    }
  }

  return { user, login, register, logout, refreshUser }
}
