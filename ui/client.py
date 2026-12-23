"""HTTP client for the back end, plus an optional embedded one for single-process hosts."""
from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

import httpx
import streamlit as st

API_URL = os.getenv("API_URL", "").rstrip("/")
EMBEDDED_PORT = int(os.getenv("EMBEDDED_API_PORT", "8100"))


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


@st.cache_resource(show_spinner="Starting...")
def base_url() -> str:
    """API_URL if set. Otherwise run the API inside this process, so `streamlit run` is all a host needs."""
    if API_URL:
        return API_URL
    root = str(Path(__file__).resolve().parents[1])
    if root not in sys.path:
        sys.path.insert(0, root)
    import uvicorn
    from studyapp.api import app
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=EMBEDDED_PORT, log_level="warning"))
    server.install_signal_handlers = lambda: None  # only allowed in the main thread
    threading.Thread(target=server.run, daemon=True).start()
    url = f"http://127.0.0.1:{EMBEDDED_PORT}"
    for _ in range(300):
        try:
            httpx.get(f"{url}/health", timeout=1).raise_for_status()
            return url
        except httpx.HTTPError:
            time.sleep(0.1)
    raise RuntimeError("The API did not start. See the server log.")


@st.cache_resource
def _http() -> httpx.Client:
    return httpx.Client(timeout=httpx.Timeout(300, connect=10))  # writing a quiz can take a minute


def call(method: str, path: str, **kw):
    token = st.session_state.get("token")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        r = _http().request(method, base_url() + path, headers=headers, **kw)
    except httpx.HTTPError as e:
        raise ApiError(0, "Can't reach the server. Is the API running?") from e
    if r.status_code == 401 and token:
        st.session_state.clear()
        st.rerun()
    if r.is_error:
        try:
            detail = r.json()["detail"]
            if isinstance(detail, list):  # FastAPI validation errors
                detail = "; ".join(f"{d['loc'][-1]}: {d['msg']}" for d in detail)
        except (ValueError, KeyError):
            detail = f"Server error ({r.status_code})."
        raise ApiError(r.status_code, detail)
    if r.status_code == 204:
        return None
    return r.content if r.headers["content-type"].startswith("image/") else r.json()


def get(path, **params):
    return call("GET", path, params=params)


def post(path, body=None, **kw):
    return call("POST", path, json=body, **kw)


def delete(path):
    return call("DELETE", path)
