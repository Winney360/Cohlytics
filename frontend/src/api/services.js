import apiClient from './client'

export function extractErrorMessage(err, fallback = 'Something went wrong. Please try again.') {
  const data = err?.response?.data
  if (!data) return err?.message || fallback
  if (typeof data === 'string') return data
  if (data.detail) return data.detail
  const firstKey = Object.keys(data)[0]
  if (firstKey) {
    const val = data[firstKey]
    if (Array.isArray(val) && val.length > 0) return `${firstKey}: ${val[0]}`
    if (typeof val === 'string') return `${firstKey}: ${val}`
  }
  return fallback
}

export const authApi = {
  login: (payload) => apiClient.post('/auth/login/', payload),
  register: (payload) => apiClient.post('/auth/register/', payload),
  createInvitation: (payload) => apiClient.post('/auth/invitations/', payload),
  acceptInvitation: (payload) => apiClient.post('/auth/invitations/accept/', payload),
  invitationDetails: (token) => apiClient.get('/auth/invitations/accept/', { params: { token } }),
  listInvitations: () => apiClient.get('/auth/invitations/'),
  logout: (refresh) => apiClient.post('/auth/logout/', { refresh }),
  me: () => apiClient.get('/auth/me/'),
  switchOrganization: (organizationId) =>
    apiClient.post('/auth/switch-organization/', { organization_id: organizationId }),
}

export const orgsApi = {
  list: () => apiClient.get('/orgs/'),
  create: (payload) => apiClient.post('/orgs/', payload),
  current: () => apiClient.get('/orgs/current/'),
  listMembers: () => apiClient.get('/orgs/members/', { params: { page_size: 100 } }),
  addMember: (payload) => apiClient.post('/orgs/members/', payload),
  recommendPlan: (payload) => apiClient.post('/orgs/recommend-plan/', payload),
  completeOnboarding: (payload) => apiClient.post('/orgs/onboarding/complete/', payload),
  subscription: () => apiClient.get('/orgs/subscription/'),
}

export const cohortsApi = {
  listPrograms: () => apiClient.get('/programs/', { params: { page_size: 100 } }),
  createProgram: (payload) => apiClient.post('/programs/', payload),
  listCohorts: () => apiClient.get('/cohorts/', { params: { page_size: 100 } }),
  createCohort: (payload) => apiClient.post('/cohorts/', payload),
  listGroups: (params) => apiClient.get('/groups/', { params: { page_size: 100, ...params } }),
  createGroup: (payload) => apiClient.post('/groups/', payload),
  listEnrollments: (params) =>
    apiClient.get('/enrollments/', { params: { page_size: 100, ...params } }),
  createEnrollment: (payload) => apiClient.post('/enrollments/', payload),
  listSessions: (params) => apiClient.get('/sessions/', { params: { page_size: 100, ...params } }),
  createSession: (payload) => apiClient.post('/sessions/', payload),
  publishSession: (id) => apiClient.post(`/sessions/${id}/publish/`),
  openAttendance: (id) => apiClient.post(`/sessions/${id}/open_attendance/`),
  closeAttendance: (id) => apiClient.post(`/sessions/${id}/close_attendance/`),
  cancelSession: (id) => apiClient.post(`/sessions/${id}/cancel/`),
}

export const attendanceApi = {
  list: (params) => apiClient.get('/attendance/', { params: { page_size: 200, ...params } }),
  bulkRecord: (payload) => apiClient.post('/attendance/bulk-record/', payload),
  checkIn: (sessionId) =>
    apiClient.post('/attendance/check-in/', {
      session: sessionId,
      verification_details: { method: 'self_checkin', source: 'web_ui' },
    }),
  verify: (id, payload) => apiClient.post(`/attendance/${id}/verify/`, payload),
  listProgress: (params) => apiClient.get('/progress/', { params }),
  listMilestones: (params) =>
    apiClient.get('/milestones/', { params: { page_size: 100, ...params } }),
  progressRecords: (params) => apiClient.get('/progress-records/', { params: { page_size: 100, ...params } }),
}

export const analyticsApi = {
  overview: () => apiClient.get('/analytics/overview/'),
  cohortDetail: (cohortId) => apiClient.get(`/analytics/cohorts/${cohortId}/`),
  groupDetail: (groupId) => apiClient.get(`/analytics/groups/${groupId}/`),
  cohortRisk: (cohortId, params) =>
    apiClient.get(`/analytics/cohorts/${cohortId}/risk/`, { params }),
  evaluateRisk: (cohortId) => apiClient.post(`/analytics/cohorts/${cohortId}/evaluate-risk/`),
  listInterventions: (params) => apiClient.get('/analytics/interventions/', { params: { page_size: 100, ...params } }),
  createIntervention: (payload) => apiClient.post('/analytics/interventions/', payload),
  updateIntervention: (id, payload) => apiClient.patch(`/analytics/interventions/${id}/`, payload),
}

export const notificationsApi = {
  listAnnouncements: (params) =>
    apiClient.get('/announcements/', { params: { page_size: 50, ...params } }),
  createAnnouncement: (payload) => apiClient.post('/announcements/', payload),
  listNotifications: (params) =>
    apiClient.get('/notifications/', { params: { page_size: 50, ...params } }),
  unreadCount: () => apiClient.get('/notifications/unread-count/'),
  markRead: (id) => apiClient.post(`/notifications/${id}/mark-read/`),
  markAllRead: () => apiClient.post('/notifications/mark-all-read/'),
  sendSessionReminder: (sessionId, message = '') =>
    apiClient.post('/notifications/session-reminders/', { session: sessionId, message }),
}
