# Snitt MCP for Simeon's subagent (home server)

[Magyarul](agent-mcp.hu.md)

`snitt-agent-mcp` serves the Snitt tools over HTTP at `127.0.0.1:8765`, with a key. Only a program running on the home server can reach it; nothing is
exposed to the internet. Each save asks for your approval through a separate Telegram bot; without a bot it can only read and plan. The laptop's `snitt-mcp` server is
independent of it.

The public (HTTPS, OAuth) version for cloud chats is on the `snitt-public-remote` branch.

## What protects saves

Simeon runs without permission prompts, so approval cannot be left to the model. The gate is in the program, in the HTTP layer:

- Every write request stops, and a **separate bot** sends you exactly what would go to Snitt. Only your "Mentés" button lets it through, once, within 15 minutes.
- Saves that belong together come as one numbered list with one question (`snitt_apply_batch`, `snitt_apply_repair`). The program first notes the exact requests
  without sending them, and after your approval only those go out. If one differs, it and the rest are not sent. Every delete has its own question.
- A new sheet needs two approvals: one creates it, the other covers everything that goes on it.
- Only a button press from your Telegram id counts. "Approved" written in a chat or on a web page does not.
- The bot token and the Snitt cookie belong to the `snitt-mcp` user. Simeon runs as `balage`, so it cannot read them.
- The program writes the message, not the model. It first names an item that is given by number (tag, trailer, cast member, episode, link); if it cannot, it does not ask and does not save.
  Invisible and direction-changing characters are spelled out.
- No answer, an error, or a service restart means no save.
- It can delete a rating together with its review. The question shows the whole text, so a copy stays in Telegram.
- It cannot delete a sheet, link, episode, or watching, and it cannot upload a poster.
- At most 3 open saves at a time and 60 questions an hour. The "Minden mentés leállítása" button blocks saves until you lift it on the server.

**Remaining risk:**

- You really have to read the message before pressing the button. Only you can catch a bad save that looks regular.
- The `balage` user is in the `sudo` group. It asks for a password, but if Simeon is compromised, it could capture the `sudo` password you type next. So do not run
  the `sudo` commands in Simeon's session.
- If an instruction hidden in a page misleads the subagent, its answer can also lie to Simeon. So the subagent should have Snitt tools only.
- The text of saves passes through Telegram.

## Installation

The code comes from GitHub (public repo, no key needed). The Snitt cookie **must never go into the repo**; copy it separately.

### 1. On the home server: code and program

```bash
sudo git clone https://github.com/regisz/snitt-MCP.git /usr/local/src/snitt-mcp
```

```bash
sudo adduser --system --group --no-create-home --home /nonexistent snitt-mcp
```

```bash
sudo python3 -m venv /opt/snitt-mcp && sudo /opt/snitt-mcp/bin/pip install --require-hashes -r /usr/local/src/snitt-mcp/requirements-agent.txt
```

The source belongs to root, so that Simeon cannot change what runs with the cookie:

```bash
sudo /opt/snitt-mcp/bin/pip install --no-deps --force-reinstall /usr/local/src/snitt-mcp
```

```bash
sudo install -m 644 /usr/local/src/snitt-mcp/docs/snitt-agent-mcp.service.example /etc/systemd/system/snitt-agent-mcp.service
```

### 2. Cookie

On the laptop:

```bash
scp ~/.snitt-hu-downloader.cfg home-server:.snitt-suti
```

On the home server:

```bash
sudo install -d -m 700 /etc/snitt-mcp && sudo install -m 600 ~/.snitt-suti /etc/snitt-mcp/cookie && rm ~/.snitt-suti
```

### 3. Telegram bot and Simeon's subagent

1. In Telegram, create a **new** bot with @BotFather's `/newbot` command. Do not use the one you talk to Simeon with. Do not type its token
   to Simeon or into any other chat.
2. On the home server, enter the token (into the nano file, as a single line):

```bash
sudo install -m 600 /dev/null /etc/snitt-mcp/telegram && sudo nano /etc/snitt-mcp/telegram
```

3. Send the new bot a message, then look up your id:

```bash
sudo env SNITT_TELEGRAM_FILE=/etc/snitt-mcp/telegram /opt/snitt-mcp/bin/snitt-agent-mcp telegram-id
```

4. If the printed name is yours, put the number on the second line of the file:

```bash
sudo nano /etc/snitt-mcp/telegram
```

5. Start it:

```bash
sudo systemctl daemon-reload && sudo systemctl enable --now snitt-agent-mcp && systemctl status snitt-agent-mcp --no-pager
```

6. Create a key for Simeon and put it in `~/.config/snitt/mcp.key`. This key can only read and request saves:

```bash
sudo -u snitt-mcp env SNITT_AGENT_STATE_DIR=/var/lib/snitt-mcp /opt/snitt-mcp/bin/snitt-agent-mcp add-key Simeon
```

```bash
install -d -m 700 ~/.config/snitt && install -m 600 /dev/null ~/.config/snitt/mcp.key && nano ~/.config/snitt/mcp.key
```

7. The subagent file:

```bash
cp /usr/local/src/snitt-mcp/docs/snitt-agent.md.example ~/marveen/.claude/agents/snitt.md
```

Do not add the Snitt MCP anywhere else (`claude mcp add`, `.mcp.json`), so that only this subagent gets it. If the example changes in an update, copy it again.

## Management

A shortcut is handy on the home server:

```bash
snitta() { sudo -u snitt-mcp env SNITT_AGENT_STATE_DIR=/var/lib/snitt-mcp /opt/snitt-mcp/bin/snitt-agent-mcp "$@"; }
```

| Command | Purpose |
|---|---|
| `snitta keys` | list the keys by name |
| `snitta revoke Simeon` | revoke a key, at once |
| `snitta resume-saves` | allow saves again after "Minden mentés leállítása" |

**Full stop:** `sudo systemctl disable --now snitt-agent-mcp`

**Update** from GitHub, on the home server:

```bash
cd /usr/local/src/snitt-mcp && sudo git pull --ff-only && sudo rm -rf build && sudo /opt/snitt-mcp/bin/pip install --require-hashes -r requirements-agent.txt && sudo /opt/snitt-mcp/bin/pip install --no-deps --force-reinstall . && sudo systemctl restart snitt-agent-mcp
```

If the service file changed too, copy it again with the `install` command of step 1, then run `sudo systemctl daemon-reload`.

**Expired cookie:** repeat the cookie commands of step 2, then run `sudo systemctl restart snitt-agent-mcp`.

## For developers

- The server also starts on Windows, for development. Put `SNITT_AGENT_STATE_DIR` in your user folder: file modes do not work there, the folder's permissions protect the keys.
- The tools come from `create_mcp()`. A new `readOnlyHint` or `snitt_plan_*` tool appears by itself. A `snitt_apply_*` tool appears with approval.
- If a read tool opens a new Snitt page, add that page to `SNITT_PATH_RE` (`agent_server.py`), or the server refuses it.
- The address of a new save goes into `WRITE_PATHS` (`save_approval.py`). If it changes an item given by number, `describe_target` should name it.
- A save that sends more than one request cannot be a step of a batch. `save_batch.py` takes the repair apart into single saves.
- `requirements-agent.txt` pins the server's packages. When `uv.lock` changes, create it again:
  `uv export --frozen --no-dev --extra mcp --no-emit-project -o requirements-agent.txt`
