"""Console WebSocket client demonstrating subscribe + live event notifications."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

import websockets


async def run_client(url: str, token: str, resource_id: str, max_events: int) -> None:
    ws_url = f"{url}?token={token}"
    print(f"Connecting to {url} (JWT provided in query string)...")
    async with websockets.connect(ws_url) as ws:
        welcome = await ws.recv()
        print(f"[WELCOME] {welcome}")

        sub_msg = {"action": "subscribe", "resource_id": resource_id}
        await ws.send(json.dumps(sub_msg))
        print(f"[SENT]    {json.dumps(sub_msg)}")

        ack = await ws.recv()
        print(f"[ACK]     {ack}")

        print(f"Listening for up to {max_events} live events on {resource_id}...")
        for idx in range(1, max_events + 1):
            event = await ws.recv()
            print(f"[EVENT {idx}] {event}")


def main() -> None:
    parser = argparse.ArgumentParser(description="WebSocket console client for SCM-4166")
    parser.add_argument("--url", default="ws://127.0.0.1:8000/ws/availability")
    parser.add_argument("--resource", default="4166-R1")
    parser.add_argument("--token", default=os.getenv("API_JWT_TOKEN", ""))
    parser.add_argument("--events", type=int, default=3)
    args = parser.parse_args()

    if not args.token:
        print("ERROR: Provide --token or set API_JWT_TOKEN.", file=sys.stderr)
        sys.exit(1)

    asyncio.run(run_client(args.url, args.token, args.resource, args.events))


if __name__ == "__main__":
    main()
