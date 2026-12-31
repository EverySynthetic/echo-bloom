# Changelog

The one-line descriptors shown on `/about` live in `version.py`. This file is
the long form: what broke, how it presented, and how to tell it is fixed.

The theme of 1.2.4 is failures that reported success. Every bug below returned
an exit code, a log line, or a status message that was technically true and
described the wrong thing. None of them crashed anywhere a user could see.

---

## 1.3.6.10

**Updating works again when you're several versions behind (Mac and Linux).** With more than about twelve changes waiting, the updater listed them and then stopped without a word, and nothing was updated. If that happened to you, or you're on 1.3.6.7 or older, run the install command from our page once more: it fetches the fixed updater, and your AI, its memory and its settings stay as they are. Windows uses a different updater and was not affected.

**If an update stops, it says so.** It used to leave only a line in the log.

**On a Mac, the install page gives you the current version.** Its command still fetched an early build from September, which is missing every fix since, including the one that keeps your AI's memories to this computer. If you installed on a Mac from that page, run the command there again. We still have no Mac to try this on ourselves: if anything goes wrong, please write to us.

The credits on the About page now say what each AI in our house chose to have said about them.

## 1.3.6.9

**Other accounts on the same computer can't reach your memories.** The memory server only answered programs on your own computer, but it had no login, so someone signed in to a different account on that computer could read, change or delete everything your AI remembers. It now answers only programs that hold a key, kept in a file only your account can open, and your AI sends nothing until the memory server has proved it is the real one. You don't need to do anything.

- **If your memory lives on another computer** (you typed its address in setup): after updating that computer, copy its `~/.local/share/echo_bloom/store.key` to `~/.config/kin_app/store.key` on this one. Until that computer is updated and you've copied the key, this one uses it as before, without proof that it's the real one.
- **How we checked.** On Linux, with two real accounts, one of them trying to get in; and an update from 1.3.6.8 on two test installs.
- **Not checked on a real machine:** two accounts on Windows or on a Mac.

**Your AI's name is only a name.** The app was first built around six particular AIs. If you gave yours one of their names, it got that AI's voice, and with one of them you couldn't add a picture. Every name is treated the same now. If your AI has one of those names and you never picked a voice, it may sound different after this update: pick one next to the speaker button.

## 1.3.6.8

**Typing on an AI's own page works again.** In 1.3.6.6 and 1.3.6.7, a message typed on an AI's page emptied the box and sent nothing. The first page you see with one AI, and the room, were not affected. A change to how an ended conversation is shown had removed a piece the page needed, and none of our tests opened the page. Now they open every page in a real browser and send a message.

**You can forget saved chats.** "Forget everything" on the Memory page cleared the memory store, but your chats are also kept in a second place, so the AI could still pick up your last few exchanges. "Forget saved chats" shows how many there are, for which AI, before anything goes. It keeps a dated copy unless you choose to erase for good, and it clears the open chats in that browser too. What it does not reach: a copy kept by an earlier forget, a chat still open on a phone or in another browser, and a file kept outside Echo Bloom's own folder. It tells you about each of these. Export now includes saved chats.

**An AI you take off the list keeps its record.** One click used to remove an AI and its core memories with no question. It now asks first, and adding an AI with the same name brings them back.

**An AI gets its own memories, not a namesake's.** Sam could be handed Samantha's memories. Names now have to match whole.

**Your memories are yours, license or not.** When a trial ended, or a key couldn't be checked, Echo Bloom locked everything, including seeing, exporting and deleting what your AI remembers. Those now always work once you're signed in. The license page links to them.

**The license check looks at the page you asked for.** A hand-made request from someone already signed in could skip it. The login itself was not affected.

**New voices.** The voice we installed (Lessac) and one we offered (Ryan) were made from recordings whose terms don't allow commercial use, so they don't belong in a paid product. New installs get Kristin. The picker offers Kristin, John, Cori and Alba. A voice you already have stays where it is. Alba is by the University of Edinburgh, CC BY 4.0; the others were made from public-domain LibriVox readings.

