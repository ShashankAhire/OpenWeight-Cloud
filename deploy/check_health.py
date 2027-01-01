"""Run on EC2 with the system Python, through the same Apache proxy as the UI."""

import http.client
import json
import sys
import time
import urllib.error
import urllib.request

HEALTH_URL = "http://127.0.0.1/api/health"


def check(model: str, timeout: float) -> str:
    """Return an empty string on success or a short reason to keep waiting."""
    try:
        with urllib.request.urlopen(HEALTH_URL, timeout=timeout) as response:
            status = json.load(response)
    except urllib.error.HTTPError as error:
        error.close()
        return f"Apache returned HTTP {error.code}"
    except (OSError, http.client.HTTPException) as error:
        return f"API unavailable ({error})"
    except ValueError:
        return "Empty or invalid JSON response"

    if not isinstance(status, dict):
        return "Unexpected health response"
    if status.get("model") != model:
        return f"Expected model {model}, got {status.get('model')!r}"
    if status.get("ok") is not True:
        return f"Waiting for Ollama to list {model}"
    return ""


def wait_for_health(model: str, timeout: float = 300) -> int:
    deadline = time.monotonic() + timeout
    previous = None
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        reason = check(model, min(10, remaining))
        if not reason:
            print(f"API ready. Ollama lists {model}.", flush=True)
            return 0
        if reason != previous:
            print(f"{reason}. Retrying...", flush=True)
            previous = reason
        time.sleep(max(0, min(5, deadline - time.monotonic())))

    print(f"Health check timed out after {timeout:g}s. Last result: {previous}. "
          "On EC2 run sudo journalctl -u chatbot-api -u httpd -u ollama -n 60 --no-pager",
          file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(wait_for_health(sys.argv[1]))
