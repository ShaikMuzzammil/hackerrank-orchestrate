"""Language-model access for the agent.

Two interchangeable backends share one interface:

* ``openai``  - any OpenAI-compatible chat endpoint, configured with the
                environment variables ``LLM_BASE_URL``, ``LLM_API_KEY`` and
                ``LLM_MODEL`` (secrets stay in the environment).
* ``zai``     - the ``z-ai`` command line SDK (GLM models from Z.ai).

Every call is recorded in a :class:`Usage` log (model, tokens, latency) so the
token report can be rebuilt from the run that produced ``output.csv``.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request

DEFAULT_MODEL = {"zai": "glm-4-plus", "zai-vision": "glm-5.3-flash"}


class Pacer:
    """Keeps the agent's token rate inside a rolling one-minute budget.

    The model provider throttles by tokens consumed, not by requests: a burst is accepted and then
    every call is rejected (HTTP 429) for several minutes. The pacer waits before a call when the
    last minute is already full, and adapts the budget: it creeps up while no call is throttled and
    drops sharply as soon as one is.
    """

    def __init__(self, tokens_per_minute=10000.0, minimum=5000.0, maximum=14000.0):
        self.budget = float(tokens_per_minute)
        self.minimum, self.maximum = float(minimum), float(maximum)
        self.window = []
        self.lock = threading.Lock()
        self.last_throttled = 0.0
        self.last_change = time.time()

    def _trim(self, now):
        self.window = [w for w in self.window if now - w[0] < 60.0]

    def _need(self):
        """Tokens the next call is likely to need: the average of the last calls (calls are not known in advance)."""
        recent = [w[1] for w in self.window[-5:] if w[1]]
        return max(2000.0, sum(recent) / len(recent)) if recent else 2000.0

    def wait(self):
        """Block until the rolling window has room for another call."""
        while True:
            with self.lock:
                now = time.time()
                self._trim(now)
                used = sum(w[1] for w in self.window)
                if used + self._need() <= self.budget or not self.window:
                    return
                # the window frees up as its oldest entries age out
                wake = now + 5.0
                for t, tokens in self.window:
                    if used - tokens + self._need() <= self.budget:
                        wake = min(wake, t + 60.05)
                        break
                self._adapt(now)
            time.sleep(max(0.05, min(wake - time.time(), 5.0)))

    def spent(self, tokens):
        with self.lock:
            self.window.append((time.time(), int(tokens or 0)))

    def throttled(self):
        with self.lock:
            self.last_throttled = time.time()
            self.budget = max(self.minimum, self.budget * 0.7)
            self.last_change = time.time()

    def _adapt(self, now):
        if now - self.last_change < 240.0:
            return
        if self.last_throttled and now - self.last_throttled < 600.0:
            return
        self.budget = min(self.maximum, self.budget * 1.08)
        self.last_change = now


class Usage:
    """Append-only record of model calls; optionally mirrored to a JSONL file per worker process."""

    def __init__(self, log_path=None):
        self.calls = []
        self.log_path = log_path
        self._lock = threading.Lock()
        # the calls are also kept per thread: worker threads share this object, and a case's trace
        # must list only the calls made while that case was running
        self._local = threading.local()

    def thread_calls(self):
        """The calls recorded by the calling thread, in order."""
        return getattr(self._local, "calls", [])

    def add(self, **rec):
        with self._lock:
            self.calls.append(rec)
            local = getattr(self._local, "calls", None)
            if local is None:
                local = self._local.calls = []
            local.append(rec)
            if self.log_path:
                os.makedirs(os.path.dirname(self.log_path), exist_ok=True)
                with open(self.log_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def totals(self):
        by_model = {}
        for c in self.calls:
            m = by_model.setdefault(c["model"], {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0,
                                                 "reasoning_tokens": 0, "latency_s": 0.0})
            u = c.get("usage") or {}
            m["calls"] += 1
            m["prompt_tokens"] += u.get("prompt_tokens", 0) or 0
            m["completion_tokens"] += u.get("completion_tokens", 0) or 0
            m["total_tokens"] += u.get("total_tokens", 0) or 0
            m["reasoning_tokens"] += (u.get("completion_tokens_details") or {}).get("reasoning_tokens", 0) or 0
            m["latency_s"] += c.get("latency_s", 0) or 0
        return by_model

    def dump(self, path):
        with open(path, "w", encoding="utf-8") as f:
            for c in self.calls:
                f.write(json.dumps(c, ensure_ascii=False) + "\n")


def extract_json(text):
    """Parse the first JSON object or array in a reply, tolerating ``` fences and stray prose."""
    if text is None:
        return None
    s = text.strip()
    if s.startswith("```"):
        s = s.strip("`")
        if s.lower().startswith("json"):
            s = s[4:]
    try:
        return json.loads(s)
    except ValueError:
        pass
    for opener, closer in (("{", "}"), ("[", "]")):
        start = s.find(opener)
        while start != -1:
            depth, in_str, esc = 0, False, False
            for i in range(start, len(s)):
                ch = s[i]
                if in_str:
                    if esc:
                        esc = False
                    elif ch == "\\":
                        esc = True
                    elif ch == '"':
                        in_str = False
                elif ch == '"':
                    in_str = True
                elif ch == opener:
                    depth += 1
                elif ch == closer:
                    depth -= 1
                    if depth == 0:
                        try:
                            return json.loads(s[start:i + 1])
                        except ValueError:
                            break
            start = s.find(opener, start + 1)
    return None


