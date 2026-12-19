def button(text, callback):
    return {"text": text, "callback_data": callback}


def send(api, chat_id, text, rows=None):
    if rows:
        api.call("sendMessage", chat_id=chat_id, text=text,
                 reply_markup={"inline_keyboard": rows})
    else:
        api.call("sendMessage", chat_id=chat_id, text=text)
