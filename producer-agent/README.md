# Producer agent (central manager for Bruno's Claude agents)

Two pieces:

- `nen-producer/`: a Claude skill. Install it once and any Claude Code session in the desktop
  app can become your producer. It sees every session running on your Mac, relays messages,
  tracks tasks and keeps the board current.
- `board/concept-launch-control.html`: the live board, published at
  https://claude.ai/artifact/NBYyVSB7Au62pdUmuFqYsL. Its data lives in the artifact's database,
  not in this file.

## Setup (once)
1. Upload `nen-producer.zip` at claude.ai → Settings → Capabilities → Skills → Upload skill.
2. In the Claude desktop app, open a new Code session in any folder and name it "Producer".
   Say: "You're my producer. Run the startup routine."
3. Keep your other agent sessions open. The producer finds them with ListAgents, briefs each one,
   and adds them to the board's Crew panel.

The producer has to run in the desktop app on your Mac. A cloud session can't see your local
sessions.
