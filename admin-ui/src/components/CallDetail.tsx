import { useEffect, useState } from 'react';
import { Phone, Clock, User, Bot, ArrowLeft, PhoneOff } from 'lucide-react';
import { api } from '../utils/api';
import type { Call } from '../types';

interface CallDetailProps {
  callId: string;
  onBack: () => void;
}

export function CallDetail({ callId, onBack }: CallDetailProps) {
  const [call, setCall] = useState<Call | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [hangingUp, setHangingUp] = useState(false);

  useEffect(() => {
    const fetchCall = async () => {
      setLoading(true);
      try {
        const data = await api.getCall(callId);
        setCall(data);
        setError(null);
      } catch (e) {
        setError(e instanceof Error ? e.message : 'Failed to fetch call');
      } finally {
        setLoading(false);
      }
    };

    fetchCall();

    // Poll for active calls
    const interval = setInterval(fetchCall, 2000);
    return () => clearInterval(interval);
  }, [callId]);

  const handleHangup = async () => {
    if (!call?.is_active) return;

    setHangingUp(true);
    try {
      await api.hangupCall(callId);
      // Refresh call data
      const data = await api.getCall(callId);
      setCall(data);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to hang up');
    } finally {
      setHangingUp(false);
    }
  };

  const formatDuration = (seconds: number) => {
    const mins = Math.floor(seconds / 60);
    const secs = Math.round(seconds % 60);
    return mins > 0 ? `${mins}m ${secs}s` : `${secs}s`;
  };

  const formatTime = (timestamp: string) => {
    const date = new Date(timestamp);
    return date.toLocaleTimeString();
  };

  if (loading && !call) {
    return (
      <div className="p-6">
        <div className="animate-pulse space-y-4">
          <div className="bg-gray-200 h-8 w-48 rounded" />
          <div className="bg-gray-200 h-32 rounded-lg" />
          <div className="bg-gray-200 h-64 rounded-lg" />
        </div>
      </div>
    );
  }

  if (error && !call) {
    return (
      <div className="p-6">
        <button
          onClick={onBack}
          className="flex items-center gap-2 text-gray-600 hover:text-gray-900 mb-4"
        >
          <ArrowLeft className="w-5 h-5" />
          Back
        </button>
        <div className="bg-red-50 border border-red-200 rounded-lg p-4">
          <h3 className="text-red-800 font-medium">Error loading call</h3>
          <p className="text-red-600 text-sm mt-1">{error}</p>
        </div>
      </div>
    );
  }

  if (!call) return null;

  return (
    <div className="p-6 space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-4">
          <button
            onClick={onBack}
            className="p-2 hover:bg-gray-100 rounded-lg"
          >
            <ArrowLeft className="w-5 h-5 text-gray-600" />
          </button>
          <div>
            <h1 className="text-2xl font-bold text-gray-900">Call Details</h1>
            <p className="text-gray-500 text-sm">ID: {call.call_id}</p>
          </div>
        </div>
        {call.is_active && (
          <button
            onClick={handleHangup}
            disabled={hangingUp}
            className="flex items-center gap-2 px-4 py-2 bg-red-600 text-white rounded-lg hover:bg-red-700 disabled:opacity-50"
          >
            <PhoneOff className="w-4 h-4" />
            {hangingUp ? 'Hanging up...' : 'Hang Up'}
          </button>
        )}
      </div>

      {/* Call Info */}
      <div className="bg-white rounded-lg shadow p-4">
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
          <div>
            <p className="text-sm text-gray-500">Status</p>
            <span
              className={`inline-flex items-center px-2 py-1 rounded-full text-sm ${
                call.is_active
                  ? 'bg-green-100 text-green-800'
                  : 'bg-gray-100 text-gray-800'
              }`}
            >
              <span
                className={`w-2 h-2 mr-1.5 rounded-full ${
                  call.is_active ? 'bg-green-400 animate-pulse' : 'bg-gray-400'
                }`}
              />
              {call.is_active ? 'Active' : 'Ended'}
            </span>
          </div>
          <div>
            <p className="text-sm text-gray-500">Caller</p>
            <p className="font-medium text-gray-900">
              {call.caller_number || 'Unknown'}
            </p>
          </div>
          <div>
            <p className="text-sm text-gray-500">Bot</p>
            <p className="font-medium text-gray-900">{call.bot_name}</p>
          </div>
          <div>
            <p className="text-sm text-gray-500">Duration</p>
            <p className="font-medium text-gray-900">
              {formatDuration(call.duration_seconds)}
            </p>
          </div>
        </div>
      </div>

      {/* Transcript */}
      <div className="bg-white rounded-lg shadow">
        <div className="px-4 py-3 border-b border-gray-200">
          <h2 className="text-lg font-medium text-gray-900">Transcript</h2>
        </div>
        <div className="p-4 space-y-4 max-h-[500px] overflow-y-auto">
          {call.transcript.length > 0 ? (
            call.transcript.map((entry, index) => (
              <div
                key={index}
                className={`flex gap-3 ${
                  entry.role === 'assistant' ? 'flex-row-reverse' : ''
                }`}
              >
                <div
                  className={`w-8 h-8 rounded-full flex items-center justify-center flex-shrink-0 ${
                    entry.role === 'user'
                      ? 'bg-blue-100'
                      : 'bg-purple-100'
                  }`}
                >
                  {entry.role === 'user' ? (
                    <User className="w-4 h-4 text-blue-600" />
                  ) : (
                    <Bot className="w-4 h-4 text-purple-600" />
                  )}
                </div>
                <div
                  className={`flex-1 rounded-lg p-3 ${
                    entry.role === 'user'
                      ? 'bg-blue-50 text-blue-900'
                      : 'bg-purple-50 text-purple-900'
                  }`}
                >
                  <p>{entry.text}</p>
                  <p className="text-xs opacity-50 mt-1">
                    {formatTime(entry.timestamp)}
                  </p>
                </div>
              </div>
            ))
          ) : (
            <div className="text-gray-500 text-center py-8">
              No transcript available
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
