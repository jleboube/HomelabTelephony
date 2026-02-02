import { useEffect, useState } from 'react';
import { Phone, PhoneCall, Clock, Users, Activity, Settings } from 'lucide-react';
import { api } from '../utils/api';
import { useWebSocket } from '../hooks/useWebSocket';
import { StatusBadge } from './StatusBadge';
import type { SystemHealth, SystemStatus, Call } from '../types';

interface DashboardProps {
  onNavigate: (view: string) => void;
}

export function Dashboard({ onNavigate }: DashboardProps) {
  const [health, setHealth] = useState<SystemHealth | null>(null);
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [activeCalls, setActiveCalls] = useState<Call[]>([]);
  const [error, setError] = useState<string | null>(null);

  const { connected } = useWebSocket((event) => {
    if (event.event_type === 'initial_state') {
      setActiveCalls((event.data as { active_calls: Call[] }).active_calls || []);
    }
  });

  useEffect(() => {
    const fetchData = async () => {
      try {
        const [healthData, statusData, callsData] = await Promise.all([
          api.getHealth(),
          api.getStatus(),
          api.getActiveCalls(),
        ]);
        setHealth(healthData);
        setStatus(statusData);
        setActiveCalls(callsData.calls);
        setError(null);
      } catch (e) {
        setError(e instanceof Error ? e.message : 'Failed to fetch data');
      }
    };

    fetchData();
    const interval = setInterval(fetchData, 10000);
    return () => clearInterval(interval);
  }, []);

  if (error) {
    return (
      <div className="p-6">
        <div className="bg-red-50 border border-red-200 rounded-lg p-4">
          <h3 className="text-red-800 font-medium">Error loading dashboard</h3>
          <p className="text-red-600 text-sm mt-1">{error}</p>
        </div>
      </div>
    );
  }

  return (
    <div className="p-6 space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-gray-900">Dashboard</h1>
          <p className="text-gray-500 text-sm mt-1">
            OpenClaw Telephony System Overview
          </p>
        </div>
        <div className="flex items-center gap-2">
          <span
            className={`inline-flex items-center px-2 py-1 rounded text-xs ${
              connected ? 'bg-green-100 text-green-800' : 'bg-gray-100 text-gray-800'
            }`}
          >
            <span
              className={`w-2 h-2 mr-1.5 rounded-full ${
                connected ? 'bg-green-400' : 'bg-gray-400'
              }`}
            />
            {connected ? 'Live' : 'Offline'}
          </span>
        </div>
      </div>

      {/* Stats Grid */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
        <StatCard
          icon={<PhoneCall className="w-5 h-5 text-blue-600" />}
          title="Active Calls"
          value={activeCalls.length.toString()}
          onClick={() => onNavigate('calls')}
        />
        <StatCard
          icon={<Phone className="w-5 h-5 text-green-600" />}
          title="Calls Today"
          value={status?.total_calls_today?.toString() || '0'}
          onClick={() => onNavigate('history')}
        />
        <StatCard
          icon={<Clock className="w-5 h-5 text-purple-600" />}
          title="Avg Duration"
          value={`${Math.round(status?.average_call_duration || 0)}s`}
        />
        <StatCard
          icon={<Users className="w-5 h-5 text-orange-600" />}
          title="Connected Clients"
          value={health?.connected_clients?.toString() || '0'}
        />
      </div>

      {/* System Status */}
      <div className="bg-white rounded-lg shadow">
        <div className="px-4 py-3 border-b border-gray-200">
          <h2 className="text-lg font-medium text-gray-900">System Status</h2>
        </div>
        <div className="p-4">
          {health ? (
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <span className="text-gray-600">Overall Status</span>
                <StatusBadge status={health.status} />
              </div>
              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                <ComponentCard
                  name="Admin API"
                  status={health.components.admin_api.status}
                />
                <ComponentCard
                  name="Voice Agent"
                  status={health.components.voice_agent.status}
                  extra={
                    health.components.voice_agent.active_calls !== undefined
                      ? `${health.components.voice_agent.active_calls} calls`
                      : undefined
                  }
                />
                <ComponentCard
                  name="Shim Server"
                  status={health.components.shim_server.status}
                />
              </div>
              {!health.config.valid && (
                <div className="bg-yellow-50 border border-yellow-200 rounded-lg p-3 mt-4">
                  <h4 className="text-yellow-800 font-medium text-sm">
                    Configuration Warnings
                  </h4>
                  <ul className="text-yellow-700 text-sm mt-1 list-disc list-inside">
                    {health.config.errors.map((err, i) => (
                      <li key={i}>{err}</li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          ) : (
            <div className="text-gray-500 text-center py-4">Loading...</div>
          )}
        </div>
      </div>

      {/* Active Calls */}
      <div className="bg-white rounded-lg shadow">
        <div className="px-4 py-3 border-b border-gray-200 flex items-center justify-between">
          <h2 className="text-lg font-medium text-gray-900">Active Calls</h2>
          <button
            onClick={() => onNavigate('dialer')}
            className="px-3 py-1.5 bg-blue-600 text-white text-sm rounded-lg hover:bg-blue-700"
          >
            New Call
          </button>
        </div>
        <div className="p-4">
          {activeCalls.length > 0 ? (
            <div className="space-y-3">
              {activeCalls.map((call) => (
                <ActiveCallCard
                  key={call.call_id}
                  call={call}
                  onView={() => onNavigate(`call:${call.call_id}`)}
                />
              ))}
            </div>
          ) : (
            <div className="text-gray-500 text-center py-8">
              <Phone className="w-12 h-12 mx-auto text-gray-300 mb-2" />
              <p>No active calls</p>
            </div>
          )}
        </div>
      </div>

      {/* Quick Actions */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <QuickAction
          icon={<Phone className="w-5 h-5" />}
          label="Make Call"
          onClick={() => onNavigate('dialer')}
        />
        <QuickAction
          icon={<Activity className="w-5 h-5" />}
          label="Call History"
          onClick={() => onNavigate('history')}
        />
        <QuickAction
          icon={<Settings className="w-5 h-5" />}
          label="Settings"
          onClick={() => onNavigate('settings')}
        />
        <QuickAction
          icon={<Activity className="w-5 h-5" />}
          label="View Logs"
          onClick={() => onNavigate('logs')}
        />
      </div>
    </div>
  );
}

function StatCard({
  icon,
  title,
  value,
  onClick,
}: {
  icon: React.ReactNode;
  title: string;
  value: string;
  onClick?: () => void;
}) {
  return (
    <div
      className={`bg-white rounded-lg shadow p-4 ${
        onClick ? 'cursor-pointer hover:shadow-md transition-shadow' : ''
      }`}
      onClick={onClick}
    >
      <div className="flex items-center gap-3">
        <div className="p-2 bg-gray-100 rounded-lg">{icon}</div>
        <div>
          <p className="text-sm text-gray-500">{title}</p>
          <p className="text-2xl font-semibold text-gray-900">{value}</p>
        </div>
      </div>
    </div>
  );
}

function ComponentCard({
  name,
  status,
  extra,
}: {
  name: string;
  status: 'ok' | 'unreachable' | 'error';
  extra?: string;
}) {
  return (
    <div className="bg-gray-50 rounded-lg p-3">
      <div className="flex items-center justify-between">
        <span className="text-gray-700 font-medium">{name}</span>
        <StatusBadge status={status} />
      </div>
      {extra && <p className="text-gray-500 text-sm mt-1">{extra}</p>}
    </div>
  );
}

function ActiveCallCard({ call, onView }: { call: Call; onView: () => void }) {
  return (
    <div className="flex items-center justify-between bg-gray-50 rounded-lg p-3">
      <div className="flex items-center gap-3">
        <div className="w-10 h-10 bg-green-100 rounded-full flex items-center justify-center">
          <PhoneCall className="w-5 h-5 text-green-600" />
        </div>
        <div>
          <p className="font-medium text-gray-900">
            {call.caller_number || 'Unknown'}
          </p>
          <p className="text-sm text-gray-500">
            Bot: {call.bot_name} | {Math.round(call.duration_seconds)}s
          </p>
        </div>
      </div>
      <button
        onClick={onView}
        className="px-3 py-1.5 bg-white border border-gray-300 text-gray-700 text-sm rounded-lg hover:bg-gray-50"
      >
        View
      </button>
    </div>
  );
}

function QuickAction({
  icon,
  label,
  onClick,
}: {
  icon: React.ReactNode;
  label: string;
  onClick: () => void;
}) {
  return (
    <button
      onClick={onClick}
      className="bg-white rounded-lg shadow p-4 hover:shadow-md transition-shadow flex items-center gap-3"
    >
      <div className="p-2 bg-gray-100 rounded-lg text-gray-600">{icon}</div>
      <span className="font-medium text-gray-700">{label}</span>
    </button>
  );
}
