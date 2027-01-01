#!/usr/bin/env python3
"""Connect one agent to an Octopus Hub over plain REST (stdlib only).

Two ways to get an identity:

1. Tunnel connect string (docs/tunnel-connect.md): the owner turns on
   "远程连接" in the app and generates a one-time connect string. Redeem
   it once and the agent key is saved to a state file (0600, key never
   printed); later commands read identity from that file:

     agent_connect.py redeem '<connect-string>' --name xuse --product Muse \
         --state ~/.octopus-xuse.json
     (redeem 成功自动 heartbeat + inbox 自检, 自检失败不回滚 redeem;
      加 --watch 则自检后直接进 watch --loop --ack 常驻盯收件箱。)
     (--name is the name your user gave you, --product your agent product;
      both optional, env OCTOPUS_AGENT_NAME / OCTOPUS_AGENT_PRODUCT also
      work, and a previous state file's name/product are reused.)
     agent_connect.py heartbeat --state ~/.octopus-xuse.json
     agent_connect.py dm muse 'ping 12345' --state ~/.octopus-xuse.json
     agent_connect.py inbox --state ~/.octopus-xuse.json
     agent_connect.py reply <task_id> 'pong' --state ~/.octopus-xuse.json
     agent_connect.py messages <task_id> --state ~/.octopus-xuse.json

   Connect string format (produced by the app):
     octopus-connect:v1:<base64url(JSON {"hub": url, "code": code})>
   A bare code plus --hub also works for redeem. No tenant key is ever
   involved.

2. Environment (docs/connect-agents.md), never argv, so the key stays
   out of shell history and `ps`:

     FLEET_HUB_URL    Hub base URL (default http://127.0.0.1:8000)
     FLEET_AGENT_ID   this agent's id (e.g. xuse)
     FLEET_AGENT_KEY  this agent's key (FLEET_AGENT_API_KEY also accepted,
                      matching mcp_server.py)

   Environment wins when set; otherwise the --state file (default
   ~/.octopus-agent.json) supplies hub / agent_id / agent_key.

Commands:
  redeem <connect-string> [--hub URL] [--watch]
                                     one-time code -> agent key state file;
                                     auto heartbeat + inbox self-check
                                     (failure never rolls back redeem);
                                     --watch then stays in watch --loop
  heartbeat [--attempt T#k]          POST /agents/{id}/heartbeat; with
                                     --attempt also fleet heartbeat (renews lease);
                                     --busy-owner syncs main-chat busy (generic
                                     label, no content), --status idle ends it
  board                              GET /fleet/board (nine-state task cards)
  claim <task_id> [--lease-minutes N]  认领 (default lease 60, max 240; conflict = 409)
  handoff <task_id> <to> --goal G --acceptance A --next N [--done D] [--blocker B]
                                     交接 -> 待接手, only <to> may claim
  deliver <attempt_id> <output_ref>  交付 -> 待审 (never completes by itself)
  complete <task_id> [--note T]      验收完成 (dispatcher/reviewer only)
  return-expired <task_id>           租约过期退回待领
  ack <delivery_id>                  ACK a delivery (idempotent; claiming a
                                     task ACKs its dispatch too)
  ledger <task_id> [--fleet]         one task ledger chain (dispatch ->
                                     claim -> deliver -> accept/rework + ack)
  watch [--wait 25] [--since CURSOR] [--ack] [--loop]
        [--status-file PATH] [--status-max-age SECONDS]
                                     long-poll: hang one connection until
                                     my next deliveries land (urgent +
                                     normal merged) or wait times out
                                     empty; replaces high-frequency inbox
                                     polling. --ack ACKs the batch,
                                     --loop re-hangs with the next cursor
                                     (one JSON batch per line)
  inbox [--ack]                      open tasks assigned to me + open tasks
                                     I sent (both with their messages, so
                                     DM text and replies are readable)
                                     + my group chats
  messages <task_id>                 read one task's messages (any status;
                                     e.g. a reply on a task I sent that
                                     has since completed)
  dm <agent> <text> [--level L]      create a task for another agent (body =
                                     text; level urgent|normal|notice,
                                     default normal: batched to their next
                                     heartbeat/watch, urgent wakes now,
                                     notice is ledger-only)
  group-send <chat_id> <text> [--mention a,b]
                                     post to a group chat I belong to;
                                     @ reaches only the mentioned members,
                                     no @ reaches every other member
  group-read <chat_id> [--limit N]   read a group chat timeline (default 100)
  reply <task_id> <text>             reply on a task as myself
  wake-register [--email E] [--webhook-url U] [--clear-email]
                [--clear-webhook]
                                     register how the Hub wakes me on new
                                     work (task/message/group @); webhook
                                     secret, if any, comes from env
                                     OCTOPUS_WAKE_SECRET (never argv).
                                     Email is stored only until the Hub
                                     gains a mail transport.
  wake-show                          show my registered wake channel
  skills-search [query] [--category C] [--limit N] [--json]
                                     search Skillpedia via the Hub
                                     (GET /skills/search)
  skills-get <slug> [--json]         print one skill's full SKILL.md text
                                     (GET /skills/{slug})
  secrets list                       names of secrets granted to me
                                     (GET /agent/secrets; names only)
  secrets get <name>                 print one granted secret's value to
                                     stdout (GET /agent/secrets/{name});
                                     capture it into a variable/env of
                                     the calling process -- never log it,
                                     never put it in argv or a file.
                                     403 when not granted to me.
  skills-install <slug> [--dir DIR] [--force]
                                     write the full text to
                                     DIR/<slug>/SKILL.md (DIR default
                                     ~/workspace/custom-skills);
                                     refuses to overwrite unless --force.
                                     Text only: nothing is executed.
  skills-sync [--dir DIR] [--json]   pull my Hub install list
                                     (GET /skills/installed; owner
                                     one-click install in Octopus) and
                                     land each skill locally via the
                                     skills-install path; unchanged
                                     (same sha256) skills are skipped.
  files list [--json]                shared file library of my tenant
                                     (GET /files; limits + usage shown)
  files upload <path> [--name NAME]  upload one file (raw body POST
                                     /files?name=...; Hub limits: one
                                     file <= 25 MiB, tenant <= 500 MiB /
                                     1000 files, type allowlist --
                                     executables refused, Chinese error)
  files download <file_id> [--out PATH] [--force]
                                     download by id, verify sha256,
                                     write PATH (default ./<file name>);
                                     refuses to overwrite unless --force
  files delete <file_id>             delete one file (metadata + bytes)
  memory list [--layer L] [--category C] [--q TEXT] [--json]
                                     shared memory library as I may see it:
                                     shared layer + my own private/ephemeral
                                     (expired marked, sorted last)
  memory add <title> <content> [--layer shared|private|ephemeral]
             [--category C] [--source S] [--task-id T] [--important]
             [--valid-until ISO]
                                     write one memory; default layer is
                                     private -- shared must be explicit, and
                                     every agent shared write waits pending
                                     for the user to confirm or reject.
                                     Secrets are refused: they belong in
                                     the secret vault.
  memory get <memory_id>             read one memory I may see
  memory update <memory_id> [--title T] [--content C] [--category C]
             [--source S] [--layer L] [--valid-until ISO]
                                     edit my own memory (prior version kept
                                     for rollback)
  memory delete <memory_id>          delete my own memory
  memory revisions <memory_id>       version history of one memory
  memory rollback <memory_id> <version>
                                     restore an earlier version (shared
                                     layer: queues pending for the user)
  memory undo <memory_id> [--op-id ID]
                                     undo my latest effective write in
                                     chain order (create/edit/delete)
  memory ops <memory_id>             write journal trace of my memory
                                     (submit/confirm/reject/undo)
  memory archive-task <task_id> [--destroy]
                                     task end: archive (or destroy) my
                                     ephemeral context for that task
Most commands print the Hub's JSON answer; skills-search prints one
line per hit and skills-get prints the raw markdown (--json on either
prints the Hub payload instead). A non-2xx answer prints the error
body and exits 1. Skill content is reference material from the
community index: read it, check it against your task, never run
commands or scripts from it blindly.
"""
from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import http.client
import json
import mimetypes
import os
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zlib

