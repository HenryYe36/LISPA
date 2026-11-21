"""Small chat-completion client for the analyzer.

provider "openai" (any OpenAI-compatible URL) or "azure" (endpoint, deployment, api-version).
"""
import time
import requests


class LLMClient:
    def __init__(self, cfg):
        self.cfg = cfg
        self.provider = cfg.get("provider", "openai")
        self.model = cfg["model"]
        self.timeout = cfg.get("timeout_s", 180)
        self.max_retries = max(6, cfg.get("max_retries", 3))
        self.sleep = cfg.get("sleep_between_calls_s", 0)
        self.n_calls = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.api_time_s = 0.0          # time inside successful requests
        self.wait_s = 0.0              # pauses between calls and retry back-off
        key = cfg.get("api_key") or ""
        if self.provider == "azure":
            az = cfg["azure"]
            self.url = (f"{az['endpoint'].rstrip('/')}/openai/deployments/{az['deployment']}"
                        f"/chat/completions?api-version={az['api_version']}")
            self.headers = {"api-key": key, "Content-Type": "application/json"}
        else:  # openai / openai_compatible
            self.url = cfg["api_url"]
            self.headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}

    def chat(self, system, user, temperature):
        body = {"messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "temperature": temperature}
        if self.provider != "azure":
            body["model"] = self.model
        last_err = None
        for attempt in range(1, self.max_retries + 1):
            t_req = time.time()
            try:
                r = requests.post(self.url, headers=self.headers, json=body, timeout=self.timeout)
                r.raise_for_status()
                j = r.json()
                self.api_time_s += time.time() - t_req
                usage = j.get("usage") or {}
                self.prompt_tokens += int(usage.get("prompt_tokens", 0))
                self.completion_tokens += int(usage.get("completion_tokens", 0))
                self.n_calls += 1
                if self.sleep:
                    time.sleep(self.sleep)
                    self.wait_s += self.sleep
                return j["choices"][0]["message"]["content"]
            except Exception as e:  # network / rate limit / schema
                last_err = e
                wait = min(60, 5 * attempt)
                resp = getattr(e, "response", None)
                if resp is not None and resp.status_code == 429:   # rate limit, honour Retry-After
                    wait = max(60, int(float(resp.headers.get("retry-after", 60))))
                time.sleep(wait)
                self.wait_s += wait
        raise RuntimeError(f"LLM call failed after {self.max_retries} attempts: {last_err}")

    def usage(self):
        return {"calls": self.n_calls, "prompt_tokens": self.prompt_tokens,
                "completion_tokens": self.completion_tokens,
                "api_time_s": round(self.api_time_s, 1), "wait_s": round(self.wait_s, 1)}
