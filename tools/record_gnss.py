#!/usr/bin/env python3
"""Record the ESP32's raw GNSS stream in one file per minute."""

import argparse
from datetime import datetime
from pathlib import Path
import socket
import sys
import tempfile
import time


PORT = 9000
OUTPUT_DIR = Path.home() / "Desktop" / "gnss-logs"


def record(host, output_dir):
    session_dir = None
    output = None
    output_minute = None
    try:
        while True:
            try:
                connection = socket.create_connection((host, PORT), timeout=5)
            except OSError as error:
                print(f"Cannot reach {host}:{PORT}: {error}. Retrying in 3 seconds.", flush=True)
                time.sleep(3)
                continue

            print(f"Connected to {host}:{PORT}", flush=True)
            idle_reported = False
            with connection:
                while True:
                    try:
                        data = connection.recv(65536)
                    except socket.timeout:
                        if not idle_reported:
                            print("No GNSS bytes yet. Close any other client connected to the ESP32.", flush=True)
                            idle_reported = True
                        continue
                    except OSError as error:
                        print(f"Connection lost: {error}", flush=True)
                        break
                    if not data:
                        print("ESP32 closed the connection.", flush=True)
                        break
                    idle_reported = False

                    minute = int(time.time()) // 60
                    if minute != output_minute:
                        if output is not None:
                            output.close()
                        if session_dir is None:
                            output_dir.mkdir(parents=True, exist_ok=True)
                            started = datetime.now().strftime("%Y%m%d-%H%M%S")
                            session_dir = Path(tempfile.mkdtemp(prefix=f"{started}-", dir=output_dir))
                        stamp = datetime.fromtimestamp(minute * 60).astimezone()
                        path = session_dir / stamp.strftime("f9p-%Y%m%d-%H%M%z.ubx")
                        output = path.open("ab")
                        output_minute = minute
                        print(f"Recording {path}", flush=True)
                    output.write(data)
                    output.flush()

            print("Reconnecting in 3 seconds.", flush=True)
            time.sleep(3)
    finally:
        if output is not None:
            output.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", nargs="?", help="ESP32 hotspot IP address or hostname")
    args = parser.parse_args()
    try:
        host = args.host or input("ESP32 hotspot IP address: ").strip()
        if not host:
            parser.error("enter the ESP32's IP address or hostname")
        record(host, OUTPUT_DIR)
    except KeyboardInterrupt:
        print("\nRecording stopped.")
    except (OSError, EOFError) as error:
        print(f"Recording stopped: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