class LLM:
    def __init__(self, backend=None, usage=None, cache_dir=None, work_dir=None, timeout=180, enabled=True, pacer=None):
        self.pacer = pacer
        self.backend = (backend or os.environ.get("ORCHESTRATE_LLM_BACKEND") or
                        ("openai" if os.environ.get("LLM_API_KEY") and os.environ.get("LLM_BASE_URL") else "zai")).lower()
        self.usage = usage or Usage()
        self.cache_dir = cache_dir
        self.work_dir = work_dir or tempfile.gettempdir()
        self.timeout = timeout
        self.enabled = enabled
        if self.cache_dir:
            os.makedirs(self.cache_dir, exist_ok=True)

    # -- caching ---------------------------------------------------------------
    def _cache_path(self, kind, system, user, images=()):
        if not self.cache_dir:
            return None
        h = hashlib.sha256(json.dumps([kind, system, user, list(images)]).encode("utf-8")).hexdigest()
        return os.path.join(self.cache_dir, h + ".json")

    def _record(self, tag, model, usage, latency, cached):
        self.usage.add(tag=tag, model=model, usage=usage, latency_s=round(latency, 3), cached=cached, ts=round(time.time(), 3))

    # -- text ------------------------------------------------------------------
    def chat(self, system, user, tag="chat", images=()):
        """Return the assistant text for one turn. ``images`` are local paths sent as image inputs."""
        if not self.enabled:
            raise RuntimeError("language model disabled")
        cache = self._cache_path("chat", system, user, images)
        if cache and os.path.exists(cache):
            with open(cache, encoding="utf-8") as f:
                d = json.load(f)
            self._record(tag, d.get("model", "cached"), d.get("usage"), 0.0, True)
            return d["text"]
        last = None
        # a throttle can last several minutes, so the pauses grow to two minutes and stay there
        pauses = (5, 10, 20, 40, 60, 90) + (120,) * 6
        for attempt in range(len(pauses) + 1):
            if self.pacer is not None:
                self.pacer.wait()
            start = time.time()
            try:
                if self.backend == "openai":
                    text, model, usage = self._openai(system, user, images)
                else:
                    text, model, usage = self._zai(system, user, images)
                self._record(tag, model, usage, time.time() - start, False)
                if self.pacer is not None:
                    self.pacer.spent((usage or {}).get("total_tokens"))
                if cache:
                    # written through a temporary name so a second worker never reads a half-written entry
                    tmp = cache + f".{os.getpid()}.{threading.get_ident()}.tmp"
                    with open(tmp, "w", encoding="utf-8") as f:
                        json.dump({"text": text, "model": model, "usage": usage}, f, ensure_ascii=False)
                    os.replace(tmp, cache)
                return text
            except (RuntimeError, OSError, ValueError, urllib.error.URLError) as e:  # noqa: PERF203
                last = e
                # a rate limit (HTTP 429) needs a longer, growing pause than a transient error
                throttled = "429" in str(e) or "Too many requests" in str(e)
                if throttled and self.pacer is not None:
                    self.pacer.throttled()
                time.sleep(pauses[attempt] if throttled else min(20.0, 2.0 * (attempt + 1)))
                if throttled:
                    self.usage.add(tag=tag + ":throttled", model="none", usage={}, latency_s=0.0, cached=False, ts=round(time.time(), 3))
        raise RuntimeError(f"language model call failed after {len(pauses) + 1} attempts: {last}")

    def chat_json(self, system, user, tag="json", images=()):
        """Like :meth:`chat`, but parse a JSON reply; returns ``(object_or_None, raw_text)``."""
        text = self.chat(system, user, tag=tag, images=images)
        obj = extract_json(text)
        if obj is None:
            fix = "The previous reply was not valid JSON. Return the same answer as one JSON object with no markdown fences and no commentary."
            text = self.chat(system, user + "\n\n" + fix, tag=tag + ":repair", images=images)
            obj = extract_json(text)
        return obj, text

    # -- backends --------------------------------------------------------------
    def _openai(self, system, user, images):
        base = os.environ["LLM_BASE_URL"].rstrip("/")
        model = os.environ.get("LLM_MODEL", "glm-4-plus")
        content = [{"type": "text", "text": user}] + [{"type": "image_url", "image_url": {"url": _data_url(p)}} for p in images]
        body = {"model": model, "temperature": 0, "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}]}
        req = urllib.request.Request(f"{base}/chat/completions", data=json.dumps(body).encode("utf-8"),
                                     headers={"Content-Type": "application/json", "Authorization": f"Bearer {os.environ['LLM_API_KEY']}"})
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            d = json.loads(resp.read().decode("utf-8"))
        return d["choices"][0]["message"]["content"], d.get("model", model), d.get("usage", {})

    def _zai(self, system, user, images):
        cmd = ["z-ai", "vision" if images else "chat"]
        out = os.path.join(tempfile.mkdtemp(prefix="orch_", dir=self.work_dir), "out.json")
        if images and system:
            # the vision command has no --system flag, so instructions travel with the message
            user = f"{system}\n\n{user}"
        cmd += ["-p", user, "-o", out]
        if images:
            for p in images:
                cmd += ["-i", p]
        elif system:
            cmd += ["-s", system]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=self.timeout, cwd=os.path.dirname(out))
        if not os.path.exists(out):
            raise RuntimeError(f"z-ai produced no output (exit {proc.returncode}): {proc.stderr[-300:]}")
        with open(out, encoding="utf-8") as f:
            d = json.load(f)
        try:
            os.remove(out)
            os.rmdir(os.path.dirname(out))
        except OSError:
            pass
        return d["choices"][0]["message"]["content"], d.get("model", DEFAULT_MODEL["zai" if not images else "zai-vision"]), d.get("usage", {})


def _data_url(path):
    import base64
    ext = os.path.splitext(path)[1].lower().lstrip(".") or "jpeg"
    mime = "image/png" if ext == "png" else "image/jpeg"
    with open(path, "rb") as f:
        return f"data:{mime};base64,{base64.b64encode(f.read()).decode('ascii')}"
