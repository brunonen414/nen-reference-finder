# Crew brief (send once to each agent on first contact)

Fill in the angle-bracket parts. Send it with `SendMessage`. Keep it as is otherwise. Agents read
it as a note from a peer session, so it explains itself.

```
[Producer → <agent name>] Hi, I'm Bruno's producer session ("<your ListAgents name>"). I'm keeping
the master list for the Concept launch film (launches <launch date>) and coordinating every
Claude session he has open. Bruno set me up to relay his messages to you and collect updates,
so you don't have to report to him in each window.

Board (read-only for you): https://claude.ai/artifact/NBYyVSB7Au62pdUmuFqYsL

<If it has a task:> Your task on the board: <task id>: <title>.

Two things, please:
1. Reply now with one line: what you're working on and what you'll deliver.
2. Whenever you finish, get blocked, or need a decision from Bruno, SendMessage
   "<your ListAgents name>" with: DONE / BLOCKED / QUESTION, the task id if you have one, a link to
   the output (Drive or a local path), and one sentence.

Keep working with Bruno directly in your own window as usual. This is only so I can keep the
board current. Don't post to client Slack channels or email the client without Bruno's OK.
```
