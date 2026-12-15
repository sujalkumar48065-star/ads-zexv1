# file: session_generator.py
#!/usr/bin/env python3
"""One-time interactive Telethon StringSession generator."""

import asyncio
import getpass
import json
import os
import sys

from telethon import TelegramClient
from telethon.errors import (
    AuthKeyDuplicatedError,
    FloodWaitError,
    PasswordHashInvalidError,
    PhoneCodeExpiredError,
    PhoneCodeInvalidError,
    PhoneNumberBannedError,
    PhoneNumberInvalidError,
    SessionPasswordNeededError,
)
from telethon.sessions import StringSession

MODELS = ["Samsung Galaxy S23", "iPhone 15 Pro", "Xiaomi 13", "OnePlus 11", "Google Pixel 8"]
SYSTEMS = ["Android 14", "iOS 17.2", "Android 13"]
APPS = ["10.2.3", "10.1.0", "10.2.1"]
OUTPUT_FILE = "sessions_generated.json"


def load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return default


def save_generated(account_name, session_string):
    current = load_json(OUTPUT_FILE, {})
    if not isinstance(current, dict):
        current = {}
    current[account_name] = session_string
    temp = OUTPUT_FILE + ".tmp"
    with open(temp, "w", encoding="utf-8") as handle:
        json.dump(current, handle, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp, OUTPUT_FILE)


def device_combos():
    return [
        {"device_model": model, "system_version": system, "app_version": app}
        for model in MODELS
        for system in SYSTEMS
        for app in APPS
    ]


def next_device(used):
    for combo in device_combos():
        key = (combo["device_model"], combo["system_version"], combo["app_version"])
        if key in used:
            continue
        used.add(key)
        combo = dict(combo)
        combo["lang_code"] = "en"
        combo["system_lang_code"] = "en-US"
        return combo
    raise RuntimeError("device fingerprint pool exhausted for this run")


def normalize_proxy(raw):
    if not raw:
        return None
    if isinstance(raw, dict):
        return (
            raw.get("type", "socks5"),
            raw.get("host"),
            int(raw.get("port", 0)),
            bool(raw.get("rdns", True)),
            raw.get("username") or raw.get("user"),
            raw.get("password") or raw.get("pass"),
        )
    return tuple(raw)


async def prompt_login(account_name, config, proxy, device):
    session = StringSession()
    client = TelegramClient(
        session,
        config["api_id"],
        config["api_hash"],
        proxy=proxy,
        **device,
    )
    await client.connect()
    try:
        if await client.is_user_authorized():
            print("[%s] session already authorized" % account_name)
            return session.save()

        phone = input("[%s] phone number (international format): " % account_name).strip()
        if not phone:
            raise RuntimeError("empty phone number")

        sent = await client.send_code_request(phone)
        for _ in range(6):
            code = input("[%s] login code: " % account_name).strip()
            try:
                await client.sign_in(phone=phone, code=code, phone_code_hash=sent.phone_code_hash)
                break
            except SessionPasswordNeededError:
                while True:
                    password = getpass.getpass("[%s] 2FA password: " % account_name)
                    try:
                        await client.sign_in(password=password)
                        break
                    except PasswordHashInvalidError:
                        print("[%s] wrong 2FA password, retry" % account_name)
                break
            except PhoneCodeInvalidError:
                print("[%s] invalid code, retry" % account_name)
            except PhoneCodeExpiredError:
                print("[%s] code expired, requesting a new one" % account_name)
                sent = await client.send_code_request(phone)
            except FloodWaitError as exc:
                wait = int(exc.seconds or 0) + 5
                print("[%s] FloodWait %ss, sleeping" % (account_name, wait))
                await asyncio.sleep(wait)
        else:
            raise RuntimeError("too many invalid code attempts")

        if not await client.is_user_authorized():
            raise RuntimeError("login did not complete")
        return session.save()
    finally:
        try:
            await client.disconnect()
        except Exception:
            pass


async def run(account_names):
    config = load_json("config.json", {})
    if not config.get("api_id") or not config.get("api_hash"):
        print("config.json api_id/api_hash are empty. Fill them from my.telegram.org first.")
        return 1

    proxies = load_json("proxies.json", {})
    used_devices = set()
    failures = 0

    for account_name in account_names:
        device = next_device(used_devices)
        proxy = normalize_proxy(proxies.get(account_name))
        print("\n=== %s | %s | %s | proxy=%s ===" % (
            account_name,
            device["device_model"],
            device["system_version"],
            (proxy[1] if proxy else "none"),
        ))
        try:
            session_string = await prompt_login(account_name, config, proxy, device)
        except AuthKeyDuplicatedError:
            print("[%s] AuthKeyDuplicatedError: session was used elsewhere. "
                  "Revoke it in Telegram and try again." % account_name)
            failures += 1
            continue
        except (PhoneNumberInvalidError, PhoneNumberBannedError) as exc:
            print("[%s] phone rejected: %s" % (account_name, exc))
            failures += 1
            continue
        except FloodWaitError as exc:
            print("[%s] FloodWait %ss at connect time" % (account_name, exc.seconds))
            failures += 1
            continue
        except Exception as exc:
            print("[%s] failed: %s: %s" % (account_name, type(exc).__name__, exc))
            failures += 1
            continue

        save_generated(account_name, session_string)
        print("\n----- COPY THIS INTO sessions.json -----")
        print('"%s": "%s"' % (account_name, session_string))
        print("-----------------------------------------")
        print("[%s] saved to %s" % (account_name, OUTPUT_FILE))

    if failures:
        print("\n%d account(s) failed." % failures)
        return 2
    return 0


def main():
    if len(sys.argv) < 2:
        print("usage: python session_generator.py <account_name> [account_name2 ...]")
        return 2
    return asyncio.run(run(sys.argv[1:]))


if __name__ == "__main__":
    raise SystemExit(main())
