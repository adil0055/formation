"""The practice jump: a scripted brain flies four jumpers in Formation's practice apps."""

# A customer reports a bug, and one request handles it everywhere at once: a reply in the inbox, an
# issue in the tracker, notes in docs and a heads-up in team chat. The practice apps work like Gmail,
# Linear, Notion and Slack, with made-up data, so nothing of the user's is touched. The DemoBrain
# reads this request line by line (llm/scripted.py).
DEMO_REQUEST = (
    "Reply to Sam Okafor in the practice inbox: Thanks Sam, we're on it. A fix ships Friday.\n"
    "File an issue in practice issues: Login fails on Safari (High). Reported by Acme Robotics on Tuesday: blank page after the password step.\n"
    "Write call notes in practice docs: Acme renewal call. Safari bug: fix ships Friday / Renewal quote due Monday / Next call 8 January\n"
    "Post in #support in practice chat: Acme's Safari sign-in bug is filed, fix ships Friday."
)

# The same four jobs in plain words, for a real model (formation demo --model ...).
MODEL_REQUEST = (
    "Four jobs at once, in Formation's practice apps (made-up data, safe to use). "
    "1) In the practice inbox, open Sam Okafor's email and reply: \"Thanks Sam, we're on it. A fix ships Friday.\" Send it. "
    "2) In practice issues, file \"Login fails on Safari\" with priority High and the description "
    "\"Reported by Acme Robotics on Tuesday: blank page after the password step.\" "
    "3) In practice docs, make a new page \"Acme renewal call\" with three lines: "
    "\"Safari bug: fix ships Friday\", \"Renewal quote due Monday\", \"Next call 8 January\". "
    "4) In practice chat, post in #support: \"Acme's Safari sign-in bug is filed, fix ships Friday.\""
)
