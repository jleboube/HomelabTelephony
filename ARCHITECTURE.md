# Architecture Deep Dive

## System Architecture

This document provides a detailed explanation of how the Twilio-to-OpenAI voice bridge works.

## High-Level Flow

```
┌─────────────────────────────────────────────────────────────────────┐
│                          Voice Call Flow                             │
└─────────────────────────────────────────────────────────────────────┘

1. CALL INITIATION
   Caller ──► Twilio Phone Number
              │
              ▼
   POST /voice/twilio/twilio-call-instructions
              │
              ├─ Verify Twilio signature
              ├─ Create PhoneCall record
              └─ Return TwiML with <Stream> tag

2. WEBSOCKET CONNECTION
   Twilio ──► WS /voice/voice
              │
              ├─ Wait for "start" event (get call_sid, stream_sid)
              ├─ Connect to OpenAI Realtime API
              ├─ Initialize session with voice config
              └─ Start bidirectional streaming

3. AUDIO STREAMING (Concurrent Tasks)

   Task A: Twilio → OpenAI
   ┌─────────────────────────────┐
   │ µ-law audio from caller     │
   │         ↓                   │
   │ Forward to OpenAI           │
   │         ↓                   │
   │ Update last_sound_timestamp │
   └─────────────────────────────┘

   Task B: OpenAI → Twilio
   ┌─────────────────────────────┐
   │ AI audio from OpenAI        │
   │         ↓                   │
   │ Base64 encode µ-law         │
   │         ↓                   │
   │ Send to Twilio              │
   │         ↓                   │
   │ Send <mark> for truncation  │
   │         ↓                   │
   │ Update last_sound_timestamp │
   └─────────────────────────────┘

   Task C: Transcription Capture
   ┌─────────────────────────────┐
   │ Whisper transcripts         │
   │         ↓                   │
   │ Create transcript segments  │
   │         ↓                   │
   │ Enqueue to SQS/database     │
   └─────────────────────────────┘

   Task D: Call Monitoring
   ┌─────────────────────────────┐
   │ Check every 1 second        │
   │         ↓                   │
   │ Is call_done flag set?      │
   │ OR 60s silence?             │
   │         ↓                   │
   │ Close both connections      │
   └─────────────────────────────┘

4. CALL TERMINATION
   Either endpoint closes
              │
              ├─ Close both WebSockets gracefully
              ├─ Send final transcript segment (is_call_done=true)
              └─ Twilio sends status callback
```

## Key Design Patterns

### 1. Lazy Context Loading

The server uses a two-phase initialization to minimize latency:

**Phase 1: Fast Start**
- Accept WebSocket connection immediately
- Initialize OpenAI session with minimal defaults
- Start audio streaming ASAP

**Phase 2: Context Hydration (Parallel)**
- Fetch phone call details from database
- Load practice information
- Load patient information (if applicable)
- Update OpenAI session with full context

This ensures the call starts within ~500ms while context loads in the background.

### 2. Interruption Handling

Uses Twilio `<mark>` tags to handle user interruptions:

```
AI is speaking...
User starts speaking
  ↓
1. OpenAI sends "speech_started" event
2. Server sends "conversation.item.truncate" to OpenAI
3. Server sends {"event": "clear"} to Twilio
4. Twilio buffer cleared, AI stops mid-sentence
5. User audio forwarded to OpenAI
```

### 3. Graceful Call Ending

Instead of immediately dropping the call when `end_call` tool is invoked:

```python
# Bad: Immediate disconnect
if tool_result == "END_CALL":
    await close_connections()  # Cuts off AI mid-sentence!

# Good: Set flag and wait for silence
if tool_result == "END_CALL":
    state.is_call_done = True  # Monitor task handles actual close
```

The monitoring task waits for 1+ seconds of silence after `is_call_done=True`, allowing the AI to finish saying "Goodbye!"

### 4. Greeting Delay Pattern

For inbound calls, prevent the AI from interrupting itself:

```python
# AI starts with greeting
state.is_greeting_done = False

# Block caller audio until greeting completes
if not state.is_greeting_done:
    # Don't forward caller audio to OpenAI yet
    return

# After "response.audio.done" event
await asyncio.sleep(4)  # Additional buffer
state.is_greeting_done = True
# Now caller audio is forwarded
```

## Data Models

### PhoneCall
```python
{
    "call_id": "CA1234...",              # Twilio Call SID
    "caller_phone_number": "+15551234567",
    "callee_phone_number": "+15559876543",
    "call_status": "in-progress",
    "call_direction": "inbound",
    "call_start_time": "2024-01-15T10:30:00Z",
    "call_end_time": null,
    "instructions": "Welcome to Medical Office..."
}
```

### PhoneCallTranscriptSegment
```python
{
    "segment_id": "uuid",
    "call_id": "CA1234...",
    "text": "Hello, I'd like to schedule an appointment",
    "speaker_phone_number": "+15551234567",
    "segment_start_time": "2024-01-15T10:30:15Z",
    "segment_end_time": "2024-01-15T10:30:18Z",
    "is_call_done": false
}
```

### VoiceSessionState
```python
{
    "stream_sid": "MZ1234...",           # Twilio stream ID
    "call_sid": "CA1234...",             # Twilio call ID
    "phone_call": PhoneCall,
    "patient": Patient,                  # Optional
    "practice_info": PracticeInfo,
    "last_assistant_item": "item_xyz",   # For truncation
    "mark_queue": ["mark1", "mark2"],
    "response_start_timestamp_twilio": 1234567,
    "latest_media_timestamp": 1234890,
    "is_greeting_done": False,
    "is_call_done": False,
    "last_sound_timestamp": 1704447015.5
}
```

