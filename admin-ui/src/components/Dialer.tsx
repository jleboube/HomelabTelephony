import { useState } from 'react';
import { Phone, ArrowLeft } from 'lucide-react';
import { api } from '../utils/api';

interface DialerProps {
  onBack: () => void;
  onCallStarted: (callId: string) => void;
}

export function Dialer({ onBack, onCallStarted }: DialerProps) {
  const [phoneNumber, setPhoneNumber] = useState('');
  const [botName, setBotName] = useState('primary');
  const [greeting, setGreeting] = useState('');
  const [calling, setCalling] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleCall = async () => {
    if (!phoneNumber.trim()) {
      setError('Please enter a phone number');
      return;
    }

    // Ensure E.164 format
    let number = phoneNumber.trim();
    if (!number.startsWith('+')) {
      number = '+1' + number.replace(/\D/g, '');
    }

    setCalling(true);
    setError(null);

    try {
      const result = await api.initiateCall(
        number,
        botName,
        greeting || undefined
      );
      onCallStarted(result.call_id);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to initiate call');
    } finally {
      setCalling(false);
    }
  };

  const handleDigit = (digit: string) => {
    setPhoneNumber((prev) => prev + digit);
  };

  const handleBackspace = () => {
    setPhoneNumber((prev) => prev.slice(0, -1));
  };

  return (
    <div className="p-6 max-w-md mx-auto">
      {/* Header */}
      <div className="flex items-center gap-4 mb-6">
        <button onClick={onBack} className="p-2 hover:bg-gray-100 rounded-lg">
          <ArrowLeft className="w-5 h-5 text-gray-600" />
        </button>
        <div>
          <h1 className="text-2xl font-bold text-gray-900">Make a Call</h1>
          <p className="text-gray-500 text-sm">Initiate an outbound call</p>
        </div>
      </div>

      {/* Dialer */}
      <div className="bg-white rounded-lg shadow p-6 space-y-6">
        {/* Phone Number Display */}
        <div className="text-center">
          <input
            type="text"
            value={phoneNumber}
            onChange={(e) => setPhoneNumber(e.target.value)}
            placeholder="+1 (555) 123-4567"
            className="text-2xl text-center w-full border-0 border-b-2 border-gray-200 focus:border-blue-500 focus:ring-0 pb-2"
          />
        </div>

        {/* Dial Pad */}
        <div className="grid grid-cols-3 gap-2">
          {['1', '2', '3', '4', '5', '6', '7', '8', '9', '*', '0', '#'].map(
            (digit) => (
              <button
                key={digit}
                onClick={() => handleDigit(digit)}
                className="p-4 text-2xl font-medium rounded-lg hover:bg-gray-100 active:bg-gray-200"
              >
                {digit}
              </button>
            )
          )}
        </div>

        {/* Backspace */}
        <div className="flex justify-center">
          <button
            onClick={handleBackspace}
            className="px-4 py-2 text-gray-500 hover:text-gray-700"
          >
            Backspace
          </button>
        </div>

        {/* Bot Selection */}
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1">
            Bot
          </label>
          <select
            value={botName}
            onChange={(e) => setBotName(e.target.value)}
            className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
          >
            <option value="primary">Primary</option>
            <option value="joeboto">Joeboto</option>
          </select>
        </div>

        {/* Custom Greeting */}
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1">
            Custom Greeting (optional)
          </label>
          <textarea
            value={greeting}
            onChange={(e) => setGreeting(e.target.value)}
            placeholder="Hello! How can I help you today?"
            rows={2}
            className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
          />
        </div>

        {/* Error */}
        {error && (
          <div className="bg-red-50 border border-red-200 rounded-lg p-3">
            <p className="text-red-600 text-sm">{error}</p>
          </div>
        )}

        {/* Call Button */}
        <button
          onClick={handleCall}
          disabled={calling || !phoneNumber.trim()}
          className="w-full flex items-center justify-center gap-2 py-4 bg-green-600 text-white rounded-lg hover:bg-green-700 disabled:opacity-50 disabled:cursor-not-allowed"
        >
          <Phone className="w-5 h-5" />
          {calling ? 'Calling...' : 'Call'}
        </button>
      </div>
    </div>
  );
}
