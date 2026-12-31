"""Local-only SMTP mailbox for Playwright. Accept synthetic example.com mail only."""

import asyncio
import os
import re
from email import policy
from email.parser import BytesParser
from pathlib import Path

from aiosmtpd.controller import Controller


class Sink:
    async def handle_DATA(self, server, session, envelope):  # noqa: N802
        message = BytesParser(policy=policy.default).parsebytes(envelope.content)
        text = message.get_body(preferencelist=("plain",)).get_content()
        for address in envelope.rcpt_tos:
            if not re.fullmatch(r"shop[0-9]+@example\.com", address):
                continue
            guest = re.search(r"http://127\.0\.0\.1:[0-9]+/guest#[a-f0-9-]{36}\.[a-f0-9]{64}", text)
            if guest:
                (Path(os.environ["E2E_MAIL_DIR"]) / f"{address}.guest").write_text(guest.group(), encoding="utf-8")
            for kind in ("verify-email", "reset-password"):
                link = re.search(rf"http://127\.0\.0\.1:[0-9]+/{kind}\?token=[\w-]+", text)
                if link:
                    target = Path(os.environ["E2E_MAIL_DIR"]) / f"{address}.{kind}"
                    target.write_text(link.group(), encoding="utf-8")
        return "250 OK"


async def main():
    directory = Path(os.environ["E2E_MAIL_DIR"])
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    controller = Controller(Sink(), hostname="127.0.0.1", port=int(os.environ["SMTP_PORT"]))
    controller.start()
    try:
        await asyncio.Event().wait()
    finally:
        controller.stop()


if __name__ == "__main__":
    asyncio.run(main())
