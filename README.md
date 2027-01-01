<img src="frontend/public/openweight-cloud.svg" width="100" alt="OpenWeight Cloud logo">

# OpenWeight Cloud

Mini is a single-user assistant for an Ollama model you choose. It runs on your EC2 instance or on your own machine. The React UI streams replies, shows tool results and file previews, and lets you resume conversations.

Created by [Shashank Ahire](https://www.linkedin.com/in/shashank-ahire-a5841b20b) · Cloud Platform Engineer

## Deploy to AWS EC2

Install Python 3.9+, Node.js 22.12+ with npm, Git and OpenSSH (`ssh` and `scp`). From the cloned repository, install the deployment dependencies once.

```sh
python -m pip install -r deploy/requirements.txt
```

Configure AWS credentials and a region using your AWS profile or environment. The deployer uses STS to verify identity, SSM or EC2 to find an Amazon Linux 2023 image, and EC2 to manage the instance, networking, tags and key pair. Use a region with a default VPC and a public subnet. If SSM denies access to the public image parameter, the script reports the AWS error code and uses EC2 DescribeImages. A successful fallback needs no IAM changes. Keep AWS credentials out of the repository.

### Recommended deployment from PowerShell

Run both lines in the same PowerShell window from the repository root. The first line looks up your public IPv4 address. The second uses `/32` to allow SSH from that single address. Choose an Ollama model that supports tool calling.

```powershell
$myIP = (Invoke-RestMethod https://checkip.amazonaws.com).Trim()
python deploy.py --model qwen2.5:3b --instance-type t3.large --ssh-cidr "$myIP/32"
```

**Keep `--ssh-cidr` in the command.** Without this flag or an `ssh_cidr` setting in `deploy/config.json`, the default rule allows SSH from all IPv4 addresses (`0.0.0.0/0`). If your public IP changes, update the instance security group's inbound SSH rule (TCP port 22) to your new IPv4 address with `/32` before reconnecting.

Open [OpenWeight Cloud](http://127.0.0.1:8787) when the terminal reports that the tunnel is running. Keep the terminal open. The app, model, files and shell run on EC2. The SSH tunnel only forwards the browser connection.

![The browser connects to local port 8787. An SSH tunnel from your allowed IP forwards traffic to Apache on EC2, which serves the React UI and proxies API requests to FastAPI.](docs/architecture/aws-ec2.svg)

### Deployment and cleanup

- The script builds the UI locally, provisions the instance, installs Ollama, pulls your model, upgrades pip in the backend virtual environment and configures Apache and FastAPI. It waits up to five minutes for the API to report the selected model as available. The summary shows elapsed deployment time before SSH forwarding starts. You do not need Ollama on your laptop for EC2 deployment.
- The defaults are `qwen2.5:0.5b`, `t3.medium` and a 20 GB gp3 root volume. Size the instance and disk for the model. Small models may struggle with tool calls. The health check verifies model availability, not inference quality or memory fit.
- Keep your private key and `.deploy/state.json` safe. The deployment script uses them to reconnect and clean up resources.
- Copy `deploy/config.example.json` to `deploy/config.json` for personal defaults. CLI flags take precedence. Use `python deploy.py --help` for options.
- Ctrl+C closes the tunnel. **The EC2 instance continues running and incurring charges.** Reconnect with `python deploy.py --connect`.
- Back up wanted data before running `python deploy.py --destroy`. Confirming termination deletes the instance and root disk including Mini's chats and files. The script tracks one deployment per checkout.

## Run locally with Ollama

Install [Ollama](https://ollama.com/download), start it and pull the model. Use the same tag for `MODEL_NAME` and `ollama pull`.

### Windows PowerShell

```powershell
ollama pull qwen2.5:3b
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
$env:MODEL_NAME = "qwen2.5:3b"
.\.venv\Scripts\python.exe -m uvicorn main:app --app-dir backend --host 127.0.0.1 --port 8000
```

### Linux or macOS

```sh
ollama pull qwen2.5:3b
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
MODEL_NAME=qwen2.5:3b python -m uvicorn main:app --app-dir backend --host 127.0.0.1 --port 8000
```

Start the UI in a second terminal from the repository root.

```sh
cd frontend
npm ci --include=optional
npm run dev
```

Open the local URL printed by Vite. The API uses `http://127.0.0.1:11434/v1` by default. For an isolated compatibility test with LM Studio, temporarily set `OLLAMA_BASE_URL=http://127.0.0.1:1234/v1` and `MODEL_NAME` to the loaded model ID in the backend process. No provider changes are needed for ordinary Ollama use.

## Using Mini

![Mini's FastAPI backend exchanges messages with Ollama and saves chat history and preferences in JSON. Reads and creates run automatically. Edits, moves, deletions and commands require approval.](docs/architecture/mini-tools.svg)

Start a chat, select a workspace in the composer and try “Create notes.md with a short project checklist.” Click the folder name beside **Ask first** or open **Workspace files** to read the result. Ask Mini to edit the checklist to see a diff.

| Operation | Behavior |
| --- | --- |
| List, search by filename, read, create files and directories | Automatic within the selected folder. Creation refuses to overwrite an existing file. |
| Edit, move or delete a file | Review the proposed change and approve once or deny. Mini checks the file again before applying it. |
| Run a terminal command | Review the exact command each time. Commands start in the workspace using cmd.exe on Windows or /bin/sh on Linux. |

**A terminal command can reach beyond the workspace.** Only approve commands you understand, including any code they run. Commands have the permissions of the backend account, may access the network and may have lasting effects. The shell timeout is 30 seconds. Stopping generation keeps the partial reply in your chat. It does not undo completed operations or reliably stop a command already running. File tools handle UTF-8 text up to 100 KB. Tool responses sent to the model are truncated.

### Workspaces and memory

The default local directories are `workspace/` and `data/`. On EC2 they are `/var/lib/mini/workspace` and `/var/lib/mini/data`. To enable additional folders, set `MINI_WORKSPACES` before starting the server. Use absolute paths separated by semicolons on Windows or colons on Unix. The first folder is the default. For example in PowerShell:

```powershell
$env:MINI_WORKSPACES = "$PWD\workspace;D:\Projects\MyApp"
```

Choose folders you trust, without secrets or startup scripts. Keep memory outside these folders. Additional folders must already exist. Each chat stays bound to its original folder and index. On EC2 add folders under `/var/lib/mini` owned by the `mini` service account, set `MINI_WORKSPACES` in `/opt/chatbot/backend/.env` and restart `chatbot-api`.

Chats and tool results are stored in local JSON files. Use **Memory** to save or clear preferences included in every chat. Only recent conversation context is passed to the model. Search matches chat titles. `MINI_DATA` overrides the storage directory. These files contain plaintext and may include file contents and command output.

Use one FastAPI worker and a private machine. Anyone who can reach the app can read its data and approve operations. There is no multi-user authentication. Keep the app on loopback and avoid public proxies. EC2 uses a dedicated service user with restricted write access.

## Checks

From the repository root with the Python environment activated and frontend dependencies installed:

```sh
python -m pip install -r deploy/requirements.txt -r backend/requirements.txt
cd backend
python -m unittest discover -s tests -v
cd ../frontend
npm audit
npm run lint
npm run build
```

Tests use temporary folders, simulated model events and mocked deployment commands. They do not provision AWS resources.
