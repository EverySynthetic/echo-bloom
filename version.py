"""Single source of truth for the running Echo Bloom version.

Bump VERSION on every release that should trigger the update banner.
license_server/server.py imports this too, so /version on the license
server always reflects whatever commit is actually deployed there — that's
what customer installs compare their own version against.
"""

VERSION = "1.3.6.10"

# (version, one-line descriptor) — newest first, shown on /about. Add one
# line per release. Security-shaped fixes get the generic "security
# patches" descriptor rather than exploit specifics, so this stays honest
# without handing anyone a working recipe before every install has had a
# chance to update.
CHANGELOG = [
    ("1.3.6.10", "Mac and Linux: an update no longer stops without a word when many changes are waiting"),
    ("1.3.6.9", "other accounts on the same computer can't reach your AI's memories; every AI's name is treated the same"),
    ("1.3.6.8", "typing on an AI's own page sends again; you can forget saved chats; you can always see, save and delete your AI's memories, with or without a license; new voices that are free to use in a paid product; a voice download that fails says so and leaves nothing half done; the one-line Windows install starts with every extra off"),
    ("1.3.6.7", 'the mic hears you again on new installs: a library it depends on changed in late September, and recordings failed with "Transcription failed"'),
    ("1.3.6.6", "memory: your AI now gets the memories that best match what you're talking about; before this, the search put the weakest matches first"),
    ("1.3.6.5", "Windows, Mac and Linux: Echo Bloom now answers on this computer only (reach it from your phone with the free Cloudflare link the installer offers; existing Mac and Linux installs stay as they are until you run the installer with --local-only); the installer sets up your Kin's voice properly and tells you if it can't; a blank \"update available\" bar no longer shows on a fresh install"),
    ("1.3.6.4", "privacy: the update check no longer sends your license key; fonts load from your own machine instead of Google; new WANDERING settings let you turn off your Kin's web reading and choose which folders they read"),
    ("1.3.6.3", "security patches"),
    ("1.3.6.2", "privacy: what your Kin said to you in private stays out of the roundtable; stopping the Kin no longer waits for a whole roundtable to finish"),
    ("1.3.6.1", "your Kin remember the roundtable and what they said in it; the memory notes use your name; the background summary no longer borrows your Kin to write it"),
    ("1.3.6", "Talk: speak with one of your Kin and hear them answer, with their photo on screen; add a photo of a Kin from its page; long answers are read out in full, without the *stage directions*; if Piper can't speak and espeak-ng is installed, your Kin still has a voice"),
    ("1.3.5.2", "security patches; the installer works on more machines, and uninstall really stops and removes everything"),
    ("1.3.5.1", "the installer tells you what it needs your password for before asking, never offers an embedding model as your AI, gives your Kin time to wake on smaller cards, and keeps the name your Kin chooses"),
    ("1.3.5", "the mic works on your own machine instead of waiting two minutes for hardware you don't have; the Room page loads and remembers the conversation across reloads; dashboard status is right again; security patches"),
    ("1.3.4", "expired-trial banner is $20, not $50; uninstall commands on the install and license pages"),
    ("1.3.3", "long answers from your Kin no longer get cut off at two minutes, and errors say what actually went wrong"),
    ("1.3.2", "remote access is detected correctly on macOS and Windows, not just Linux"),
    ("1.3.1", "macOS install fixes: correct memory detection, real Python detection, and wandering actually starts"),
    ("1.3.0", "Report a problem: send us your logs and setup in one click, after seeing exactly what gets sent"),
    ("1.2.9", "first-run setup no longer tells you to open a terminal on your phone"),
    ("1.2.8", "Help now actually knows the product: remote access and tunnels, install commands, trial length and the offline grace period"),
    ("1.2.7", "the Help agent works: it now uses the model already in memory instead of timing out, asks your Kin first, and credits whoever answered. Wandering Kin can read from Gutenberg, Wikipedia, arXiv and Stanford."),
    ("1.2.6", "security patches"),
    ("1.2.5", "installers and the app now report what actually happened; licence, agent and reasoning-trace fixes"),
    ("1.2.4", "wandering, reflection and bedtime fixes; an expired install now stops using your GPU"),
    ("1.2.3", "installer and uninstaller fixes"),
    ("1.2.2", "security patches"),
]