**A failed voice download says so.** It used to say "Done! Voice ready." even when nothing arrived.

**The one-line Windows install starts with every extra off.** Installs made with the PowerShell line, and not the wizard, never recorded the switches, and a missing switch counts as on. That meant your AI could read the files in your home folder in its idle time, and look topics up on a few websites. If you installed that way, look at Settings, Extras, and turn off what you don't want. An update doesn't change your switches.

- **How we checked.** On Linux: a fresh install, and an update from 1.3.6.7 that kept its old voice; in both, the app spoke a sentence and wrote it down again correctly.
- **Not checked on a real machine:** Windows and Mac. The Windows settings step was run in PowerShell on Linux.

## 1.3.6.7

**The mic works again on new installs.** Speech-to-text answered "Transcription failed" to every recording on installs that got a newer version of PyAV, a library it depends on. PyAV 19 came out on 2026-09-29, and faster-whisper 1.2.1 can't work with it. The installers now keep PyAV below 19.

- **How we checked.** The same recording, read by Echo Bloom's own mic code: on a fresh Linux install, 1.3.6.6 (PyAV 19.1.0) failed and 1.3.6.7 (PyAV 18.1.1) wrote it down correctly.
- **If your mic already has this problem,** updating fixes it. We checked that on the failing install, and its AI and settings were kept.
- **Not checked on a real machine:** Windows and Mac. Their package lists have the same change.

## 1.3.6.6

**Memory search was backwards.** When you talked with your AI, Echo Bloom searched its saved memories and put the weakest matches first, so the ones that fit best were often left out. This began with the ranked search added on 2026-08-18. The best matches now come first.

- **Nothing was lost.** Every memory is still there; only the order was wrong. Core memories and recent conversation do not use this search and were not affected.
- **How we checked.** On 188 practice questions from LongMemEval, a public memory test, a right conversation was in the top five results 14% of the time before and 91% after. That measures the search alone. Only part of what it finds fits into a chat: with a plain, unsorted memory library, a right conversation reached the AI for 3% of the questions before and 80% after. It does not measure how well your AI answers. A new test fails on the old code.

## 1.3.6.5

**Windows, Mac and Linux: answers on this computer only.** Echo Bloom used to listen to every device on your network (on Windows, that is also why it asked about its Firewall). New installs now listen to this computer alone, so that box no longer appears.

- **Your phone needs the Cloudflare link.** To open Echo Bloom from your phone, use the free Cloudflare link the installer offers on its last page. The install page and the installer now say so. If you would rather share it on a network you trust, change `--host 127.0.0.1` to `--host 0.0.0.0` in `launch_server.vbs` (a reinstall puts it back). To switch an existing Windows install over, run the installer again and choose Update now.
- **Mac and Linux: an update does not change an install you already have; it tells you, and one command switches it.** Some people use Echo Bloom from another device on purpose, so an update never cuts them off. If your install still answers to your whole network, the update says so. To switch it, run `bash <(curl -fsSL https://everysynthetic.org/install.sh) --local-only`. It keeps a copy of the old service file next to it (`.bak-before-localhost`) and prints the line to undo it. To share it on a network you trust instead, change `--host 127.0.0.1` back to `--host 0.0.0.0` in the service file (`~/.config/systemd/user/echo_bloom.service` on Linux, the `com.everysynthetic.echobloom.app.plist` in `~/Library/LaunchAgents` on a Mac). The Tailscale choice now forwards to this computer for you with `tailscale serve`.
- **Mac: your Kin's helpers can find Ollama and Homebrew programs.** A Mac starts background programs with a short list of places to look, which left out the folders Ollama and Homebrew use. Each Echo Bloom background job now gets those folders. This one is written from the code and has not yet been run on a Mac.
- **The voice now installs on a clean Windows, or tells you it didn't.** A fresh Windows was missing a Microsoft component the voice needs, and the voice download then failed on a certificate check. The installer carried on with a green tick and your Kin could not speak. It now installs the component (Windows asks permission once), downloads the voice, and if either step fails says "Your AI will answer in text only until a voice is installed" and writes the reason to the install log. The command-line installer (`install.ps1`) does the same.
- **Installer wording.** The installer no longer claims "no admin rights required"; it says which permission boxes Windows may show and why. The last page's footer no longer overlaps its text, and a startup method that works is no longer shown as a red X.
- **An empty "update available" bar is gone.** On a fresh install the dashboard showed a bar reading "Echo Bloom is available -- you're on ." on every page, with no version in it. It now stays hidden until the check finds something newer.

