# AI agent deployment

The `deployment/` directory contains deployment files to run AI agents defined in `src/` in Docker containers and push images to AWS ECR.

---

## Deployment architecture 

Vectorly uses 9 ECS services deployed across 2 AWS environments: **Production** and **Sandbox**.

There are 3 logical components in each environment:

* `api-server`: routes and handles all general requests not specific to chat or voice
* `voice-server`: handles Twilio and OpenAI Realtime voice streams (`/voice`, `/outgoing-call`, etc.)
* `chat-server`: handles all chat-related WebSocket requests (`/chat`)

In the **Production** AWS environment, we maintain both **production** and **beta** deployments. In contrast, the **Sandbox** environment is used for internal testing and development.

| AWS env         | Subdomain                  | Voice server (ECS)     | Chat server (ECS)     |
| --------------- | -------------------------- | ---------------------- | --------------------- |
| Production      | `api.vectorly.app`         | `prod-server-voice`    | `prod-server-chat`    |
| Production      | `beta-api.vectorly.app`    | `beta-server-voice`    | `beta-server-chat`    |
| Sandbox         | `sandbox-api.vectorly.app` | `sandbox-server-voice` | `sandbox-server-chat` |

Each subdomain is routed through a shared Application Load Balancer (ALB) per environment using `Host` and `Path`-based listener rules.

## Docker setup on VM (Amazon Linux 2023)

Install and start Docker:

```bash
sudo dnf update -y
sudo dnf install -y docker
sudo systemctl start docker
sudo systemctl enable docker
```

---

## `.env` requirements

Create an `.env` file in the repo root with:

```env
OPENAI_API_KEY=sk-...
ANTHROPIC_API_KEY=sk-...
TWILIO_ACCOUNT_SID=...
TWILIO_AUTH_TOKEN=...
```

**Note:** Do _not_ wrap values in quotes.

---

## Build and run image locally

Ensure you're in the **repo root** (not in `deployment/`) before running these commands.

1. **Build image**

```bash
docker build --no-cache \
  --build-arg SERVER=<INSERT_SERVICE> \
  -t <IMAGE_TAG>
  -f deployment/Dockerfile .
```

* Replace `<IMAGE_TAG>` with the desired image name tag.
* Replace `<INSERT_SERVICE>` with a server file in `deployment/`:
  - `agentic_os_server`
  - `chat_server`
  - `voice_server` 
* Note: The `--no-cache` argument can be useful if subsequent update pushes to ECR fail. This ensures the layer hashes differ from any previous images when you build.

2. **Run container**

```bash
docker run --env-file .env -p 8080:8080 <IMAGE_TAG>
```

