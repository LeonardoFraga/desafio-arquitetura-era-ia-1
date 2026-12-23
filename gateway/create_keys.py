import os
import time

import httpx

APP_KEY = os.environ["GATEWAY_APP_KEY"]
APP_CAPABILITIES = ["classify-ticket", "suggest-reply", "topics-report", "extract-order"]

admin = httpx.Client(base_url="http://127.0.0.1:4000", timeout=30,
                     headers={"Authorization": f"Bearer {os.environ['LITELLM_MASTER_KEY']}"})


def wait_for_gateway():
    while True:
        try:
            if admin.get("/health/readiness").is_success:
                return
        except httpx.TransportError:
            pass
        time.sleep(1)


def save_key(key, **settings):
    found = admin.get("/key/info", params={"key": key})
    if found.status_code != 404:
        found.raise_for_status()
    action = "update" if found.is_success else "generate"
    admin.post(f"/key/{action}", json={"key": key, **settings}).raise_for_status()


wait_for_gateway()
save_key(APP_KEY, key_alias="app", models=APP_CAPABILITIES)
