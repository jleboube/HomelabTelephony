import { useEffect, useState } from 'react';
import { ArrowLeft, Save, Check, AlertCircle } from 'lucide-react';
import { api } from '../utils/api';
import type { Config } from '../types';

interface SettingsProps {
  onBack: () => void;
}

export function Settings({ onBack }: SettingsProps) {
  const [config, setConfig] = useState<Config | null>(null);
  const [availableVoices, setAvailableVoices] = useState<string[]>([]);
  const [availableBots, setAvailableBots] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  // Editable fields
  const [defaultBot, setDefaultBot] = useState('');
  const [ttsVoice, setTtsVoice] = useState('');
  const [idleTimeout, setIdleTimeout] = useState(60);
  const [maxDuration, setMaxDuration] = useState(3600);

  useEffect(() => {
    const fetchConfig = async () => {
      try {
        const data = await api.getConfig();
        setConfig(data.config);
        setAvailableVoices(data.available_voices);
        setAvailableBots(data.available_bots);

        // Set initial values
        setDefaultBot(data.config.default_bot);
        setTtsVoice(data.config.tts_voice);
        setIdleTimeout(data.config.call_idle_timeout_seconds);
        setMaxDuration(data.config.call_max_duration_seconds);

        setError(null);
      } catch (e) {
        setError(e instanceof Error ? e.message : 'Failed to fetch config');
      } finally {
        setLoading(false);
      }
    };

    fetchConfig();
  }, []);

  const handleSave = async () => {
    setSaving(true);
    setError(null);
    setSuccess(null);

    try {
      await api.updateConfig({
        default_bot: defaultBot,
        tts_voice: ttsVoice,
        call_idle_timeout: idleTimeout,
        call_max_duration: maxDuration,
      } as unknown as Partial<Config>);
      setSuccess('Settings updated. Restart services for changes to persist.');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to save settings');
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return (
      <div className="p-6">
        <div className="animate-pulse space-y-4">
          <div className="bg-gray-200 h-8 w-48 rounded" />
          <div className="bg-gray-200 h-64 rounded-lg" />
        </div>
      </div>
    );
  }

  return (
    <div className="p-6 space-y-6">
      {/* Header */}
      <div className="flex items-center gap-4">
        <button onClick={onBack} className="p-2 hover:bg-gray-100 rounded-lg">
          <ArrowLeft className="w-5 h-5 text-gray-600" />
        </button>
        <div>
          <h1 className="text-2xl font-bold text-gray-900">Settings</h1>
          <p className="text-gray-500 text-sm">Configure the telephony system</p>
        </div>
      </div>

      {/* Status Cards */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <StatusCard
          label="OpenAI API"
          configured={config?.has_openai_key ?? false}
        />
        <StatusCard
          label="Primary Bot Token"
          configured={config?.has_primary_token ?? false}
        />
        <StatusCard
          label="Joeboto Token"
          configured={config?.has_joeboto_token ?? false}
        />
      </div>

      {/* Settings Form */}
      <div className="bg-white rounded-lg shadow">
        <div className="px-4 py-3 border-b border-gray-200">
          <h2 className="text-lg font-medium text-gray-900">Voice Settings</h2>
        </div>
        <div className="p-4 space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">
                Default Bot
              </label>
              <select
                value={defaultBot}
                onChange={(e) => setDefaultBot(e.target.value)}
                className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
              >
                {availableBots.map((bot) => (
                  <option key={bot} value={bot}>
                    {bot.charAt(0).toUpperCase() + bot.slice(1)}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">
                TTS Voice
              </label>
              <select
                value={ttsVoice}
                onChange={(e) => setTtsVoice(e.target.value)}
                className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
              >
                {availableVoices.map((voice) => (
                  <option key={voice} value={voice}>
                    {voice.charAt(0).toUpperCase() + voice.slice(1)}
                  </option>
                ))}
              </select>
            </div>
          </div>
        </div>
      </div>

      <div className="bg-white rounded-lg shadow">
        <div className="px-4 py-3 border-b border-gray-200">
          <h2 className="text-lg font-medium text-gray-900">Call Settings</h2>
        </div>
        <div className="p-4 space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">
                Idle Timeout (seconds)
              </label>
              <input
                type="number"
                min={10}
                max={600}
                value={idleTimeout}
                onChange={(e) => setIdleTimeout(parseInt(e.target.value) || 60)}
                className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
              />
              <p className="text-xs text-gray-500 mt-1">
                Hang up if no audio for this long
              </p>
            </div>

            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">
                Max Duration (seconds)
              </label>
              <input
                type="number"
                min={60}
                max={7200}
                value={maxDuration}
                onChange={(e) => setMaxDuration(parseInt(e.target.value) || 3600)}
                className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
              />
              <p className="text-xs text-gray-500 mt-1">
                Maximum call duration
              </p>
            </div>
          </div>
        </div>
      </div>

      {/* Current Config (Read-only) */}
      <div className="bg-white rounded-lg shadow">
        <div className="px-4 py-3 border-b border-gray-200">
          <h2 className="text-lg font-medium text-gray-900">Current Configuration</h2>
        </div>
        <div className="p-4">
          <div className="grid grid-cols-2 md:grid-cols-3 gap-4 text-sm">
            <ConfigItem label="SIP Domain" value={config?.sip_domain} />
            <ConfigItem label="Phone Number" value={config?.chime_phone_number} />
            <ConfigItem label="STT Model" value={config?.stt_model} />
            <ConfigItem label="TTS Model" value={config?.tts_model} />
            <ConfigItem
              label="Sample Rate"
              value={`${config?.audio_sample_rate} Hz`}
            />
            <ConfigItem
              label="Voice Agent Port"
              value={config?.voice_agent_port?.toString()}
            />
          </div>
        </div>
      </div>

      {/* Error/Success Messages */}
      {error && (
        <div className="bg-red-50 border border-red-200 rounded-lg p-4 flex items-center gap-3">
          <AlertCircle className="w-5 h-5 text-red-500" />
          <p className="text-red-700">{error}</p>
        </div>
      )}

      {success && (
        <div className="bg-green-50 border border-green-200 rounded-lg p-4 flex items-center gap-3">
          <Check className="w-5 h-5 text-green-500" />
          <p className="text-green-700">{success}</p>
        </div>
      )}

      {/* Save Button */}
      <div className="flex justify-end">
        <button
          onClick={handleSave}
          disabled={saving}
          className="flex items-center gap-2 px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-50"
        >
          <Save className="w-4 h-4" />
          {saving ? 'Saving...' : 'Save Changes'}
        </button>
      </div>
    </div>
  );
}

function StatusCard({
  label,
  configured,
}: {
  label: string;
  configured: boolean;
}) {
  return (
    <div
      className={`rounded-lg p-4 ${
        configured ? 'bg-green-50 border border-green-200' : 'bg-red-50 border border-red-200'
      }`}
    >
      <div className="flex items-center gap-2">
        {configured ? (
          <Check className="w-5 h-5 text-green-500" />
        ) : (
          <AlertCircle className="w-5 h-5 text-red-500" />
        )}
        <span
          className={`font-medium ${configured ? 'text-green-700' : 'text-red-700'}`}
        >
          {label}
        </span>
      </div>
      <p
        className={`text-sm mt-1 ${configured ? 'text-green-600' : 'text-red-600'}`}
      >
        {configured ? 'Configured' : 'Not configured'}
      </p>
    </div>
  );
}

function ConfigItem({ label, value }: { label: string; value?: string }) {
  return (
    <div>
      <p className="text-gray-500">{label}</p>
      <p className="font-medium text-gray-900">{value || '-'}</p>
    </div>
  );
}
