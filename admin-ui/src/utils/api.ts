import type { Call, SystemHealth, SystemStatus, Config } from '../types';

const API_BASE = '/api';

async function fetchApi<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      ...options?.headers,
    },
  });

  if (!response.ok) {
    const error = await response.json().catch(() => ({ detail: 'Unknown error' }));
    throw new Error(error.detail || `HTTP ${response.status}`);
  }

  return response.json();
}

export const api = {
  // Health and status
  getHealth: () => fetchApi<SystemHealth>('/health'),
  getStatus: () => fetchApi<SystemStatus>('/status'),

  // Calls
  getActiveCalls: () =>
    fetchApi<{ count: number; calls: Call[] }>('/calls/active'),
  getCallHistory: (limit = 50, offset = 0) =>
    fetchApi<{ total: number; limit: number; offset: number; calls: Call[] }>(
      `/calls/history?limit=${limit}&offset=${offset}`
    ),
  getCall: (callId: string) => fetchApi<Call>(`/calls/${callId}`),
  hangupCall: (callId: string) =>
    fetchApi<{ status: string; message: string }>(`/calls/${callId}/hangup`, {
      method: 'POST',
    }),
  initiateCall: (toNumber: string, botName = 'primary', greeting?: string) =>
    fetchApi<{ status: string; call_id: string; to_number: string }>('/calls/outbound', {
      method: 'POST',
      body: JSON.stringify({
        to_number: toNumber,
        bot_name: botName,
        greeting,
      }),
    }),

  // Config
  getConfig: () =>
    fetchApi<{ config: Config; available_bots: string[]; available_voices: string[] }>(
      '/config'
    ),
  updateConfig: (updates: Partial<Config>) =>
    fetchApi<{ status: string; message: string; updated: Record<string, unknown> }>(
      '/config',
      {
        method: 'PUT',
        body: JSON.stringify(updates),
      }
    ),

  // Events
  getRecentEvents: (limit = 50) =>
    fetchApi<{ count: number; events: unknown[] }>(`/events?limit=${limit}`),
};

export function createWebSocket(onMessage: (event: unknown) => void): WebSocket {
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  const ws = new WebSocket(`${protocol}//${window.location.host}/ws/calls`);

  ws.onmessage = (event) => {
    try {
      const data = JSON.parse(event.data);
      onMessage(data);
    } catch (e) {
      console.error('Failed to parse WebSocket message:', e);
    }
  };

  return ws;
}
