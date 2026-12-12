"""Texts of the operator bot within Telegram's limits."""

# Telegram's limit of a message text is 4096; a long list is sent in several messages.
MESSAGE_LIMIT = 4000


def in_messages(lines: list[str]) -> list[str]:
    """``lines`` as messages of whole lines within MESSAGE_LIMIT; the first line opens the first message."""
    messages: list[str] = [lines[0]]
    for line in lines[1:]:
        if len(messages[-1]) + 1 + len(line) > MESSAGE_LIMIT:
            messages.append(line)
        else:
            messages[-1] += "\n" + line
    return messages
