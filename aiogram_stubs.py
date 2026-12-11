"""Минимальные заглушки aiogram, чтобы прогнать обработчики без сети и без установки aiogram.
Используются ТОЛЬКО если настоящий aiogram не установлен. Это не замена проверки в Telegram."""
import sys
import types


def install() -> bool:
    try:
        import aiogram  # noqa: F401
        return False
    except ImportError:
        pass

    class _Chain:
        def __init__(self, path=()):
            self._path = tuple(path)

        def __getattr__(self, name):
            return _Chain(self._path + (name,))

        def __eq__(self, other):
            return ("eq", self._path, other)

        def __hash__(self):
            return hash(self._path)

        def startswith(self, *args):
            return ("sw", self._path, args)

    class Router:
        def __init__(self):
            self.handlers = []

        def _reg(self, kind):
            def deco_factory(*filters):
                def deco(fn):
                    self.handlers.append((kind, filters, fn))
                    return fn
                return deco
            return deco_factory

        @property
        def message(self):
            return self._reg("message")

        @property
        def callback_query(self):
            return self._reg("callback")

    class FakeBot:
        sent = []
        files = {}

        async def download(self, doc, destination=None, **kw):
            import shutil as _sh
            _sh.copyfile(FakeBot.files[doc.file_id], destination)

        async def send_message(self, chat_id, text, **kw):
            FakeBot.sent.append((chat_id, text))

        async def send_document(self, *a, **kw):
            FakeBot.sent.append(("doc", a))

    class Message:
        _ids = iter(range(1, 10 ** 9))

        def __init__(self, text="", user=None, photo=False, reply_to=None, chat_id=1, chat_type="private", document=None):
            self.text, self.from_user, self.out = text, user, []
            self.document = document
            self.bot, self.reply_to_message, self.message_id = FakeBot(), reply_to, next(Message._ids)
            self.chat = types.SimpleNamespace(id=chat_id, type=chat_type)
            self.photo = [types.SimpleNamespace(file_id="FID")] if photo else []

        async def answer_photo(self, photo, caption=None, reply_markup=None, **kw):
            self.out.append(("photo", caption, reply_markup))
            return Message("", self.from_user, photo=True)

        async def edit_media(self, media, reply_markup=None, **kw):
            self.out.append(("editmedia", media.caption, reply_markup))
            return Message("", self.from_user, photo=True)

        async def delete(self):
            self.out.append(("delete", "", None))

        async def answer(self, text, reply_markup=None, **kw):
            self.out.append(("answer", text, reply_markup))

        async def edit_text(self, text, reply_markup=None, **kw):
            self.out.append(("edit", text, reply_markup))

        async def answer_document(self, *a, **kw):
            self.out.append(("doc", a, kw))

    class CallbackQuery:
        def __init__(self, data, user, message):
            self.data, self.from_user, self.message, self.alerts = data, user, message, []
            self.bot = FakeBot()

        async def answer(self, text=None, show_alert=False, **kw):
            self.alerts.append((text, show_alert))

    class User:
        def __init__(self, uid, first_name="T", username="t"):
            self.id, self.first_name, self.username, self.is_bot = uid, first_name, username, False

    class CommandObject:
        def __init__(self, args=None):
            self.args = args

    def command(*names, **kw):
        return ("cmd", names)

    class Builder:
        def __init__(self):
            self.buttons = []

        def button(self, text, callback_data=None, **kw):
            self.buttons.append({"text": text, "callback_data": callback_data})

        def adjust(self, *a, **kw):
            return self

        def as_markup(self):
            return list(self.buttons)

    def mod(name, **attrs):
        m = types.ModuleType(name)
        m.__dict__.update(attrs)
        sys.modules[name] = m
        return m

    class TelegramBadRequest(Exception):
        pass

    class _Any:
        def __init__(self, *a, **kw):
            pass

    mod("aiogram", F=_Chain(), Router=Router, BaseMiddleware=object, Bot=_Any, Dispatcher=_Any)
    mod("aiogram.filters", Command=command, CommandStart=lambda: ("cmd", ("start",)), CommandObject=CommandObject)
    class InputMediaPhoto:
        def __init__(self, media=None, caption=None, parse_mode=None):
            self.media, self.caption, self.parse_mode = media, caption, parse_mode

    mod("aiogram.types", Message=Message, CallbackQuery=CallbackQuery, BotCommand=_Any, ErrorEvent=_Any,
        MenuButtonCommands=_Any, FSInputFile=_Any, InputMediaPhoto=InputMediaPhoto)
    mod("aiogram.exceptions", TelegramBadRequest=TelegramBadRequest)
    mod("aiogram.utils", )
    mod("aiogram.utils.keyboard", InlineKeyboardBuilder=Builder)
    mod("aiogram.client", )
    mod("aiogram.client.default", DefaultBotProperties=_Any)
    mod("aiogram.enums", ParseMode=types.SimpleNamespace(HTML="HTML"))
    sys.modules["_stub_bot"] = types.SimpleNamespace(FakeBot=FakeBot)
    sys.modules["aiogram"].types = sys.modules["aiogram.types"]
    sys.modules["_stub_user"] = types.SimpleNamespace(User=User)
    return True
