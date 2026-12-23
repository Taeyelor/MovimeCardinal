import json
import os
import re
from itertools import chain
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import uuid4


CLOUD_ENDPOINT = "https://api.telegram.org"
CLOUD_VIDEO_LIMIT = 50_000_000


class TelegramRejected(RuntimeError):
    def __init__(self, message, *, message_missing=False, not_modified=False, code=None):
        super().__init__(message)
        self.message_missing = message_missing
        self.not_modified = not_modified
        self.code = code


class TelegramUncertain(RuntimeError):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Telegram:
    def __init__(self, base, token, *, private_http_endpoint=None):
        if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
            raise ValueError("Set CARDINAL_TELEGRAM_TOKEN to the BotFather token.")
        url = urlsplit(base)
        private_http = (base == private_http_endpoint and url.scheme == "http"
                        and url.port and url.path in {"", "/"})
        if (url.scheme not in {"http", "https"} or not url.hostname or url.username
                or url.password or url.query or url.fragment or
                (url.scheme == "http" and not private_http
                 and url.hostname not in {"localhost", "127.0.0.1", "::1"})):
            raise ValueError("Use HTTPS, loopback HTTP, or the explicitly configured private Bot API endpoint.")
        self.base = base.rstrip("/")
        self.cloud = url.hostname == "api.telegram.org"
        self.token = token
        self.opener = build_opener(ProxyHandler({}), NoRedirect()) if private_http else build_opener(NoRedirect())

    @classmethod
    def from_env(cls):
        return cls(os.environ.get("CARDINAL_TELEGRAM_API", CLOUD_ENDPOINT),
                   os.environ.get("CARDINAL_TELEGRAM_TOKEN", ""),
                   private_http_endpoint=os.environ.get("CARDINAL_TELEGRAM_PRIVATE_HTTP"))

    def call(self, method, **payload):
        return self._request(method, json.dumps(payload).encode("utf-8"),
                             {"Content-Type": "application/json"})

    def check_video(self, path):
        if not Path(path).is_file():
            raise TelegramRejected("The rendition file is missing.")
        if self.cloud and Path(path).stat().st_size > CLOUD_VIDEO_LIMIT:
            raise TelegramRejected("Video exceeds the cloud Bot API limit (50 MB).")

    def upload_photo(self, path, *, edit=False, **payload):
        method = "editMessageMedia" if edit else "sendPhoto"
        caption = payload.pop("caption", "")
        if edit:
            payload["media"] = {"type": "photo", "media": "attach://photo", "caption": caption}
        else:
            payload["caption"] = caption
        try:
            photo = path if isinstance(path, bytes) else Path(path).read_bytes()
        except OSError:
            raise TelegramRejected("The cover file could not be opened.") from None
        boundary = uuid4().hex
        body = bytearray()
        if not edit:
            payload.pop("photo", None)
        for name, value in payload.items():
            value = value if isinstance(value, str) else json.dumps(value)
            body.extend((f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"'
                         f"\r\n\r\n{value}\r\n").encode())
        body.extend((f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; '
                     'filename="cover.jpg"\r\nContent-Type: image/jpeg\r\n\r\n').encode())
        body.extend(photo)
        body.extend(f"\r\n--{boundary}--\r\n".encode())
        return self._request(method, bytes(body), {"Content-Type": f"multipart/form-data; boundary={boundary}"})

    def upload_video(self, path, **payload):
        self.check_video(path)
        if not self.cloud:
            return self.call("sendVideo", video=Path(path).resolve().as_uri(), **payload)
        boundary = uuid4().hex
        fields = bytearray()
        for name, value in payload.items():
            value = value if isinstance(value, str) else json.dumps(value)
            fields.extend((f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"'
                           f"\r\n\r\n{value}\r\n").encode())
        fields.extend((f'--{boundary}\r\nContent-Disposition: form-data; name="video"; '
                       'filename="episode.mp4"\r\nContent-Type: video/mp4\r\n\r\n').encode())
        suffix = f"\r\n--{boundary}--\r\n".encode()
        try:
            video = Path(path).open("rb")
        except OSError:
            raise TelegramRejected("The rendition file could not be opened.") from None
        with video:
            size = os.fstat(video.fileno()).st_size
            if size > CLOUD_VIDEO_LIMIT:
                raise TelegramRejected("Video exceeds the cloud Bot API limit (50 MB).")
            return self._request("sendVideo", chain((bytes(fields),),
                                 iter(lambda: video.read(256 * 1024), b""), (suffix,)), {
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Content-Length": str(len(fields) + size + len(suffix)),
            })

    def _request(self, method, body, headers):
        request = Request(f"{self.base}/bot{self.token}/{method}",
                          data=body, headers=headers)
        try:
            with self.opener.open(request, timeout=180) as response:
                data = json.load(response)
        except HTTPError as error:
            with error:
                try:
                    data = json.load(error)
                except (ValueError, OSError):
                    raise TelegramUncertain("Bot API returned an unreadable error.") from None
            if (isinstance(data, dict) and data.get("ok") is False
                    and error.code in {400, 401, 403, 404, 409, 413, 429}
                    and data.get("error_code") == error.code):
                missing = (error.code == 400 and method == "deleteMessage"
                           and data.get("description") == "Bad Request: message to delete not found")
                unchanged = (error.code == 400 and method in {"editMessageText", "editMessageCaption", "editMessageMedia", "editMessageReplyMarkup"}
                             and str(data.get("description", "")).startswith("Bad Request: message is not modified"))
                raise TelegramRejected(f"Bot API rejected {method} ({error.code}).",
                                       message_missing=missing, not_modified=unchanged, code=error.code) from None
            raise TelegramUncertain(f"Bot API did not confirm {method}.") from None
        except (URLError, OSError, ValueError, EOFError):
            raise TelegramUncertain(f"Bot API did not confirm {method}.") from None
        if not isinstance(data, dict) or data.get("ok") is not True or "result" not in data:
            raise TelegramUncertain(f"Bot API did not confirm {method}.")
        return data["result"]
