# HIPAA-Compliant DIY Twilio Voice Infrastructure

This repository contains the core infrastructure for building a HIPAA-compliant voice system using Twilio and OpenAI's Realtime API. This is the shim/bridge server that sits between Twilio's Media Streams and OpenAI's Realtime API, handling voice calls with real-time AI interactions.

## Overview

This system provides a production-ready WebSocket bridge that:

- **Receives incoming calls** from Twilio via Media Streams (µ-law audio)
- **Connects to OpenAI Realtime API** for conversational AI with voice
- **Handles bidirectional audio streaming** between Twilio and OpenAI
- **Manages call state and transcription** with proper lifecycle handling
- **Authenticates Twilio webhooks** to ensure security
- **Supports outbound calling** via Twilio REST API

## Architecture

```
┌─────────────┐       ┌──────────────────┐       ┌─────────────────┐
│   Twilio    │◄─────►│  Voice Server    │◄─────►│  OpenAI         │
│ Media Stream│ µ-law │  (FastAPI WS)    │ audio │ Realtime API    │
└─────────────┘       └──────────────────┘       └─────────────────┘
                              │
                              ▼
                      ┌──────────────────┐
                      │  Call Lifecycle   │
                      │  & Transcription  │
                      └──────────────────┘
```

### Key Components

1. **Voice Server** ([deployment/voice_server.py](deployment/voice_server.py))
   - FastAPI application handling HTTP and WebSocket endpoints
   - Bidirectional audio streaming between Twilio and OpenAI
   - Call state management and monitoring
   - Transcript capture and storage

2. **Twilio Request Utils** ([src/utils/auth_utils/twilio_request_utils.py](src/utils/auth_utils/twilio_request_utils.py))
   - Webhook signature verification
   - Outbound call initiation
   - Security token signing/verification

3. **Data Models** ([src/data_models/phone_call.py](src/data_models/phone_call.py))
   - PhoneCall: Core call data structure
   - PhoneCallTranscriptSegment: Transcript segments with speaker attribution
   - TwilioCallWebhook: Webhook payload parsing

4. **Phone Call Agent** ([src/agents/phone_call_agent.py](src/agents/phone_call_agent.py))
   - System prompt generation for OpenAI
   - Tool definitions for call actions
   - Voice configuration management

## Key Features

### Security & HIPAA Compliance

- **Twilio webhook signature verification** - Ensures requests are genuinely from Twilio
- **Token-based WebSocket authentication** - Prevents unauthorized access to voice streams
- **Environment-based secrets** - API keys and tokens managed via environment variables
- **No audio recording by default** - Audio streams directly between Twilio and OpenAI

### Real-time Audio Streaming

- **µ-law audio format** - Direct passthrough from Twilio to OpenAI
- **Bidirectional streaming** - Concurrent tasks handle both directions
- **Interruption handling** - Allows caller to interrupt the AI mid-sentence
- **Audio buffering** - Manages timing and prevents audio artifacts

### Call Management

- **Call state tracking** - Monitors call lifecycle (ringing, in-progress, completed)
- **Graceful call ending** - Waits for natural pauses before disconnecting
- **Voicemail detection** - Can detect and handle voicemail scenarios
- **Timeout protection** - Automatically ends calls after periods of silence

### Transcription

- **Real-time transcription** - Uses OpenAI Whisper via Realtime API
- **Speaker attribution** - Tracks who said what (caller vs AI)
- **Segment-based storage** - Breaks transcript into manageable chunks
- **End-of-call signaling** - Marks when transcription is complete

## Quick Start

### Prerequisites

- Python 3.12+
- Twilio account with phone number
- OpenAI API key with Realtime API access
- Docker (for containerized deployment)

### Local Development

1. **Install dependencies:**
```bash
pip install -r deployment/requirements.txt
```

2. **Set up environment variables:**
```bash
cp .env.example .env
# Edit .env with your credentials
```

Required environment variables:
```
OPENAI_API_KEY=sk-...
TWILIO_ACCOUNT_SID=AC...
TWILIO_AUTH_TOKEN=...
DEPLOYMENT_STAGE=localhost
```

3. **Run the server:**
```bash
uvicorn deployment.voice_server:app --host 0.0.0.0 --port 8080
```

4. **Configure Twilio webhook:**
Set your Twilio phone number's voice webhook to:
```
https://your-domain.com/voice/twilio/twilio-call-instructions
```

### Docker Deployment

1. **Build the image:**
```bash
docker build --build-arg SERVER=voice_server -t voice-server -f deployment/Dockerfile .
```

2. **Run the container:**
```bash
docker run --env-file .env -p 8080:8080 voice-server
```

## API Endpoints

### HTTP Endpoints

