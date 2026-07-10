#!/usr/bin/env bash
# Turn two raw screen recordings into a submission-ready mp4 with voiceover.
# Adjust the TRIM variables at the top if a section starts/ends off.

set -euo pipefail

DEMO="/Users/kavche01/Library/CloudStorage/OneDrive-Arm/Desktop/escrow-ahent-demo.mov"
CHECK="/Users/kavche01/Library/CloudStorage/OneDrive-Arm/Desktop/check escrow.mov"
SKILL_MD="/Users/kavche01/agent-escrow/SKILL.md"

# ---------- trim points (tweak me) --------------------------------------
# Format is HH:MM:SS. Source durations: demo=2:19, check=0:48.
DEMO_START="00:00:10"    # skip early terminal setup
DEMO_END="00:01:40"      # keep 90s of the actual autonomous run
CHECK_START="00:00:03"   # skip startup
CHECK_END="00:00:38"     # keep 35s of curl / verify output
SKILL_SCROLL_SEC=20      # how long to pan through SKILL.md
# ------------------------------------------------------------------------

DEST=~/Desktop/nandasettle_demo.mp4
TMP=/tmp/nandasettle_video
mkdir -p "$TMP"
rm -f "$TMP"/*.aiff "$TMP"/*.m4a "$TMP"/*.mp4 "$TMP"/list.txt

# ---- 1) voiceover (macOS built-in TTS) ---------------------------------
VO="[[slnc 300]] NandaSettle. The trust primitive for the agentic web. \
[[slnc 500]] When two autonomous agents that don't trust each other need to transact, today's options are all bad. \
Trust the counterparty. Trust a central broker. Or hand-roll a ledger per integration. \
[[slnc 400]] NandaSettle fixes this with a three-phase escrow protocol. Payer locks funds in a vault. \
Payee delivers signed proof of work. Payer either releases the funds, or disputes, and a named arbiter rules with a basis point split. \
[[slnc 600]] Here is the entire spec agents receive. A single SKILL dot MD file. \
Endpoints, auth scheme, sign-request format, happy path, dispute path. \
Fetched at runtime from slash skill dot md. Nothing hard-coded. \
[[slnc 700]] Now watch. Three Claude agents. Buyer, Seller, and Arbiter. \
Running a happy path and a disputed transaction end to end, fully autonomous, \
with SKILL dot MD as their only spec. \
[[slnc 800]] And here is the trust guarantee. Every state transition is Ed25519 signed \
and appended to a per escrow hash chain. \
[[slnc 400]] Anyone can replay the log and confirm no event was forged, swapped, or removed. \
The server is not trusted to be honest about history. \
[[slnc 700]] Same primitive also ships as a payments plugin inside the NANDA Town test rig. \
Pull request 38, six hundred and eleven tests green. \
[[slnc 500]] NandaSettle. One primitive. Many trust patterns. \
Repo and SKILL dot MD linked in the description."

# Pick the best available voice: Ava (Sonoma+ Premium) → Samantha → default
VOICE="Samantha"
if say -v '?' 2>&1 | grep -qi '^Ava '; then VOICE="Ava"; fi
echo "using voice: $VOICE"

say -v "$VOICE" -r 165 -o "$TMP/vo.aiff" "$VO"
ffmpeg -y -loglevel error -i "$TMP/vo.aiff" -c:a aac -b:a 128k "$TMP/vo.m4a"
VO_DUR=$(ffprobe -v error -show_entries format=duration -of default=nw=1:nk=1 "$TMP/vo.m4a")
echo "voiceover duration: ${VO_DUR}s"

# ---- 2) trim + downscale each source (video-only, 1080p H.264) ---------
echo "rendering SKILL.md scroll (${SKILL_SCROLL_SEC}s)…"
/Users/kavche01/agent-escrow/.venv/bin/python /Users/kavche01/agent-escrow/scripts/render_skill.py
IMG_HEIGHT=$(ffprobe -v error -select_streams v:0 -show_entries stream=height -of default=nw=1:nk=1 "$TMP/skill.png")
# Pan the 1920x{IMG_HEIGHT} image over SKILL_SCROLL_SEC seconds, keeping a 1920x1080 window.
# Start at y=0, end at y=(IMG_HEIGHT-1080). Linear pan.
PAN_MAX=$((IMG_HEIGHT - 1080))
ffmpeg -y -loglevel error -loop 1 -framerate 30 -i "$TMP/skill.png" \
  -t "$SKILL_SCROLL_SEC" \
  -vf "crop=1920:1080:0:'min(${PAN_MAX}, t*${PAN_MAX}/${SKILL_SCROLL_SEC})'" \
  -c:v libx264 -crf 22 -preset veryfast -pix_fmt yuv420p -r 30 \
  "$TMP/skill.mp4"

echo "trimming demo…"
ffmpeg -y -loglevel error -ss "$DEMO_START" -to "$DEMO_END" -i "$DEMO" \
  -vf "scale=1920:-2,fps=30" -c:v libx264 -crf 24 -preset veryfast \
  -pix_fmt yuv420p -an "$TMP/demo.mp4"

echo "trimming check…"
ffmpeg -y -loglevel error -ss "$CHECK_START" -to "$CHECK_END" -i "$CHECK" \
  -vf "scale=1920:-2,fps=30" -c:v libx264 -crf 24 -preset veryfast \
  -pix_fmt yuv420p -an "$TMP/check.mp4"

# ---- 3) concatenate demo + check ---------------------------------------
cat > "$TMP/list.txt" <<EOF
file '$TMP/skill.mp4'
file '$TMP/demo.mp4'
file '$TMP/check.mp4'
EOF
ffmpeg -y -loglevel error -f concat -safe 0 -i "$TMP/list.txt" -c copy "$TMP/video_only.mp4"
V_DUR=$(ffprobe -v error -show_entries format=duration -of default=nw=1:nk=1 "$TMP/video_only.mp4")
echo "video duration: ${V_DUR}s"

# ---- 4) mux video + voiceover (VO leads; video plays through) ----------
# If VO is shorter than video, remaining video plays with silence.
# If VO is longer than video, VO is cut at video end.
ffmpeg -y -loglevel error -i "$TMP/video_only.mp4" -i "$TMP/vo.m4a" \
  -map 0:v:0 -map 1:a:0 -c:v copy -c:a aac -b:a 128k -shortest "$DEST"

echo
ls -lh "$DEST"
ffprobe -v error -show_entries format=duration -of default=nw=1:nk=1 "$DEST"
echo
echo "DONE. Preview:  open '$DEST'"
