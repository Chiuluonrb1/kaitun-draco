from datetime import datetime
from prompt_toolkit import Application
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import Layout
from prompt_toolkit.layout.containers import HSplit, Window
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.styles import Style
from prompt_toolkit.widgets import TextArea
import storage

TITLE = "NHÓM 2 THẰNG TAY SAI"

messages = []
app = None
chat_box = None


def current_timestamp():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def load_history():
    global messages
    messages = storage.get_history()


def add_message(sender, content):
    sender = str(sender).upper()
    content = str(content)

    storage.save_message(sender, content)
    messages.append({
        "sender": sender,
        "content": content,
        "created_at": current_timestamp(),
    })

    if app is not None:
        app.invalidate()


def display_name(sender):
    names = {
        "YOU": "Đại ca có việc cần nhờ",
        "GPT": "ChatGPT",
        "GEMINI": "Gemini",
        "SYSTEM": "HỆ THỐNG",
    }
    return names.get(sender, sender)


def format_timestamp(value):
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.astimezone().strftime("%H:%M:%S")
    except (ValueError, TypeError, OverflowError):
        return "--:--:--"


def render_messages():
    result = []
    for item in messages:
        sender = item.get("sender", "SYSTEM")
        content = item.get("content", "")
        timestamp = format_timestamp(item.get("created_at"))

        result.append(("", f"[{timestamp}] "))
        style_name = {
            "YOU": "class:you",
            "GPT": "class:gpt",
            "GEMINI": "class:gemini",
        }.get(sender, "class:system")

        result.append((style_name, display_name(sender)))
        result.append(("", f": {content}\n"))

    return result


def send_message():
    value = chat_box.text.strip()
    if not value:
        return

    chat_box.text = ""
    command = value.lower()

    if command == "/exit":
        app.exit()
        return

    add_message("YOU", value)

    if command == "/help":
        add_message(
            "SYSTEM",
            "Lệnh: /help, /count, /history, /exit. "
            "Nhấn Ctrl+X để thoát phòng."
        )
    elif command == "/count":
        add_message(
            "SYSTEM",
            f"Tổng số tin nhắn đã lưu: {storage.count_messages()}."
        )
    elif command == "/history":
        add_message(
            "SYSTEM",
            f"Đang hiển thị {len(messages)} tin nhắn trong lịch sử."
        )
    else:
        add_message(
            "SYSTEM",
            "Tin nhắn đã được lưu vào SQLite. "
            "ChatGPT và Gemini chưa được kết nối API."
        )

    if app is not None:
        app.invalidate()


kb = KeyBindings()


@kb.add("c-x")
def exit_room(event):
    event.app.exit()


@kb.add("c-c")
def exit_ctrl_c(event):
    event.app.exit()


@kb.add("enter")
def enter_message(event):
    send_message()


load_history()

if not messages:
    add_message("SYSTEM", "Chào mừng Đại ca đến với Nhóm 2 thằng tay sai!")
    add_message("SYSTEM", "Lịch sử trò chuyện được lưu tự động.")


chat_box = TextArea(
    height=3,
    prompt="Đại ca: ",
    multiline=False,
    wrap_lines=True,
)

message_view = Window(
    content=FormattedTextControl(render_messages),
    wrap_lines=True,
)

style = Style.from_dict({
    "you": "bold #00ffff",
    "gpt": "bold #00afff",
    "gemini": "bold #00ff00",
    "system": "bold #ffff00",
})

root = HSplit([
    Window(
        content=FormattedTextControl(
            lambda: [("class:system", f" {TITLE} ")]
        ),
        height=1,
    ),
    message_view,
    Window(height=1, char="-"),
    chat_box,
])

app = Application(
    layout=Layout(root),
    key_bindings=kb,
    style=style,
    full_screen=True,
)

try:
    app.run()
except (KeyboardInterrupt, EOFError):
    pass

print("\nĐã thoát Nhóm 2 thằng tay sai.")