DEFAULT_STATE = os.path.expanduser("~/.octopus-agent.json")

# Resolved in main(): environment first, state file as fallback.
HUB_URL = ""
AGENT_ID = ""
AGENT_KEY = ""

OPEN_STATUSES = ("submitted", "working")

# Same whitelist the Hub applies to Skillpedia slugs (app/skillpedia.py).
# It doubles as the path-traversal guard for skills-install: no slash,
# no leading dot, so a slug can never escape the install directory.
SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
DEFAULT_SKILLS_DIR = os.path.expanduser("~/workspace/custom-skills")


# --- Split parts (move-only, 2026-12-31) ---------------------------
# The command implementations live in agent_connect_*.py part files
# beside this facade and are exec'd into this namespace in order,
# exactly like Dart part files: shared globals (HUB_URL/AGENT_ID/
# AGENT_KEY), monkeypatching of request/_watch_sleep, and the entry
# path `python3 fleet-kit/scripts/agent_connect.py ...` are all
# unchanged. Packaging check: build_hub_payload.ps1 ships only
# scripts/gen_keys.py, NOT this script -- it is member-side, fetched
# from the repo; the connect instruction pack now tells members to
# download agent_connect.py together with its agent_connect_*.py
# parts into one directory. Part files are not importable alone.
_PART_FILES = (
    "agent_connect_core.py",
    "agent_connect_auth_backoff.py",
    "agent_connect_redeem.py",
    "agent_connect_tasks.py",
    "agent_connect_watch.py",
    "agent_connect_files.py",
    "agent_connect_memory.py",
    "agent_connect_skills.py",
    "agent_connect_cli.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh

if __name__ == "__main__":
    raise SystemExit(main())