- `GET /voice/` - Health check and version info
- `GET /voice/health` - Service health status
- `POST /voice/twilio/twilio-call-instructions` - Main webhook for incoming calls
- `POST /voice/twilio/twilio-call-status-update` - Callback for call status updates
- `POST /voice/outgoing-call` - Initiate outbound calls

### WebSocket Endpoints

- `WS /voice/voice` - Main voice stream endpoint (connects Twilio ↔ OpenAI)
- `WS /voice/ping` - Connection test endpoint

## Call Flow

### Incoming Call

1. Twilio receives call and sends webhook to `/voice/twilio/twilio-call-instructions`
2. Server verifies Twilio signature and creates PhoneCall record
3. Server responds with TwiML to connect Media Stream to `/voice/voice`
4. WebSocket connection established - server connects to OpenAI Realtime API
5. Audio streaming begins bidirectionally
6. Transcripts captured in real-time
7. Call ends gracefully, final transcript segment sent
8. Status webhook received at `/voice/twilio/twilio-call-status-update`

### Outbound Call

1. Client sends POST to `/voice/outgoing-call` with caller/callee numbers
2. Server creates PhoneCallInstructions (optional custom greeting)
3. Server initiates Twilio call via REST API
4. Twilio connects and hits webhook (same flow as incoming)
5. AI speaks first with configured greeting

## Configuration

### OpenAI Voice Agent Config

The voice agent configuration includes:

- **Voice selection** - Choose from OpenAI's voice options (alloy, echo, fable, onyx, nova, shimmer)
- **System instructions** - Define personality, tone, and task instructions
- **Temperature** - Control response creativity (0.0-2.0)
- **Tools** - Define available actions (appointment scheduling, practice info lookup, etc.)
- **Turn detection** - Voice Activity Detection (VAD) settings

Example configuration in [src/agents/phone_call_agent.py](src/agents/phone_call_agent.py):

```python
{
    "voice": "alloy",
    "temperature": 0.75,
    "instructions": "You are a helpful medical office assistant...",
    "tools": [...],
    "tool_choice": "auto"
}
```

### Twilio Media Stream Settings

Configured in voice_server.py:

```python
{
    "turn_detection": {
        "type": "server_vad",
        "threshold": 0.6,
        "prefix_padding_ms": 300,
        "silence_duration_ms": 500,
    },
    "input_audio_format": "g711_ulaw",
    "output_audio_format": "g711_ulaw",
}
```

## Production Considerations

### Deployment

- **Use HTTPS/WSS** - Required for production Twilio webhooks
- **Load balancing** - Multiple instances can handle concurrent calls
- **Monitoring** - Track call quality, latency, and failures
- **Logging** - Comprehensive logging for debugging and compliance

### Scaling

- Each WebSocket connection is stateful (one per call)
- Server can handle multiple concurrent calls
- Consider AWS ECS, Kubernetes, or similar for orchestration
- Monitor memory usage (WebSocket connections are persistent)

### Cost Optimization

- OpenAI Realtime API is billed per audio minute
- Twilio charges for phone minutes and Media Streams
- Consider implementing call time limits
- Use voicemail detection to avoid unnecessary AI conversations

## File Structure

```
blog_post/
├── README.md                           # This file
├── .env.example                        # Environment variable template
├── deployment/
│   ├── voice_server.py                 # Main FastAPI application
│   ├── Dockerfile                      # Container definition
│   ├── requirements.txt                # Python dependencies
│   └── README.md                       # Deployment guide
└── src/
    ├── config.py                       # Configuration management
    ├── agents/
    │   └── phone_call_agent.py         # Voice agent logic
    ├── data_models/
    │   ├── phone_call.py               # Call data structures
    │   └── enums.py                    # Status enums
    └── utils/
        ├── phone_call_utils.py         # Phone number formatting
        └── auth_utils/
            └── twilio_request_utils.py # Twilio authentication

```

## Troubleshooting

### Common Issues

**WebSocket connection fails:**
- Verify OPENAI_API_KEY is set correctly
- Check network connectivity to OpenAI
- Ensure using wss:// (not ws://) in production

**Twilio webhook signature invalid:**
- Verify TWILIO_AUTH_TOKEN matches your Twilio account
- Check that the URL in Twilio console matches exactly (including https)
- Ensure no reverse proxy is modifying headers

**Audio quality issues:**
- Check network latency to both Twilio and OpenAI
- Verify µ-law audio format is configured correctly
- Monitor server CPU/memory usage

**Call doesn't end:**
- Check call monitoring task is running
- Verify timeout settings in voice_server.py
- Ensure end_call tool is properly configured

## Additional Resources

- [Twilio Media Streams Documentation](https://www.twilio.com/docs/voice/media-streams)
- [OpenAI Realtime API Documentation](https://platform.openai.com/docs/guides/realtime)
- [HIPAA Compliance Guide for Twilio](https://www.twilio.com/en-us/hipaa)

## License

[Your license here]

## Support

[Your support contact information]