## OpenAI Realtime Events

### Events Server Sends

- `session.update` - Configure voice, tools, instructions
- `input_audio_buffer.append` - Forward caller audio
- `conversation.item.create` - Inject text messages (greetings, tool results)
- `response.create` - Request AI response
- `conversation.item.truncate` - Cut off AI mid-sentence

### Events Server Receives

- `session.created` - Connection established
- `session.updated` - Config acknowledged
- `response.audio.delta` - AI audio chunk (forward to Twilio)
- `response.audio.done` - AI finished speaking
- `conversation.item.input_audio_transcription.completed` - Caller transcript
- `response.done` - Full response with transcript and tool calls
- `input_audio_buffer.speech_started` - Caller started talking (trigger truncation)

## Security Layers

### 1. Twilio Webhook Verification

```python
def verify_twilio_request(request: Request):
    url = reconstruct_url(request)
    params = await request.form()
    signature = request.headers["X-Twilio-Signature"]

    if not validator.validate(url, params, signature):
        raise HTTPException(403, "Invalid signature")
```

Ensures the request genuinely came from Twilio using HMAC-SHA1.

### 2. WebSocket Token Authentication (Optional)

```python
token = sign_call_sid(call_sid)
# Token contains: {"sid": "CA123", "exp": 1234567890}
# Signed with HMAC-SHA256

wss_url = f"wss://domain.com/voice/voice?token={token}"
```

Can be used to prevent unauthorized WebSocket connections.

### 3. Environment-Based Secrets

All sensitive credentials in environment variables:
- `OPENAI_API_KEY`
- `TWILIO_AUTH_TOKEN`
- `TWILIO_ACCOUNT_SID`

Never hardcoded in source.

## Error Handling

### Connection Failures

```python
try:
    async with websockets.connect(openai_url) as openai_ws:
        # ... streaming logic
except ConnectionClosed:
    logger.info("Connection closed")
    await close_both_connections(twilio_ws, openai_ws, state)
except Exception as e:
    logger.error(f"Unexpected error: {e}")
    await close_both_connections(twilio_ws, openai_ws, state)
```

All exceptions trigger graceful shutdown of both connections.

### Task Cancellation

```python
monitor_task = asyncio.create_task(...)

try:
    await asyncio.gather(
        receive_from_twilio(...),
        forward_openai_to_twilio(...),
        hydrate_task
    )
finally:
    monitor_task.cancel()
    await monitor_task  # Wait for cancellation
```

Ensures background monitoring task is properly cleaned up.

## Performance Considerations

### Latency Optimization

1. **Parallel async tasks** - Don't block on database lookups
2. **Lazy loading** - Start call before full context loads
3. **Direct audio passthrough** - No transcoding or processing
4. **WebSocket connections** - Lower latency than HTTP polling

### Memory Management

Each active call holds:
- 2 WebSocket connections (Twilio + OpenAI)
- VoiceSessionState object (~1-2KB)
- Audio buffers (minimal with streaming)

Typical memory per call: ~5-10MB

### Concurrency

- FastAPI with `uvicorn` handles async I/O efficiently
- Each call is an independent WebSocket connection
- No shared mutable state between calls
- Can scale horizontally (multiple server instances)

## Testing

### Local Testing with ngrok

```bash
# Start server locally
uvicorn deployment.voice_server:app --port 8080

# Expose via ngrok
ngrok http 8080

# Configure Twilio webhook
https://abc123.ngrok.io/voice/twilio/twilio-call-instructions
```

### Unit Testing

Mock Twilio webhooks:
```python
async def test_incoming_call():
    response = await client.post(
        "/voice/twilio/twilio-call-instructions",
        data=mock_twilio_params,
        headers={"X-Twilio-Signature": generate_signature(...)}
    )
    assert response.status_code == 200
    assert "Stream" in response.text
```

### Load Testing

Use tools like `locust` or `k6` to simulate concurrent calls:
- Measure WebSocket connection time
- Track memory usage under load
- Monitor OpenAI API latency
- Verify graceful degradation

## Monitoring & Observability

### Key Metrics

- **Call duration** - Track average and P99
- **Connection latency** - Time to establish both WebSockets
- **Transcription lag** - Delay between speech and transcript
- **Error rate** - Failed calls / total calls
- **Active calls** - Current concurrent calls

### Logging

Structured logging with:
- `call_sid` - Trace all events for a call
- `stream_sid` - Debug stream-specific issues
- Timestamps - Measure latency at each step
- Event types - Track OpenAI/Twilio event flow

### Alerting

Set up alerts for:
- High error rate (>5%)
- Connection failures to OpenAI
- Webhook signature failures (potential security issue)
- Long-running calls (>30 minutes)
- Memory usage spikes

## Future Enhancements

### Potential Improvements

1. **Call recording** - Store audio files for quality assurance
2. **Multi-language support** - Detect language and adapt prompts
3. **Real-time dashboard** - Monitor active calls live
4. **A/B testing** - Test different voice agent configurations
5. **Call routing** - Intelligent routing based on caller intent
6. **Voicemail handling** - Leave messages automatically
7. **Call transfer** - Hand off to human agents
8. **Conference calls** - Multi-party conversations

### Scaling Considerations

- **Database optimization** - Use read replicas for call lookups
- **Caching** - Cache practice info and agent configs
- **Rate limiting** - Protect against abuse
- **Circuit breakers** - Handle OpenAI API outages gracefully
- **Multi-region** - Deploy in multiple AWS regions
