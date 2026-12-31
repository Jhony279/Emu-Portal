"""Run with `python -m app`. One worker only: live sessions are held in memory."""

import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "app.main:create_app",
        factory=True,
        host="0.0.0.0",
        port=8080,
        workers=1,
        # Nginx Proxy Manager sits in front and tells us the scheme and client address.
        proxy_headers=True,
        forwarded_allow_ips="*",
        # Streaming: no compression, no size cap, and dead browsers noticed by ping.
        ws="websockets-sansio",
        ws_per_message_deflate=False,
        ws_max_size=256 * 1024 * 1024,
        ws_ping_interval=20,
        ws_ping_timeout=60,
        timeout_graceful_shutdown=5,
        access_log=False,
    )
