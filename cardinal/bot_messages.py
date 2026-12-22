def button(text, callback):
    return {"text": text, "callback_data": callback}


def send(api, chat_id, text, rows=None, *, parse_mode=None):
    payload = {"chat_id": chat_id, "text": text}
    if rows:
        payload["reply_markup"] = {"inline_keyboard": rows}
    if parse_mode:
        payload["parse_mode"] = parse_mode
    api.call("sendMessage", **payload)


def send_photo(api, chat_id, path, caption, rows=None, *, parse_mode=None):
    payload = {"chat_id": chat_id, "caption": caption}
    if rows:
        payload["reply_markup"] = {"inline_keyboard": rows}
    if parse_mode:
        payload["parse_mode"] = parse_mode
    return api.upload_photo(path, **payload)
