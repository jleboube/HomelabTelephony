export interface Call {
  call_id: string;
  stream_sid?: string;
  caller_number?: string;
  callee_number?: string;
  bot_name: string;
  is_active: boolean;
  duration_seconds: number;
  transcript: TranscriptEntry[];
  start_time: string;
  end_time?: string;
}

export interface TranscriptEntry {
  role: 'user' | 'assistant';
  text: string;
  timestamp: string;
}

export interface SystemHealth {
  status: 'ok' | 'degraded';
  timestamp: string;
  components: {
    admin_api: ComponentStatus;
    voice_agent: ComponentStatus;
    shim_server: ComponentStatus;
  };
  config: {
    valid: boolean;
    errors: string[];
  };
  connected_clients: number;
}

export interface ComponentStatus {
  status: 'ok' | 'unreachable' | 'error';
  error?: string;
  active_calls?: number;
}

export interface SystemStatus {
  timestamp: string;
  active_calls: number;
  total_calls_today: number;
  average_call_duration: number;
  connected_websocket_clients: number;
  configuration: Config;
}

export interface Config {
  tts_model: string;
  tts_voice: string;
  stt_model: string;
  default_bot: string;
  sip_domain: string;
  voice_agent_port: number;
  admin_api_port: number;
  audio_sample_rate: number;
  call_idle_timeout_seconds: number;
  call_max_duration_seconds: number;
  stt_buffer_duration_ms: number;
  stt_silence_duration_ms: number;
  chime_phone_number: string;
  has_openai_key: boolean;
  has_primary_token: boolean;
  has_joeboto_token: boolean;
}

export interface CallEvent {
  event_type: string;
  call_id: string;
  timestamp: string;
  data: Record<string, unknown>;
}