3. Visit [`http://localhost:8080/docs`](http://localhost:8080/docs) to try the API.

---

## Hitting API

### Run Docker image and hit via FastAPI docs

- Run the Docker image on port `8080` and navigate to [http://localhost:8080/docs](http://localhost:8080/docs). From here, you can hit each endpoint.
  - NOTE: `/docs` is only available when the `DEPLOYMENT_STAGE` env var is set to `"sandbox"`.

### Run Docker image and hit via CLI

Use `curl` or Postman to POST to the agent:

#### HTTP, `/health`
```bash
curl -X POST http://localhost:8080/health`
```

#### WS, `/ping`
```bash
wscat -c http://localhost:8080/ping
```

#### WS, `/chat`
```bash
wscat -c "ws://localhost:8080/chat?token=<SUPABASE_JWT_TOKEN>"
```

**Note:** You can obtain `<SUPABASE_JWT_TOKEN>` for the command above by running this following command:
```bash
curl -X POST https://<SUPABASE-PROJECT-REF>.supabase.co/auth/v1/token?grant_type=password \
  -H "apikey: <your-anon-or-service-role-key>" \
  -H "Content-Type: application/json" \
  -d '{
    "email": "your@email.com",
    "password": "yourpassword"
  }'
```

## AWS CLI setup, ECR auth, and pushing to ECR

1. Install Docker on your VM.

2. Follow the [AWS CLI installation instructions](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html).

3. Configure AWS CLI with SSO if not already done:

```bash
aws configure sso
```

* SSO URL: [https://vectorly.awsapps.com/start](https://vectorly.awsapps.com/start)
* Region: `<REGION>`
* Registration Scopes: Leave blank

Approve the login in your browser, select your account and role, then name the profile.

To list all configured profiles:

```bash
aws configure list-profiles
```

Login:

```bash
aws sso login --profile=<CLI_PROFILE_NAME>
```

4. Authenticate Docker with AWS ECR:

```bash
aws ecr get-login-password --region <REGION> | docker login --username AWS --password-stdin <AWS_ACCOUNT_ID>.dkr.ecr.<REGION>.amazonaws.com
```

- Note: If it fails, you may need to unset some credential variables that are overriding your profile-based config. Unset them:
```bash
$ env | grep AWS
$ unset <AWS_VAR_OUTPUT_BY_CMD_ABOVE>
```

5. Tag the image:

```bash
docker tag <LOCAL_IMAGE_NAME>:latest <AWS_ACCOUNT_ID>.dkr.ecr.<REGION>.amazonaws.com/<ECR_REPO_NAME>:<IMAGE_TAG>
```

6. Push the image:

```bash
docker push <AWS_ACCOUNT_ID>.dkr.ecr.<REGION>.amazonaws.com/<ECR_REPO_NAME>:<IMAGE_TAG>
```

7. Confirm the image appears in AWS Console under **ECR** > **Repositories**.

If authorization errors occur:

```bash
export AWS_PROFILE=<CLI_PROFILE_NAME>
```

and repeat the login.

---

## ECS

### Updating ECS service to use a new task definition

Annoyingly, this can only be done from the CLI, not the console.

```bash
$ aws ecs update-service \
  --cluster <CLUSTER_NAME> \
  --service <SERVICE_NAME> \
  --task-definition <TASK_DEFINITION_NAME>:<VERSION_NUMBER>
```


## Common issues

- Run deployment commands from the **repo root**, not `deployment/`.
- Ensure `.env` has **no quotes** around API keys.
- If you see `Unauthorized: missing or invalid API key`, double-check your env var handling.

## TODOs / Future

- Add CI/CD pipeline

## Required permissions, policies

### Lambda

`ecr-img-lambda-invoker`:
```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "AllowInvokeSpecificLambdas",
      "Effect": "Allow",
      "Action": [
        "lambda:InvokeFunction"
      ],
      "Resource": [
        "arn:aws:lambda:<REGION>:<ACCOUNT_ID>:function:agent_*",
        "arn:aws:lambda:<REGION>:<ACCOUNT_ID>:function:agent_config_*",
        "arn:aws:lambda:<REGION>:<ACCOUNT_ID>:function:ai_agent_*",
        "arn:aws:lambda:<REGION>:<ACCOUNT_ID>:function:ai_agent_log_*"
        "arn:aws:lambda:<REGION>:<ACCOUNT_ID>:function:chat_*",
        "arn:aws:lambda:<REGION>:<ACCOUNT_ID>:function:chat_thread_*",
        "arn:aws:lambda:<REGION>:<ACCOUNT_ID>:function:practice_info_*",
      ]
    },
    {
      "Sid": "AllowLogging",
      "Effect": "Allow",
      "Action": [
        "logs:CreateLogGroup",
        "logs:CreateLogStream",
        "logs:PutLogEvents"
      ],
      "Resource": "*"
    }
  ]
}
```

### SQS
```json
{
    "Version": "2012-10-17",
    "Statement": [
        {
            "Sid": "AllowSendMessageToAllQueues",
            "Effect": "Allow",
            "Action": "sqs:SendMessage",
            "Resource": [
                "arn:aws:sqs:<REGION>:<ACCOUNT_ID>:llm-token-usage-record-queue",
                "arn:aws:sqs:<REGION>:<ACCOUNT_ID>:chat-ingest-queue",
                "arn:aws:sqs:<REGION>:<ACCOUNT_ID>:chat-thread-ingest-queue",
                "arn:aws:sqs:<REGION>:<ACCOUNT_ID>:chat-thread-update-queue",
                "arn:aws:sqs:<REGION>:<ACCOUNT_ID>:provider-search-info-ingest-queue",
                "arn:aws:sqs:<REGION>:<ACCOUNT_ID>:phone-call-transcript-segment-queue"
            ]
        }
    ]
}
```

### SecretsManager
```json
{
    "Version": "2012-10-17",
    "Statement": [
        {
            "Sid": "SecretsManagerAccessSupabaseJWT",
            "Effect": "Allow",
            "Action": [
                "secretsmanager:GetSecretValue"
            ],
            "Resource": "arn:aws:secretsmanager:<REGION>:<ACCOUNT-ID>:secret:supabase/jwt_secret-Wu1vuH"
        }
    ]
}
```


## session manager plugin (ECS Exec)

```bash
curl "https://s3.amazonaws.com/session-manager-downloads/plugin/latest/linux_64bit/session-manager-plugin.rpm" -o "session-manager-plugin.rpm"
sudo yum install -y session-manager-plugin.rpm
```


## ecs task execution role
- `AmazonECSTaskExecutionRolePolicy` (AWS managed)
- `AmazonSSMManagedInstanceCore` (AWS managed)
