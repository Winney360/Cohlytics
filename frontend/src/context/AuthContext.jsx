import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import {
  clearSessionStorage,
  getStoredOrgId,
  getStoredTokens,
  setStoredOrgId,
  setStoredTokens,
} from '../api/client'
import { authApi, notificationsApi } from '../api/services'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null)
  const [memberships, setMemberships] = useState([])
  const [activeOrg, setActiveOrg] = useState(null)
  const [unreadCount, setUnreadCount] = useState(0)
  const [loading, setLoading] = useState(true)

  const refreshUnreadCount = useCallback(async () => {
    try {
      const res = await notificationsApi.unreadCount()
      setUnreadCount(res.data.unread_count ?? 0)
    } catch {
      setUnreadCount(0)
    }
  }, [])

  const loadSession = useCallback(async () => {
    const tokens = getStoredTokens()
    if (!tokens?.access) {
      setLoading(false)
      return
    }
    try {
      const res = await authApi.me()
      setUser(res.data.user)
      setMemberships(res.data.memberships || [])
      const resolved = res.data.active_organization || null
      setActiveOrg(resolved)
      if (resolved?.id && !getStoredOrgId()) {
        setStoredOrgId(resolved.id)
      }
      if (resolved?.id) {
        await refreshUnreadCount()
      }
    } catch {
      clearSessionStorage()
      setUser(null)
      setMemberships([])
      setActiveOrg(null)
      setUnreadCount(0)
    } finally {
      setLoading(false)
    }
  }, [refreshUnreadCount])

  useEffect(() => {
    loadSession()
  }, [loadSession])

  const login = useCallback(
    async (email, password) => {
      const res = await authApi.login({ email, password })
      setStoredTokens({ access: res.data.access, refresh: res.data.refresh })
      const memList = res.data.memberships || []
      const defaultMem = memList.find((m) => m.is_default) || memList[0] || null
      setStoredOrgId(defaultMem ? defaultMem.organization_id : null)
      await loadSession()
      return res.data
    },
    [loadSession],
  )

  const register = useCallback(
    async (payload) => {
      const res = await authApi.register(payload)
      setStoredTokens({ access: res.data.access, refresh: res.data.refresh })
      const memList = res.data.memberships || []
      const defaultMem = memList.find((m) => m.is_default) || memList[0] || null
      setStoredOrgId(defaultMem ? defaultMem.organization_id : null)
      await loadSession()
      return res.data
    },
    [loadSession],
  )

  const logout = useCallback(async () => {
    const tokens = getStoredTokens()
    try {
      if (tokens?.refresh) {
        await authApi.logout(tokens.refresh)
      }
    } catch {
      // Ignore logout blacklisting failure on expired tokens
    } finally {
      clearSessionStorage()
      setUser(null)
      setMemberships([])
      setActiveOrg(null)
      setUnreadCount(0)
    }
  }, [])

  const switchOrganization = useCallback(
    async (orgId) => {
      setStoredOrgId(orgId)
      const res = await authApi.switchOrganization(Number(orgId))
      setUser(res.data.user)
      setMemberships(res.data.memberships || [])
      setActiveOrg(res.data.active_organization || null)
      await refreshUnreadCount()
      return res.data
    },
    [refreshUnreadCount],
  )

  const value = useMemo(
    () => ({
      user,
      memberships,
      activeOrg,
      activeRole: activeOrg?.role || null,
      unreadCount,
      loading,
      login,
      register,
      logout,
      switchOrganization,
      refreshUnreadCount,
    }),
    [
      user,
      memberships,
      activeOrg,
      unreadCount,
      loading,
      login,
      register,
      logout,
      switchOrganization,
      refreshUnreadCount,
    ],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) {
    throw new Error('useAuth must be used inside AuthProvider')
  }
  return ctx
}
