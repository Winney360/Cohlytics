import axios from 'axios'

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || '/api/v1'

const TOKEN_STORAGE_KEY = 'cohlytics_tokens'
const ORG_STORAGE_KEY = 'cohlytics_active_org_id'

export function getStoredTokens() {
  try {
    const raw = localStorage.getItem(TOKEN_STORAGE_KEY)
    return raw ? JSON.parse(raw) : null
  } catch {
    return null
  }
}

export function setStoredTokens(tokens) {
  if (!tokens) {
    localStorage.removeItem(TOKEN_STORAGE_KEY)
    return
  }
  localStorage.setItem(TOKEN_STORAGE_KEY, JSON.stringify(tokens))
}

export function getStoredOrgId() {
  return localStorage.getItem(ORG_STORAGE_KEY)
}

export function setStoredOrgId(orgId) {
  if (orgId === null || orgId === undefined || orgId === '') {
    localStorage.removeItem(ORG_STORAGE_KEY)
    return
  }
  localStorage.setItem(ORG_STORAGE_KEY, String(orgId))
}

export function clearSessionStorage() {
  localStorage.removeItem(TOKEN_STORAGE_KEY)
  localStorage.removeItem(ORG_STORAGE_KEY)
}

const apiClient = axios.create({
  baseURL: API_BASE_URL,
  headers: {
    'Content-Type': 'application/json',
  },
})

apiClient.interceptors.request.use((config) => {
  const tokens = getStoredTokens()
  if (tokens?.access) {
    config.headers.Authorization = `Bearer ${tokens.access}`
  }
  const activeOrgId = getStoredOrgId()
  if (activeOrgId) {
    config.headers['X-Organization-ID'] = activeOrgId
  }
  return config
})

let refreshPromise = null

apiClient.interceptors.response.use(
  (response) => response,
  async (error) => {
    const originalRequest = error.config
    const status = error.response?.status

    if (
      status !== 401 ||
      !originalRequest ||
      originalRequest._retry ||
      originalRequest.url?.includes('/auth/login/') ||
      originalRequest.url?.includes('/auth/refresh/')
    ) {
      return Promise.reject(error)
    }

    const tokens = getStoredTokens()
    if (!tokens?.refresh) {
      clearSessionStorage()
      return Promise.reject(error)
    }

    originalRequest._retry = true
    try {
      if (!refreshPromise) {
        refreshPromise = axios
          .post(`${API_BASE_URL}/auth/refresh/`, { refresh: tokens.refresh })
          .then((res) => {
            const updated = {
              access: res.data.access,
              refresh: res.data.refresh || tokens.refresh,
            }
            setStoredTokens(updated)
            return updated
          })
          .finally(() => {
            refreshPromise = null
          })
      }

      const freshTokens = await refreshPromise
      originalRequest.headers.Authorization = `Bearer ${freshTokens.access}`
      return apiClient(originalRequest)
    } catch (refreshError) {
      clearSessionStorage()
      return Promise.reject(refreshError)
    }
  },
)

export default apiClient
