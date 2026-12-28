import sys
from datetime import datetime

from prompt_toolkit import PromptSession
from prompt_toolkit.application import Application
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import Layout
from prompt_toolkit.layout.containers import HSplit, Window
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.styles import Style
from prompt_toolkit.widgets import TextArea
from prompt_toolkit.key_binding.key_processor import KeyPress

TITLE = "KAITUN DRACO AI ROOM"
messages = []

def add_message(sender, content):
    now = datetime.now().strftime("%H:%M:%S")
    messages.append((sender, content, now))

def render_messages():
    result = []
    for sender, content, now in messages[-100:]:
        result.append(("", f"[{now}] "))
        if sender == "YOU":
            result.append(("class:you", "Đại ca có việc cần nhờ"))
        elif sender == "GPT":
            result.append(("class:gpt", "GPT"))
        elif sender == "GEMINI":
            result.append(("class:gemini", "GEMINI"))
        else:
            result.append(("class:system", sender))
        result.append(("", f": {content}\n"))
    return result

kb = KeyBindings()
chat_box = TextArea(
    height=3,
    prompt="Đại ca: ",
    multiline=True,
    wrap_lines=True,
)

message_view = Window(
    content=FormattedTextControl(render_messages),
    wrap_lines=True,
)

status = Window(
    content=FormattedTextControl(
        lambda: [
            ("class:system",
             " CTRL+X: Thoát về Termux | /help: Trợ giúp ")
        ]
    ),
    height=1,
)

style = Style.from_dict({
    "you": "bold #00ffff",
    "gpt": "bold #00afff",
    "gemini": "bold #00ff00",
    "system": "bold #ffff00",
})

def send_message():
    value = chat_box.text.strip()
    if not value:
        return

    chat_box.text = ""
    add_message("YOU", value)

    if value.lower() == "/help":
        add_message(
            "SYSTEM",
            "Đây là giao diện thử độc lập, không gọi API."
        )
    elif value.lower() == "/exit":
        app.exit()
    else:
        add_message(
            "SYSTEM",
            "Tin nhắn đã hiển thị. Bản thử chưa gửi tới AI."
        )

    message_view.content.text = render_messages()

@kb.add("c-x")
def exit_room(event):
    event.app.exit()

@kb.add("enter")
def enter_message(event):
    send_message()

@kb.add("c-c")
def exit_ctrl_c(event):
    event.app.exit()

add_message("SYSTEM", "Chào mừng đến Kaitun Draco AI Room!")
add_message("SYSTEM", "Đây là bản kiểm tra giao diện.")
add_message("SYSTEM", "Nhấn CTRL+X để thoát về Termux.")

root = HSplit([
    Window(
        content=FormattedTextControl(
            lambda: [("class:gpt", f"  {TITLE}  ")]
        ),
        height=1,
    ),
    Window(height=1, char="─"),
    message_view,
    Window(height=1, char="─"),
    chat_box,
    status,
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

print("\nĐã thoát Kaitun Draco AI Room.")