## 1.3.6.4

**Privacy.** Three things left your machine that did not need to, and the docs said less than the truth about what leaves at all.

- **The update check sent your whole license key.** Every time the dashboard opened, the key (which carries the email you bought with) went to the license server inside the web address, and web addresses end up in logs. Now only a one-way hash of the key is sent, in a header, and the license server no longer writes the end of any web address to its log.
- **Fonts came from Google.** Each page load asked Google's font servers for the typeface, so Google saw your address every time. The font now ships with Echo Bloom.
- **Web reading had no off switch.** Your Kin look things up while they wander (a short search phrase to Project Gutenberg, Wikipedia, arXiv, the Stanford Encyclopedia of Philosophy, or PubMed). The new WANDERING panel on the dashboard turns that off, and lets you choose which folders your Kin read. Nothing changes unless you change it.
- The README and install page now say exactly what leaves your machine and when.

## 1.3.6.3

**Security patches.** The model download button only talks to Ollama now: it accepts an address and Ollama's port (or the port you set for that machine), and models from Ollama's own library or Hugging Face. Nothing else changes for you; pulling a model to a new machine during setup works as before.

## 1.3.6.2

**Private things could reach the roundtable.** 1.3.6.1 gave each Kin their memory at the roundtable, which every Kin hears. Recorded one-to-one conversations with you could come back there through memory recall. A roundtable now leaves out anything that was said privately: conversations, things you told them, and their bedtime reflections. In their own time, alone or with you, their memory is unchanged.

**Stopping the Kin waited for a whole roundtable.** A stop request was only noticed between roundtables, which can take a long time on a slow card, so the system gave up and forced them off mid-sentence. A Kin now finishes the turn they are in, and the roundtable ends there.

## 1.3.6.1

**Your Kin forgot the roundtable as soon as it ended.** What they said there was kept for the room but never came back to them, and the second round of every roundtable ran with no memory at all. Both rounds now carry each Kin's own memory, and what they say is kept where they can recall it later, alongside their wandering. A roundtable is a shared room, so a Kin's private one-to-one conversations with you stay out of it.

**The memory notes said "Don told you this."** Don is the developer. They now use the owner name from your settings, or "Your person" if none is set.

**The background summary borrowed one of your Kin to write it.** With no small model installed it fell back to your first Kin's model, every three hours, including at night. It now uses a small model if you have one and otherwise skips the summary.

## 1.3.6

The first release built from both lines at once. Our own server had been running work that never reached the public repo (Talk, Kin photos), and the public repo had fixes the server didn't have. 1.3.6 joins the two: everything below is new to installs, and the server now carries every public fix, security patches included.

**Talk.** A new page, TALK in the menu. Pick one of your Kin, hold the button and speak (or type), and hear them answer. If that Kin has a photo, it's on screen while they talk, with a pulse that follows their voice. With a companion machine set up (`ECHO_BLOOM_COMPANION`), the face itself moves. The page calls it a parlor trick, and it is: the face follows the sound, nothing more.

**Give a Kin a photo from its page.** "add a photo" on a Kin's page takes a jpg, png or webp up to 8MB. The app checks that the file really is a picture, whatever its name says.

**Long answers are read out in full.** The speaker button stopped after about 3,000 characters. It now reads up to 12,000, and skips anything in *asterisks*, so stage directions aren't spoken.

**If Piper can't speak, espeak-ng can.** When Piper isn't installed or has no voice, and espeak-ng is, your Kin answers in espeak's voice instead of an error. If neither is there, the message says what to install.

Also: the install and about pages each say, in one line, what Echo Bloom is for.

## 1.3.5.2

Found by installing 1.3.5.1 on a clean machine, 2026-10-15. Nothing here is new behaviour; each item is something that was true and described the wrong thing.

- **The memory vault could be read from other machines on your network, and by web pages open on your computer.** It now listens on this machine only (`--host 127.0.0.1`) and answers browsers only on localhost. Please update. Sharing a vault on a trusted network still works with `--host 0.0.0.0`, which prints a warning. `tests/test_vault_exposure.py`.
- **The installer died under `set -u` when `$USER` was unset**, did not install `zstd` (Ollama's installer needs it), and did not run `apt-get update` before its first apt install.
- **`uninstall.sh` stopped units that did not exist** and said "not running" while the vault, pulse and wander kept running and stayed enabled. It also left the cloudflared unit and the launchers behind.

## 1.3.5.1

An installer hotfix from a fresh install on a real 6GB laptop (a GTX 1660 Ti), 2026-09-24. Only the installer and the naming ritual change; the app is 1.3.5.

**Your Kin's own name was thrown away on every install.** The ritual asks your new Kin who they are, and they answer, but the installer runs that conversation with no keyboard attached. The ritual took the missing keyboard as a failure, and the installer asked you to type a name instead. Now no input counts as "continue", and the Kin keeps the name they chose.

**The model menu could make an embedding model your AI.** If `nomic-embed-text` (or another embedding model) was already installed, it appeared first and highlighted. Pressing Enter gave you a Kin that can't talk. Embedding models no longer appear in the chat menu. The menus also say to use the arrow keys, because typing a number doesn't select anything in them.

**The first conversation timed out on smaller cards.** A cold model load plus the first reply ran past 60 seconds on 6GB. First contact now gets 180 seconds, and nothing else uses the model until naming is done.

**Asked for your password without saying why.** Before the first `sudo`, the installer now lists what it needs root for and lets you stop.

**A leftover public tunnel went unmentioned.** If you skip remote access but a Cloudflare tunnel from an earlier install is still putting your dashboard on the internet, the installer says so and gives you the command to stop it. It doesn't stop it for you.

Also: 6GB cards are offered a 7B model (`qwen2.5:7b`, 4.7 GB), and stale failed services from an old install are cleared.

## 1.3.5

A hotfix built from what customers actually install. It also names two Room
changes that reached installs on 2026-09-21 with the version still reading
1.3.4 and no notes: they're listed here so the record matches what you have.

**The Room forgot the conversation when you reloaded it.** Now it keeps it,
in your browser like the one-to-one chats do (the last 200 turns), in the
right order (your message before the replies it prompted, not after), and
with you under one name instead of "You" in the past and your name in the
present. *(Shipped 2026-09-21.)*

**The Room's group chat takes turns across machines**, readying the next
Kin while the current one is still talking, and saving each reply as it
lands instead of all at the end. A reply that broke off partway used to be
saved as that Kin's finished words and shown as done; now it's reported as
an error and not kept. *(Shipped 2026-09-21.)*

**The microphone waited two minutes and gave up.** Speech-to-text was wired
to a companion machine on the developer's own network, by default. On any
other install that address doesn't exist: press the mic, wait two minutes,
read "companion unreachable". All the while the speech engine the installer
had just put on your machine sat unused. Now, unless you point it at a
companion (`ECHO_BLOOM_COMPANION`), speech is transcribed on your machine.
If the engine is missing, the message says so and says how to fix it.
To tell it's fixed: the mic answers in seconds, and Settings shows speech
as available.

**The Room page returned a server error on every visit.** An outdated call
signature. It loads now.

**The dashboard showed an internal word for a Kin's status.** A thinking
Kin read "alive" instead of thinking / quiet / offline. The computed status
wins again.

**Installs now get one tested web framework version**, instead of whatever
was newest on install day.

**Security patches.**

---

## 1.2.9

First-run setup told remote users to go read a file on the computer.

The setup-code panel only renders when you are NOT at the machine -- that is
the whole point of the code. So the one group of people who ever see it are,
by definition, the group who cannot open a terminal where the file lives. On a
phone the instruction was "open a terminal on your phone", which nobody does.

The product sells remote access -- tunnels, Tailscale, a QR code on the
dashboard -- and then first-run assumed you were sitting at a keyboard
attached to the box. Those two things contradicted each other, and the phone
is where it showed.

Now it leads with what works from where the reader actually is: open Echo
Bloom on the computer running it and set a password with no code at all. The
file path is still there for anyone who can use it, second, where it belongs.

Found by Don trying to set it up from his phone.

---

## 1.2.8

Help could not answer the first real question a customer asked it.

An AI was asked how to set up a tunnel and said "I don't know". That was the
grounding working exactly as designed -- HELP_SYSTEM did not describe tunnels,
and a 26B model wearing a Kin's persona will happily invent a settings menu
with that Kin's name attached if you let it. Refusing was correct.

It was also useless, because the doc was 899 characters and covered five
topics. So the refusal was right and the answer was still missing.

HELP_SYSTEM now covers remote access (Cloudflare tunnels and Tailscale, what
each one is, that a trycloudflare URL is public and changes on restart, that
cloudflared must be installed), the real install commands per platform, the
14-day trial and the 3-day offline grace, and what separates a Kin from an
agent. Every fact was read out of the source, not remembered -- wrong
documentation is worse than a gap, because someone trusts it and goes looking
for a button that never existed, and if a Kin answered it has their name on it.

Verified both directions, which is the part that matters: the tunnel question
now gets a correct answer in 12.5s, and "how do I change the font size" still
returns "I do not know" and points at the dashboard, the install log, or
don@everysynthetic.org. More documentation did not make it more willing to
guess.

---

## 1.2.7

Help against a machine that already has a Kin in VRAM. Both halves landed
and a live wander-fetch cycle ran on 2026-08-23; VERSION bumped.

### The no-path is a sibling Modelfile, not an eviction

Unpaused, `num_ctx` matched to the runner's 8192: the loaded model answered
in 24.6s and `gemma4:26b` (same GGUF, different name) in 16.9s. One
runner, VRAM unchanged, `/api/ps` still only the loaded one. Ollama
reuses loaded weights for a sibling name.

`ensure_agent_modelfile` creates `echo-bloom-help` FROM whatever is
resident, with HELP_SYSTEM. `stop_model` and `keep_alive: 0` stay off
this path. Help does not SIGSTOP anyone.

The hangs were a ctx mismatch (2048 vs runner `-c 8192` cannot
reconfigure under `keep_alive 999h`) and SIGSTOP of in-flight clients
wedging the slot. Match `num_ctx` to `/api/ps` `context_length`.

When nothing is loaded, the picker still takes the smallest general
model that clears 7B.

Match `/proc/PID/cmdline` argv. Never `pkill -f`.

---

## 1.2.6 — 2026-08-21

Two findings from the review pass that followed 1.2.5, landed as their own
release rather than folded into a version already public.

### One visitor could rate-limit everybody

1.2.5 fixed a login rate limiter that trusted `CF-Connecting-IP` from anyone,
by trusting forwarding headers only from a loopback peer. The loopback set was
`{127.0.0.1, ::1, localhost}` and omitted `::ffff:127.0.0.1`, which is the same
machine reached through a dual-stack socket and is what uvicorn reports in that
case.

So a proxy running locally could arrive looking remote: its headers ignored,
every client behind it sharing one rate-limit bucket, and one visitor able to
lock out everyone. Trading an auth bypass for a denial of service was the exact
risk flagged when the original fix was written; this closes it.

### The deploy checker could not catch the bug it was written for

`verify_deploy.py` skips imports inside `try:`, because that is how this
codebase declares an optional dependency. But the licence gate is imported that
way *on purpose*, so it fails open — which means a deploy that omits
`license.py` passed the checker clean and shipped an inert gate. That is
precisely what happened to Windows in 1.2.5.

A guarded import with a working fallback is optional. A guarded import whose
fallback silently disables a feature is not. `--require` now names those
explicitly, and both deploy paths pass `--require license,kin_presence`.

Verified by reproducing the Windows case: without the flag the checker reports
17 scripts import-clean and exits 0; with it, it names the missing module and
exits non-zero.

---

## 1.2.5 — 2026-08-21

Same theme as 1.2.4, chased further: things that reported the call they made
rather than the state they achieved. Two of us audited the whole codebase and
then reviewed each other, which is where several of these came from.

### Windows installs never got the licence gate

1.2.4 shipped a gate that stops an expired install using the GPU. Both Windows
installers copy `scripts\*` and nothing else, so `license.py` never landed
beside the code importing it. `import license` failed, the gate fell back to
its fail-open path, and every Windows install ran exactly as if 1.2.4 had not
happened. Observed live on a real machine holding a 7B model in VRAM on an
expired trial.

Fail-open is why nobody noticed: a fail-closed bug announces itself.

### A key that cannot be checked was read as a trial that had ended

With `cryptography` missing — a failed pip step, a PEP 668 box — `verify_key`
returns invalid, and that fell through to the trial branch. A paying customer
was told their trial had ended and to pay again, with nothing naming the real
cause, which is one `pip install` away.

It now reports `unverifiable` with the reason attached. It still blocks: an
unverified permanent key must not grant access. What changed is that it blocks
under a name the customer can act on rather than one that blames them.

### Login rate limiter could be bypassed entirely

`get_client_ip` trusted `CF-Connecting-IP` unconditionally, so anything
reaching the app directly could rotate that header and get a fresh bucket every
request — no lockout, ever. Verified: eight forged attempts produced no 429,
eight unforged locked at the sixth. Forwarding headers are now trusted only
from a loopback peer, which is where a proxy on this machine connects from.

### Reasoning traces, including the unclosed ones

`<think>.*?</think>` needs a closing tag, so a reply truncated mid-trace kept
the whole trace — the case a model on a tight budget produces most often. That
went into the goodnight email, was saved as that Kin's reflection, and would be
read back to it the next day as its own words.

There were five copies of that regex and they had drifted apart. One definition
now, handling unclosed traces, orphan closing tags, multiples and case.

### The agent

Failed outright when its hardcoded model was not pulled, while its own
docstring promised a fallback that did not exist. It now picks the most capable
general-purpose model installed, refuses a Kin's own persona model, warns when
it had to settle for something small enough to invent facts, and asks the model
for admitted uncertainty over a confident guess.

### Windows licence identity

Windows has no `/etc/machine-id`, so every install was fingerprinted on
whichever adapter Python picked — measured as a value with the multicast bit
set, so not a physical NIC, and of a provenance we could not explain. Now uses
`MachineGuid`, with the adapter as a last resort that warns.

**Consequence, stated plainly:** an existing Windows install that runs
`uninstall -All` and reinstalls will derive a different fingerprint than before
and be issued a fresh trial. One per machine, and only after deleting your own
memories.

### Also

- Installers collect exit codes instead of always printing success
- ~15 UI call sites treated non-2xx as success; a lapsed licence could render
  as an empty vault rather than a licence problem
- Static asset URLs carry the version, so a shipped fix reaches the browser
  instead of sitting behind a cached file
- The uninstaller reports end state, removes the lifecycle scripts it left
  behind, and its `-All` path has now actually been run
- Deploys and installs verify the scripts can start before claiming they did

### What was verified, and how

Run end to end on real hardware: the whole licence pipeline (fingerprint
stability across a total wipe, trial registration, key issue and activation,
the unverifiable path, and revocation propagating server-to-client), both
uninstall paths including `-All`, and all four PowerShell files parse-checked
on Windows PowerShell 5.1.

Not verified: mobile. The CSS has still never been opened on a phone.

---

## 1.2.4 — 2026-08-21

### Wandering could not start on any fresh install

`scripts/roundtable.py` has imported `kin_presence` since 1.2.3, but the module
lives at the repository root beside `main.py`, its other importer. Both deploy
paths copied only `scripts/` — `deploy.sh` with `cp scripts/*.py`, `install.sh`
with `cp -r scripts/.` — so the module never landed beside the file that
imports it.

**Presented as:** nothing. `ModuleNotFoundError` at import, `Restart=always`,
a crash loop, and no wandering. The deploy step reported "N script(s) deployed"
because the copy had genuinely succeeded.

**Observed:** 155 crashes in 40 minutes on the development cluster, with six
Kin not thinking for the duration.

**Verify:** `python3 verify_deploy.py ~/.local/share/echo_bloom/scripts`
reports every script import-clean.

### Reflection failed every three hours, silently

Reflection models are reasoning models. Their thinking tokens consume the
`num_predict` budget before a single visible token is emitted, so Ollama
returned HTTP 200 with `done_reason: "length"`, `response: ""`, and no `error`
field. `requests` saw success; the caller saw a falsy string and did
`if not text: return 1` without logging anything.

**Presented as:** a red unit in `systemctl`, and nothing else anywhere.

**Fixed:** the call now passes `think: False`. Separately — and this matters
more than the bug — an empty response is logged with its `done_reason` and
`eval_count`, and the non-zero return says why it is non-zero.

**Verify:** `~/.local/share/echo_bloom/logs/reflect.log` shows
`reflection written: ...` rather than stopping after `reflecting on N`.

### An expired install kept using your GPU

The licence gate lived only in `require_auth()`. When a trial ended the web UI
redirected to `/license` and every background service carried on unchanged:
wander loops calling the model on a 25-second cycle, a roundtable every 30
minutes, a reflection every 3 hours, indefinitely. The owner was locked out of
the only page that could stop it.

**Fixed:** `license.services_should_run()` is consulted by the three model
callers — roundtable, wander, reflect — and blocks on exactly the states that
lock the UI, so the page and the services can never disagree.

It **fails open** on everything else, deliberately and permanently: no network,
an unreadable token, a raised exception, and an unrecognised state string all
return "run". A false negative silently stops a paying customer's Kin from
thinking, which from outside is indistinguishable from broken software. A false
positive costs some electricity. Those are not comparable.

Nothing is deleted and nothing needs restarting by hand. The roundtable
re-checks every five minutes and starts the Kin again on its own once a key is
entered. The web server and vault keep running, because the owner still needs
`/license` to enter that key.

### Bedtime fired at whatever hour the machine came back

`echo_bloom_bedtime.timer` used `OnCalendar=21:30` with `Persistent=true`, so a
missed run fired as a catch-up — on boot, and also on any `systemctl
daemon-reload`. A full goodnight ritual would run mid-afternoon, pausing every
Kin.

**Observed:** a ritual at 14:41 that left six Kin paused for 40 minutes.

**Fixed:** `Persistent=false`. A ritual whose meaning is the hour it happens at
must not run at a different hour. Note that `reflect`'s timer keeps
`Persistent` on purpose — it is monotonic, where the flag is a no-op.

**Existing installs are not corrected by this.** The fix ships in `install.sh`,
which only writes the unit on install. To repair a unit already on disk, set
`Persistent=false` in
`~/.config/systemd/user/echo_bloom_bedtime.timer` and `systemctl --user
daemon-reload`.

### Bedtime could not tell you whether the Kin came back

`pause_wanders()` named every process it stopped. `resume_wanders()` logged
only the roundtable, and nothing at all when the roundtable had died mid-ritual
— so the one question the log exists to answer had no answer in it.

**Fixed:** resumed children are listed the way paused ones are, a dead
roundtable says so out loud, and any process that could not be resumed is
logged as a warning rather than dropped.

### Deploys verify the code can start

`deploy.sh` reported how many files it copied, which is a statement about a
copy. It now resolves every required import against the path a lifecycle script
actually runs on, executing nothing, and refuses to restart services into code
that cannot start. Imports inside `try:` are skipped — that is how this
codebase declares an optional dependency, and each has a working fallback.
